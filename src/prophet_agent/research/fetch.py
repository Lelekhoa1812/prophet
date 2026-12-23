"""Fetch one web page as readable text, with the address, redirect, robots and size rules applied, and never raise.

Motivation vs Logic
Motivation: search snippets are too thin to quote from. The agent needs the body of the page, the title and date, and a
fingerprint of the exact text it read, so that a quotation can be checked later. Pages are also the riskiest input the
agent touches, so they are fetched in the most restricted way possible.
Logic: a plain GET with httpx, never JavaScript, never a form, never a file:// URL. Each redirect hop is checked by
netguard and paced per host; robots.txt is honoured; only text, CSV, HTML and JSON are read (a PDF is refused with a note).
CSV is text: its body is kept as written, so a daily price file reaches the planner line by line.
The body is read up to a byte cap. Text is extracted with trafilatura, and BeautifulSoup takes over when trafilatura
returns nothing. The stored text is clipped and fingerprinted with SHA-256, so the citation can be verified against it.
Dates need care: an index or calendar page carries template dates (a year start, a "last updated" stamp), so its date is
trusted only when the page's own metadata gives it. Elsewhere a date comes from the metadata first (article:published_time,
JSON-LD datePublished, a time element, or trafilatura's date), and a date in the URL path is a weaker fallback. Each date
carries ``date_source``: "meta", "url" or "none".
Every failure becomes a Page with ``ok`` False and a plain note; the function does not raise.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura
from bs4 import BeautifulSoup

from prophet_agent.research import pdf_text
from prophet_agent.research.netguard import (DEFAULT_ROBOTS, DEFAULT_THROTTLE, USER_AGENT, HostThrottle, LookupTimeout,
                                             Resolver, Robots, UnsafeURL, check_syntax, open_pinned, read_capped)
from prophet_agent.research.interstitial import Verdict, classify_page
from prophet_agent.research.rank import parse_date
from prophet_agent.research.render import Rendered, chromium_status, render_page
from prophet_agent.research.search import cache_key, cache_root, read_cache, write_cache

MAX_REDIRECTS = 4
TOTAL_SECONDS = 45.0   # the whole fetch: every redirect hop and the body. Each socket wait is also bounded by timeout.
MAX_TEXT_CHARS = 60_000
# Owner decision (2026-11-24): robots.txt is not honoured. The robots code stays in netguard.py; set this to True to restore it.
HONOUR_ROBOTS = False
# Owner decision (2026-11-24): a CSV body is kept up to this many characters, so a long price history reaches the planner.
CSV_MAX_TEXT_CHARS = 180_000
CSV_MEDIA = ("text/csv", "application/csv")
CACHE_TTL_S = 24 * 3600
# Page cache retention: files older than the age limit go, then the oldest go until the total is under the size cap.
# Both limits are 0 (nothing is removed) unless the environment sets them.
PAGE_CACHE_MAX_AGE_DAYS = 0.0     # off unless set: saved pages back claim checks of past answers
PAGE_CACHE_MAX_GB = 0.0           # off unless set
PAGE_CACHE_MAX_AGE_ENV = "PROPHET_PAGE_CACHE_MAX_AGE_DAYS"
PAGE_CACHE_MAX_GB_ENV = "PROPHET_PAGE_CACHE_MAX_GB"
PRUNE_EVERY_S = 24 * 3600.0
PRUNE_STAMP = "page_cache_pruned_at.txt"
ALLOWED_MEDIA = ("text/html", "application/xhtml+xml", "text/plain", "text/markdown", "text/x-markdown", "text/csv", "application/csv", "application/json")
HTML_MEDIA = ("text/html", "application/xhtml+xml")
PLAIN_MEDIA = ("text/plain", "text/markdown", "text/x-markdown", "text/csv", "application/csv")   # kept as written, never run through the article extractor
# A server that labels every file a download (octet-stream) says nothing about whether it is text. Panel round 20261212-112146
# (AURATE): rba.gov.au serves its statistical tables (statistics/tables/csv/f2-data.csv) as application/octet-stream, so two
# researcher lanes were refused every table and re-tried the addresses until they stalled. An address whose path names a text
# file is then read as that file; the binary checks on the body still refuse an Excel or ZIP file behind a .csv name.
GENERIC_MEDIA = ("application/octet-stream", "binary/octet-stream")
TEXT_SUFFIX_MEDIA = {".csv": "text/csv", ".json": "application/json", ".txt": "text/plain"}
BINARY_MAGIC = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0")      # ZIP (xlsx, docx) and OLE (xls, doc) containers
REDIRECT_CODES = (301, 302, 303, 307, 308)
HEADERS = {"User-Agent": USER_AGENT,
           "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,text/csv;q=0.8,application/json;q=0.8",
           "Accept-Encoding": "gzip, deflate"}   # only the codings read_capped decodes, so no brotli or zstd arrives
_CHARSET = re.compile(r"charset=([\w.:-]+)", re.I)
INDEX_PATH = re.compile(r"calendar|schedule|archive", re.I)
INDEX_FILE = re.compile(r"^(index|default)\.[a-z]{3,4}$", re.I)
URL_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})[/-](0[1-9]|1[0-2])[/-](0[1-9]|[12]\d|3[01])(?!\d)")
META_DATE_KEYS = {"article:published_time", "datepublished"}


@dataclass
class Page:
    url: str
    final_url: str
    title: str = ""
    date: str | None = None
    date_source: str = "none"
    text: str = ""
    sha256: str = ""
    fetched_at: str = ""
    status: int | None = None
    note: str = ""
    ok: bool = False
    cached: bool = False
    media: str = ""
    file_links: list = field(default_factory=list)
    links: list = field(default_factory=list)
    tables: list = field(default_factory=list)


PAGE_FIELDS = {f.name for f in fields(Page)}


def _failed(url: str, note: str, *, final_url: str | None = None, status: int | None = None) -> Page:
    return Page(url=url, final_url=final_url or url, status=status, note=note, ok=False,
                fetched_at=_now())


def stored_page(url: str, cache_dir=None) -> dict | None:
    """A page already written by fetch_page, including one past the cache time limit. None when it was never stored."""
    path = (cache_dir or cache_root()) / "pages" / f"{cache_key('page', url)}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("ok"):
        return None
    return {key: data[key] for key in PAGE_FIELDS if key in data}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _env_number(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if math.isfinite(value) and value >= 0 else default


def page_cache_limits() -> tuple[float, int]:
    """(maximum age in days, maximum total bytes) for the page cache. 0 disables that limit."""
    days = _env_number(PAGE_CACHE_MAX_AGE_ENV, PAGE_CACHE_MAX_AGE_DAYS)
    gigabytes = _env_number(PAGE_CACHE_MAX_GB_ENV, PAGE_CACHE_MAX_GB)
    return days, int(gigabytes * 1024 ** 3)


def prune_page_cache(cache_dir=None, *, max_age_days: float | None = None, max_bytes: int | None = None,
                     now: float | None = None) -> dict:
    """Delete page-cache files older than the age limit, then the oldest until the total is under the size cap. Only the
    pages folder is touched, and only its .json files. Returns counts; never raises."""
    limit_days, limit_bytes = page_cache_limits()
    max_age_days = limit_days if max_age_days is None else max_age_days
    max_bytes = limit_bytes if max_bytes is None else max_bytes
    now = time.time() if now is None else now
    result = {"removed": 0, "freed_bytes": 0, "kept": 0, "kept_bytes": 0}
    try:
        rows = []
        for path in (cache_dir or cache_root()).joinpath("pages").glob("*.json"):
            try:
                st = path.stat()
            except OSError:
                continue
            rows.append((st.st_mtime, st.st_size, path))
    except OSError:
        return result
    rows.sort(key=lambda row: row[0])                 # oldest first

    def remove(size: int, path) -> bool:
        try:
            path.unlink()
        except OSError:
            return False
        result["removed"] += 1
        result["freed_bytes"] += size
        return True

    kept = []
    for mtime, size, path in rows:
        if max_age_days > 0 and now - mtime > max_age_days * 86400:
            if not remove(size, path):
                kept.append((mtime, size, path))
        else:
            kept.append((mtime, size, path))
    total = sum(size for _, size, _ in kept)
    if max_bytes > 0:
        survivors = []
        for mtime, size, path in kept:
            if total > max_bytes and remove(size, path):
                total -= size
            else:
                survivors.append((mtime, size, path))
        kept = survivors
    result["kept"] = len(kept)
    result["kept_bytes"] = sum(size for _, size, _ in kept)
    return result


def maybe_prune_page_cache(cache_dir=None, now: float | None = None) -> dict | None:
    """Run prune_page_cache at most once a day: the time of the last run is kept in a stamp file in the cache folder.
    Returns the result when a run happened, None when it was too soon."""
    root = cache_dir or cache_root()
    now = time.time() if now is None else now
    stamp = root / PRUNE_STAMP
    try:
        last = float(stamp.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        last = None
    if last is not None and 0 <= now - last < PRUNE_EVERY_S:
        return None
    result = prune_page_cache(root, now=now)
    try:
        root.mkdir(parents=True, exist_ok=True)
        stamp.write_text(str(now), encoding="utf-8")
    except OSError:
        pass
    return result


def store_page(path, data: dict) -> None:
    """Write one page to the cache, then give the daily retention run its chance (see maybe_prune_page_cache)."""
    write_cache(path, data)
    maybe_prune_page_cache(path.parent.parent)


def _media_and_charset(content_type: str) -> tuple[str, str | None]:
    media = content_type.split(";", 1)[0].strip().lower()
    match = _CHARSET.search(content_type or "")
    return media, (match.group(1) if match else None)


def _media_by_suffix(url: str) -> str | None:
    """The text media type a URL's path names by its suffix (.csv, .json, .txt), or None."""
    path = urlsplit(url).path.lower()
    return next((m for suffix, m in TEXT_SUFFIX_MEDIA.items() if path.endswith(suffix)), None)


def _text_media(media: str, url: str) -> str:
    """The media type a response is read as. A structured-syntax suffix (RFC 6839) names the syntax: round 20261212-131838
    (AURATE) lost the ABS labour force table, a registry primary page, because data.api.abs.gov.au answers
    application/vnd.sdmx.data+csv, and the refusal was remembered for a day. A generic download type takes the address's
    text suffix."""
    if media.endswith("+csv"):
        return "text/csv"
    if media.endswith("+json"):
        return "application/json"
    if media in GENERIC_MEDIA:
        return _media_by_suffix(url) or media
    return media


def _readable_now(note: str, url: str) -> bool:
    """Whether a remembered "content type ... is not text" failure names a type this reader now reads, so it is tried again."""
    match = re.match(r"content type (\S+) is not text", note or "")
    return bool(match) and _text_media(match.group(1), url) in ALLOWED_MEDIA


def _is_wide_text(body: bytes, charset: str | None) -> bool:
    """UTF-16 and UTF-32 text has NUL bytes by design; it is text when declared or marked by a byte order mark."""
    declared = (charset or "").lower().replace("_", "-")
    return declared.startswith(("utf-16", "utf-32")) or body[:2] in (b"\xff\xfe", b"\xfe\xff")


def _decode(body: bytes, charset: str | None) -> str:
    for name in (charset, "utf-8"):
        if not name:
            continue
        try:
            return body.decode(name, errors="replace")
        except LookupError:
            continue
    return body.decode("utf-8", errors="replace")


def _bs4_text(html: str) -> tuple[str, str]:
    """Visible text from the article, main or body element; also returns the <title>."""
    soup = BeautifulSoup(html, "lxml")
    title = " ".join((soup.title.get_text() if soup.title else "").split())
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    lines = [" ".join(line.split()) for line in root.get_text("\n").splitlines()]
    return "\n".join(line for line in lines if line), title


def data_file_links(html: str, base_url: str, *, limit: int = 12) -> list[dict]:
    """Absolute links from an HTML page to a .txt, .csv, .json or .tsv file.

    Article extraction keeps the words and drops the address. SciRes then invented
    https://gml.noaa.gov/ccgg/trends/co2_daily_mlo.txt, which is a 404. The real file is the href."""
    if not html or limit < 1:
        return []
    soup = BeautifulSoup(html, "lxml")
    found, seen = [], set()
    for tag in soup.find_all("a", href=True):
        href = str(tag.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urljoin(base_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https") or not parts.path.lower().endswith((".txt", ".csv", ".json", ".tsv")):
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        found.append({"url": absolute, "text": " ".join(tag.get_text(" ", strip=True).split())[:120]})
        if len(found) >= limit:
            break
    return found


_CHROME = ("nav", "header", "footer", "aside", "form")
LINK_WORDS_CHARS = 160


def article_links(html: str, base_url: str, *, limit: int = 60) -> list[dict]:
    """The links inside the page's own text, each with the words around it, in reading order.

    Mission ELECTION (2026-12-22): a poll article said "see the full breakdown here", the text kept the words and not the address, and
    the researcher read the same article five times looking for the table behind it. Menus, headers and footers are left out."""
    if not html or limit < 1:
        return []
    soup = BeautifulSoup(html, "lxml")
    root = soup.find("article") or soup.find("main") or soup.body or soup
    here, found, seen = base_url.split("#")[0], [], set()
    for tag in root.find_all("a", href=True):
        href = str(tag.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")) or tag.find_parent(_CHROME):
            continue
        url = urljoin(base_url, href).split("#")[0]
        if urlsplit(url).scheme not in ("http", "https") or url == here or url in seen:
            continue
        text = " ".join(tag.get_text(" ", strip=True).split())
        around = tag.find_parent(["p", "li", "td", "figcaption", "h2", "h3"])
        words = " ".join(around.get_text(" ", strip=True).split()) if around else text
        if len(words) > LINK_WORDS_CHARS:                # a long paragraph: the part the link stands in
            at = max(words.find(text), 0)
            words = words[max(0, at - LINK_WORDS_CHARS // 2):at + LINK_WORDS_CHARS // 2]
        if not words:
            continue
        seen.add(url)
        found.append({"url": url, "text": text[:80], "around": words if words != text else ""})
        if len(found) >= limit:
            break
    return found


def is_index_page(url: str) -> bool:
    """True for a home, index, calendar or schedule page, whose dates are template or listing dates."""
    path = urlsplit(url).path
    last = path.rsplit("/", 1)[-1]
    return path in ("", "/") or path.endswith("/") or bool(INDEX_FILE.match(last)) or bool(INDEX_PATH.search(path))


def _iso(value) -> str | None:
    parsed = parse_date(str(value)) if value else None
    return parsed.date().isoformat() if parsed else None


def _walk_json_dates(node) -> list[str]:
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "datePublished" and isinstance(value, str):
                found.append(value)
            else:
                found.extend(_walk_json_dates(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_walk_json_dates(item))
    return found


def explicit_date(html: str, *, allow_time: bool) -> str | None:
    """A publication date the page states about itself: article:published_time, a datePublished meta or JSON-LD
    value, or (when allow_time) the first time element with a datetime attribute in the article or main part."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all("meta"):
        key = (tag.get("property") or tag.get("name") or tag.get("itemprop") or "").lower()
        if key in META_DATE_KEYS and _iso(tag.get("content")):
            return _iso(tag.get("content"))
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            values = _walk_json_dates(json.loads(script.string or ""))
        except (ValueError, RecursionError):   # a block nested too deep for the parser is not a date source
            continue
        for value in values:
            if _iso(value):
                return _iso(value)
    if allow_time:
        root = soup.find("article") or soup.find("main") or soup
        for tag in root.find_all("time", attrs={"datetime": True}):
            if _iso(tag.get("datetime")):
                return _iso(tag.get("datetime"))
    return None


def url_date(url: str) -> str | None:
    match = URL_DATE.search(urlsplit(url).path)
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}" if match else None


def publication_date(html: str, url: str, extracted: str | None, media: str) -> tuple[str | None, str]:
    """(date, date_source). Explicit page metadata wins. On an index or calendar page nothing else is trusted, since
    its date is a template or listing date. Elsewhere trafilatura's date counts as metadata, and a date in the URL path
    is the last resort, marked "url"."""
    index = is_index_page(url)
    if media in HTML_MEDIA:
        found = explicit_date(html, allow_time=not index)
        if found:
            return found, "meta"
    if index:
        return None, "none"
    if _iso(extracted):
        return _iso(extracted), "meta"
    found = url_date(url)
    return (found, "url") if found else (None, "none")


def extract(body: str, media: str) -> tuple[str, str, str | None, str]:
    """Return (text, title, date, method) from a decoded body."""
    if media == "application/json":
        try:
            return json.dumps(json.loads(body), indent=1, ensure_ascii=False), "", None, "json"
        except (ValueError, RecursionError):   # too deeply nested to pretty-print: keep the raw text
            return body, "", None, "raw"
    if media in PLAIN_MEDIA:
        return body, "", None, "plain"
    text = trafilatura.extract(body, include_comments=False, include_tables=True, favor_recall=True,
                               with_metadata=False) or ""
    title, date = "", None
    try:
        meta = trafilatura.extract_metadata(body)
        if meta is not None:
            title = meta.title or ""
            date = meta.date or None
    except Exception:
        pass
    method = "trafilatura"
    fallback_title = ""
    if not text.strip():
        text, fallback_title = _bs4_text(body)
        method = "bs4"
    return text, title or fallback_title, date, method


def looks_like_data_table(text: str) -> bool:
    """True when the text is rows of numbers in columns, not an article.

    A comma row is split on commas; any other row is split on whitespace. Comment lines that start with '#' are
    skipped. The first rows must share one width of at least two columns, and most cells must be numbers. An article
    does not. The check reads only the opening rows, so a clipped page still matches."""
    rows: list[list[str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        cells = [cell.strip() for cell in stripped.split(",")] if stripped.count(",") >= 1 else stripped.split()
        if len(cells) >= 2:
            rows.append(cells)
        if len(rows) >= 12:
            break
    if len(rows) < 8:
        return False
    width = len(rows[0])
    if width < 2 or any(len(row) != width for row in rows):
        return False
    cells = [cell for row in rows for cell in row]
    numeric = 0
    for cell in cells:
        try:
            float(cell)
        except ValueError:
            continue
        numeric += 1
    return numeric / len(cells) >= 0.7


SHELL_SCRIPT_COUNT = 3       # a page with this many scripts and little text may be a JavaScript shell
SHELL_TEXT_CHARS = 1000      # visible text below this, with no table, is a shell candidate
SPA_ROOT = re.compile(r"""id=["'](root|__next|__nuxt|app|q-app)["']""", re.I)


def js_shell_reasons(html: str, text: str) -> list[str]:
    """Why an HTML page looks like a JavaScript shell that a plain GET cannot read: an empty app root, or little text
    with no table and several scripts. An empty list means it does not look like one.

    Motivation vs Logic
    Motivation: a shell page is the commonest reason a data table is missing from a fetch, and a render costs seconds,
    so it should be tried only where the static HTML is likely to be empty.
    Logic: two signals, each on its own. An app root element (id root, __next and similar) with almost no extracted text,
    or little text, no table and at least three scripts. A normal article has text, so it is not drawn.
    """
    if not html:
        return []
    reasons = []
    if SPA_ROOT.search(html) and len(text) < 300:
        reasons.append("empty app root")
    soup = BeautifulSoup(html, "lxml")
    if len(text) < SHELL_TEXT_CHARS and not soup.find("table") and len(soup.find_all("script")) >= SHELL_SCRIPT_COUNT:
        reasons.append("little text, no table, script-heavy")
    return reasons


def _wall_note(verdict: Verdict) -> str:
    evidence = "; ".join(verdict.evidence[:4])
    return f"interstitial {verdict.kind} ({verdict.label}), not read: {evidence}"


def fetch_page(url: str, *, max_bytes: int = 2_000_000, timeout: float = 15.0, use_cache: bool = True,
               cache_dir=None, client: httpx.Client | None = None, resolver: Resolver | None = None,
               robots: Robots | None = None, throttle: HostThrottle | None = None,
               total_seconds: float = TOTAL_SECONDS, render: bool = False,
               renderer: Callable[[str], Rendered] | None = None) -> Page:
    """Fetch and extract one page. Never raises; a refused or failed fetch returns Page(ok=False, note=...).

    ``render`` asks for the page to be drawn in headless Chromium before extraction. A JavaScript shell is rendered
    even without it. ``renderer`` replaces the render (tests only); the default is render.render_page.
    """
    page = _fetch_direct(url, max_bytes=max_bytes, timeout=timeout, use_cache=use_cache, cache_dir=cache_dir, client=client,
                         resolver=resolver, robots=robots, throttle=throttle, total_seconds=total_seconds, render=render,
                         renderer=renderer)
    if not page.ok and isinstance(url, str) and reader_worthy(page.note):
        read = reader_page(url.strip(), page, use_cache=use_cache, cache_dir=cache_dir)
        if read is not None:
            return read
    return page


# Notes of a fetch that reached the site and was turned away or could not read what it got: an access refusal, a wall, a PDF, a
# script shell. A robots.txt rule, a bad address, a timeout and a 404 are not: the reader would meet the same answer, or must not ask.
_READER_WORTHY = re.compile(r"^(?:HTTP (?:401|403|406|429|451)\b|interstitial (?:bot_check|captcha|consent_wall|login_wall)\b|"
                            r"PDF not read|no readable text found)")


READER_FAILED_S = 12 * 3600.0


def reader_worthy(note: str) -> bool:
    return bool(_READER_WORTHY.match(note or ""))      # a remembered failure keeps its first note at the start


def reader_page(url: str, failed: Page, *, use_cache: bool = True, cache_dir=None) -> Page | None:
    """The page read through an outside reader, labelled as such, or None: the owner's Tavily and Firecrawl keys
    (research/keyed.py) first, then FreeRouter's reader (research/freerouter.py).

    Panel rounds of 2026-12-11 (AURATE): nab.com.au answered 403 and westpaciq.com.au a login wall to the panel machine, and the
    RBA's and the Treasury's PDFs were refused as PDFs, so researchers cited figures no call had printed and the driver map was
    refused for them. The reader fetches from its own address and returns Markdown, PDFs included. Its read is stored like a
    fetched page; a read under the gateway's 200-character floor, a wall, or no key leaves the original failure standing."""
    from prophet_agent.research import freerouter, keyed
    own = keyed.configured()
    if not own and not freerouter.configured():
        return None
    path = (cache_dir or cache_root()) / "reader" / f"{cache_key('reader', url)}.json"
    if use_cache:
        cached = read_cache(path, CACHE_TTL_S)
        if cached and cached.get("ok"):
            return Page(**{**{k: v for k, v in cached.items() if k in PAGE_FIELDS}, "cached": True})
        if cached and time.time() - float(cached.get("saved_at") or 0) <= READER_FAILED_S:
            return None                    # both readers could not open it: asking again costs two more paid calls

    def give_up() -> None:
        if use_cache:
            write_cache(path, {"ok": False})

    try:
        got = {"final_url": url, **keyed.read(url)}
    except keyed.KeyedError as exc:
        try:
            got = {**freerouter.extract(url), "engine": "FreeRouter"}
        except freerouter.FreeRouterError:
            if own and not exc.transient:
                give_up()
            return None
    text = got["content"].strip()
    title = got["title"].strip()
    if classify_page(title, text, 200).blocked:
        give_up()
        return None
    day = str(got.get("published_time") or "")[:10]
    page = Page(url=url, final_url=got["final_url"] or url, title=title, date=day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else None,
                date_source="reader" if day else "none", text=text, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                fetched_at=_now(), status=200, ok=True, media="text/markdown",
                note=f"read through {got['engine']}'s page reader after the direct fetch failed ({failed.note[:80]})")
    if use_cache:
        write_cache(path, asdict(page))
    return page


def _fetch_direct(url, *, max_bytes, timeout, use_cache, cache_dir, client, resolver, robots, throttle, total_seconds, render,
                  renderer) -> Page:
    neg = _failure_path(url, cache_dir) if use_cache and isinstance(url, str) and url.strip() else None
    if neg is not None and not render:
        hit = read_cache(neg, max(FAILURE_TTL_S.values()))
        if (hit and time.time() - float(hit["saved_at"]) <= FAILURE_TTL_S.get(hit.get("kind"), 0)
                and not (hit.get("kind") == "media" and _readable_now(str(hit.get("note") or ""), url))):
            age = (time.time() - float(hit["saved_at"])) / 3600
            return _failed(url, f"{hit.get('note')} (remembered from a fetch {age:.1f} hours ago; not tried again until "
                                f"{FAILURE_TTL_S[hit['kind']] / 3600:g} hours have passed)", status=hit.get("status"))
    try:
        page = _fetch(url, max_bytes=max_bytes, timeout=timeout, use_cache=use_cache, cache_dir=cache_dir,
                      client=client, resolver=resolver, robots=robots, throttle=throttle,
                      total_seconds=total_seconds, render=render, renderer=renderer)
    except Exception as exc:   # last line of defence: the research tools must always get an answer
        page = _failed(url, f"fetch failed: {type(exc).__name__}")
    if neg is not None and not page.ok and (kind := failure_kind(page.note)):
        write_cache(neg, {"note": page.note[:300], "kind": kind, "status": page.status})
    return page


# Audit 2026-12-09 (owner decision: cache failures): research/fetch cached successes only, so a dead page was fetched again
# in every mission; worldgoldcouncil.org timed out 19 times across two missions and cbo.gov answered 0 of 23. A failure is
# remembered across missions for a time set by its kind; a render request still tries again.
FAILURE_TTL_S = {"gone": 24 * 3600, "wall": 6 * 3600, "timeout": 3600, "media": 24 * 3600}
_FAIL_KINDS = (("gone", re.compile(r"^HTTP (404|410)\b")),
               ("wall", re.compile(r"^interstitial (bot_check|captcha|consent_wall|login_wall)\b")),
               ("timeout", re.compile(r"^fetch failed: (Connect|Read|Pool)?Timeout|did not resolve|no complete response")),
               ("media", re.compile(r"^content type \S+ is not text")))


def failure_kind(note: str) -> str | None:
    """The kind of a failed fetch worth remembering, or None (a refusal, a robots rule, a one-off error)."""
    for kind, rx in _FAIL_KINDS:
        if rx.search(note or ""):
            return kind
    return None


def _failure_path(url: str, cache_dir=None):
    return (cache_dir or cache_root()) / "failures" / f"{cache_key('page', url.strip())}.json"


def _fetch(url, *, max_bytes, timeout, use_cache, cache_dir, client, resolver, robots, throttle,
           total_seconds, render=False, renderer=None) -> Page:
    if not isinstance(url, str) or not url.strip():
        return _failed(url or "", "the URL is empty")
    url = url.strip()
    try:
        check_syntax(url)   # no lookup here: each hop resolves and checks its host once, right before it connects
    except UnsafeURL as exc:
        return _failed(url, f"refused: {exc}")

    path = (cache_dir or cache_root()) / "pages" / f"{cache_key('page', url)}.json"
    if use_cache:
        cached = read_cache(path, CACHE_TTL_S)
        if cached and cached.get("ok"):
            # An HTML page cached before file_links existed has no data-file addresses. Refetch it once.
            # A render asked for now needs a page drawn by the browser, and a wall stored by an older version is not a source.
            if (cached.get("media") or "") in HTML_MEDIA and ("file_links" not in cached or "tables" not in cached):
                cached = None
            elif render and "rendered" not in (cached.get("note") or ""):
                cached = None
            elif classify_page(cached.get("title") or "", cached.get("text") or "", cached.get("status")).blocked:
                cached = None
            else:
                return Page(**{**{k: v for k, v in cached.items() if k in PAGE_FIELDS}, "cached": True})

    own_client = client is None
    http = client or httpx.Client(follow_redirects=False, timeout=timeout)
    robots = robots or (Robots(client=client, resolver=resolver) if client or resolver else DEFAULT_ROBOTS)
    throttle = throttle or DEFAULT_THROTTLE
    deadline = time.monotonic() + total_seconds
    try:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            if time.monotonic() >= deadline:
                return _failed(url, f"no complete response within {total_seconds:g} seconds", final_url=current)
            try:
                check_syntax(current)
            except UnsafeURL as exc:
                return _failed(url, f"refused: {exc}", final_url=current)
            # robots.txt is per origin, so every hop is checked against the origin it is about to contact
            reason = _robots_reason(robots, current, deadline, throttle)
            if reason:
                return _failed(url, reason, final_url=current)
            crawl_delay = robots.crawl_delay(current) if isinstance(robots, Robots) else None
            if throttle.wait(urlsplit(current).netloc.lower(), min_interval=crawl_delay, deadline=deadline) is None:
                return _failed(url, f"no complete response within {total_seconds:g} seconds", final_url=current)
            try:
                response = open_pinned(http, current, resolver=resolver, headers=HEADERS,
                                       timeout=min(timeout, max(deadline - time.monotonic(), 0.001)),
                                       deadline=deadline)
            except UnsafeURL as exc:   # a redirect hop to a forbidden address is refused, not followed
                return _failed(url, f"refused: {exc}", final_url=current)
            except LookupTimeout:
                return _failed(url, "the DNS lookup did not finish before the deadline", final_url=current)
            try:
                if response.status_code in REDIRECT_CODES and response.headers.get("location"):
                    current = urljoin(current, response.headers["location"])
                    continue
                return _read_response(url, current, response, max_bytes=max_bytes, use_cache=use_cache, path=path,
                                      deadline=deadline, total_seconds=total_seconds, render=render,
                                      renderer=renderer)
            finally:
                response.close()
        return _failed(url, f"more than {MAX_REDIRECTS} redirects", final_url=current)
    finally:
        if own_client:
            http.close()


def _robots_reason(robots, url: str, deadline: float, throttle: HostThrottle) -> str | None:
    """Why robots.txt refuses ``url``, or None. A caller's own robots object with only ``allowed(url)`` is honoured too.
    Not consulted while HONOUR_ROBOTS is False (owner decision, 2026-11-24)."""
    if not HONOUR_ROBOTS:
        return None
    if isinstance(robots, Robots):
        return robots.check(url, deadline=deadline, throttle=throttle)
    return None if robots.allowed(url) else "disallowed by robots.txt"


def _render_step(final_url: str, renderer: Callable[[str], Rendered] | None) -> Rendered:
    """Draw the page, or say why it was not drawn. A missing Playwright or Chromium is a skipped render with a note,
    never a failed fetch. An injected renderer (tests) skips the availability check."""
    if renderer is None:
        available, reason = chromium_status()
        if not available:
            return Rendered(ok=False, note=f"render skipped: {reason}")
        renderer = render_page
    try:
        return renderer(final_url)
    except Exception as exc:
        return Rendered(ok=False, note=f"render skipped: {type(exc).__name__}")


def _pdf_page(url: str, final_url: str, body: bytes, stopped: str | None, *, status: int | None, use_cache: bool, path) -> Page:
    """A PDF as a page of text (research/pdf_text.py). One cut short cannot be parsed, and a scan has no text to read."""
    if stopped:
        return _failed(url, f"PDF not read: the download stopped early ({stopped})", final_url=final_url, status=status)
    found = pdf_text.read(body)
    text = str(found.get("text") or "").strip()
    if not text:
        return _failed(url, "PDF not read: " + (found.get("error") or "it has no text layer (probably a scan)"),
                       final_url=final_url, status=status)
    made = re.match(r"D:(\d{4})(\d{2})(\d{2})", str(found.get("created") or ""))
    first = next((ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 12 and not ln.startswith("[page ")), "")
    notes = [f"PDF, {found.get('pages')} pages, read as text; download_web_data takes a table out of it"]
    if len(text) > MAX_TEXT_CHARS:
        notes.append(f"text clipped to {MAX_TEXT_CHARS} characters from {len(text)}")
        text = text[:MAX_TEXT_CHARS]
    page = Page(url=url, final_url=final_url, title=" ".join((found.get("title") or first).split())[:300],
                date="-".join(made.groups()) if made else None, date_source="meta" if made else "none", text=text,
                sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(), fetched_at=_now(), status=status,
                note="; ".join(notes), ok=True, media="application/pdf")
    if use_cache:
        store_page(path, asdict(page))
    return page


def store_abstract(url: str, title: str, date: str | None, abstract: str, why: str) -> Page:
    """A study whose own page could not be read, kept as the abstract its index gave. Stored like a page, so a passage from it
    can be cited and checked; the note says that only the abstract was read."""
    text = abstract.strip()
    page = Page(url=url, final_url=url, title=title[:300], date=date, date_source="search" if date else "none", text=text,
                sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(), fetched_at=_now(), ok=True, media="text/plain",
                note=f"only the abstract was read, from the study index; the page itself was not ({why})"[:300])
    store_page(cache_root() / "pages" / f"{cache_key('page', url)}.json", asdict(page))
    return page


def _read_response(url: str, final_url: str, response: httpx.Response, *, max_bytes: int, use_cache: bool,
                   path, deadline: float | None = None, total_seconds: float = TOTAL_SECONDS, render: bool = False,
                   renderer: Callable[[str], Rendered] | None = None) -> Page:
    status = response.status_code
    media, charset = _media_and_charset(response.headers.get("content-type", ""))
    if status >= 300:   # a redirect with a location was followed by the caller; anything else is not content
        if status >= 400 and (media or "") in HTML_MEDIA:   # a challenge page is named, not just its status
            body, _ = read_capped(response, max_bytes, deadline)
            decoded = _decode(body, charset)
            text, title, _, _ = extract(decoded, media)
            verdict = classify_page(title, text, status, decoded)
            if verdict.blocked:
                return _failed(url, _wall_note(verdict), final_url=final_url, status=status)
        return _failed(url, f"HTTP {status}", final_url=final_url, status=status)
    if media == "application/pdf":
        body, stopped = read_capped(response, pdf_text.MAX_BYTES, deadline)
        return _pdf_page(url, final_url, body, stopped, status=status, use_cache=use_cache, path=path)
    read_as = _text_media(media, final_url)
    named = media in GENERIC_MEDIA and read_as != media
    media = read_as
    if media and media not in ALLOWED_MEDIA:
        return _failed(url, f"content type {media} is not text; only HTML, plain text, CSV and JSON are read",
                       final_url=final_url, status=status)
    body, stopped = read_capped(response, max_bytes, deadline)
    if named and body.startswith(BINARY_MAGIC):
        return _failed(url, "the body is binary, not text; only HTML, plain text and JSON are read",
                       final_url=final_url, status=status)
    notes = []
    if stopped == "encoding":
        return _failed(url, "the body uses a content encoding this reader does not decode, or is damaged; "
                            "only plain, gzip and deflate bodies are read", final_url=final_url, status=status)
    if stopped == "size":
        notes.append(f"response cut at {max_bytes} bytes")
    elif stopped == "time":
        notes.append(f"response stopped after {total_seconds:g} seconds")
    if body.startswith(b"%PDF-"):       # a PDF served under another media type
        return _pdf_page(url, final_url, body, stopped, status=status, use_cache=use_cache, path=path)
    if b"\x00" in body[:4096] and not _is_wide_text(body, charset):
        return _failed(url, "the body is binary, not text; only HTML, plain text and JSON are read",
                       final_url=final_url, status=status)
    decoded = _decode(body, charset)
    text, title, extracted, method = extract(decoded, media or "text/html")
    if method == "bs4":
        notes.append("main text taken by fallback extraction")
    text = text.strip()
    is_html = (media or "") in HTML_MEDIA
    # A wall is refused before any render, so the browser never draws a bot check or CAPTCHA page.
    verdict = classify_page(title, text, status, decoded if is_html else "")
    if verdict.blocked:
        return _failed(url, _wall_note(verdict), final_url=final_url, status=status)
    if is_html:
        shell = js_shell_reasons(decoded, text)   # a shell often has no text at all, so this runs before the text check
        if render or shell:
            drawn = _render_step(final_url, renderer)
            if drawn.ok:
                decoded = drawn.html
                text, title, extracted, method = extract(decoded, "text/html")
                text = text.strip()
                notes.append("rendered" + ("" if render else f" (JavaScript shell: {', '.join(shell)})"))
                verdict = classify_page(title, text, status, decoded)
                if verdict.blocked:
                    return _failed(url, _wall_note(verdict), final_url=final_url, status=status)
            else:
                notes.append(drawn.note or "render skipped")
    if not text:   # the notes say whether a render was tried, so a shell that could not be drawn explains itself
        return _failed(url, "; ".join(["no readable text found"] + notes), final_url=final_url, status=status)
    cap = CSV_MAX_TEXT_CHARS if (media or "") in CSV_MEDIA else MAX_TEXT_CHARS
    if len(text) > cap:
        full = len(text)
        text = text[:cap]
        notes.append(f"text clipped to {cap} characters from {full}")
    date, date_source = publication_date(decoded, final_url, extracted, media or "text/html")
    links = data_file_links(decoded, final_url) if (media or "") in HTML_MEDIA else []
    tables = []
    if (media or "") in HTML_MEDIA:
        from prophet_agent.research.tables import html_tables
        tables = html_tables(decoded, base_url=final_url)["candidates"]
    page = Page(url=url, final_url=final_url, title=" ".join(title.split())[:300], date=date,
                date_source=date_source, text=text,
                sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(), fetched_at=_now(), status=status,
                note="; ".join(notes), ok=True, media=media or "", file_links=links, tables=tables,
                links=article_links(decoded, final_url) if (media or "") in HTML_MEDIA else [])
    if use_cache:
        store_page(path, asdict(page))
    return page


_PASSAGE_SPAN = re.compile(r"([0-9a-f]{12}):(\d+)-(\d+)")
_TABLE_SPAN = re.compile(r"([0-9a-f]{12}):(table\[\d+\]):0-(\d+)")
_DATA_SPAN = re.compile(r"[0-9a-f]{12}:data:0-\d+")
_ROW_SPAN = re.compile(r"[0-9a-f]{12}:row\[\d+\]")
SPAN_TABLE_ROWS = 200
SPAN_CONTEXT_CHARS = 200


def resolve_span(span: str, cache_dir=None) -> dict:
    """The exact text a citation span names, read again from the stored page (roadmap item 8, Phase 3 groundwork).

    A passage span ``<sha12>:<start>-<end>`` returns the stored page text from start to end, with up to SPAN_CONTEXT_CHARS
    either side. A table span ``<sha12>:table[n]:0-<rows>`` names a table in the stored page and returns its locator and row
    range, not its text. The page is the cached page whose sha256 starts with the 12 characters; it is refused when no page or
    more than one page matches, or when the range is outside the stored text. Nothing is fetched."""
    span = str(span or "")
    if _DATA_SPAN.fullmatch(span) or _ROW_SPAN.fullmatch(span):
        return {"ok": False, "span": span, "note": "a data or row span names a landed file, not a stored page; it is checked "
                "against the file the call landed, not here"}
    table = _TABLE_SPAN.fullmatch(span)
    passage = None if table else _PASSAGE_SPAN.fullmatch(span)
    if not table and not passage:
        return {"ok": False, "span": span, "note": "not a citation span: expected <12 hex>:<start>-<end> or <12 hex>:table[n]:0-<rows>"}
    prefix = (table or passage).group(1)
    folder = (cache_dir or cache_root()) / "pages"
    matches = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("ok") and str(data.get("sha256") or "").startswith(prefix):
            matches.append(data)
    if not matches:
        return {"ok": False, "span": span, "note": "no stored page has this hash, so the span cannot be checked"}
    if len(matches) > 1:
        return {"ok": False, "span": span, "note": "more than one stored page has this hash prefix; the span is refused"}
    page = matches[0]
    base = {"ok": True, "span": span, "url": page.get("url"), "final_url": page.get("final_url"), "title": page.get("title") or ""}
    if table:
        out = {**base, "kind": "table", "locator": table.group(2), "row_count": int(table.group(3))}
        # The table itself, so that the console can show the cited figure in its row and not only name the table (audit 2026-12-23).
        held = next((t for t in page.get("tables") or [] if isinstance(t, dict) and t.get("locator") == table.group(2)), None)
        if held and isinstance(held.get("csv"), str):
            rows = list(csv.reader(io.StringIO(held["csv"])))
            out.update(columns=rows[0] if rows else [], rows=rows[1:SPAN_TABLE_ROWS + 1],
                       rows_omitted=max(0, len(rows) - 1 - SPAN_TABLE_ROWS))
        return out
    text = str(page.get("text") or "")
    start, end = int(passage.group(2)), int(passage.group(3))
    if not (0 <= start <= end <= len(text)):
        return {"ok": False, "span": span, "note": f"the span is outside the stored text ({len(text)} characters)"}
    return {**base, "kind": "passage", "text": text[start:end],
            "before": text[max(0, start - SPAN_CONTEXT_CHARS):start], "after": text[end:end + SPAN_CONTEXT_CHARS]}
