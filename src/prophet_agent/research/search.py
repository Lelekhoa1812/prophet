"""Web search through DuckDuckGo's ddgs library, with a backend cascade, health tracking, query variants, URL normalising
and an on-disk cache.

Motivation vs Logic
Motivation: on the machines this runs on, the default ddgs backends often answer "No results found" while Bing, Google
or Yahoo answer. A single backend choice therefore gives the agent silent empty results. A backend that keeps failing
should not be asked again on every call. A transient error (a timeout or a rate limit) is often gone a moment later.
Data pages are also often missed by one wording of a query, so several wordings are needed. The agent also needs the
same query not to cost a live call every time, and needs URLs in a stable form so that the same article is not counted
twice.
Logic: the backends are tried in order and the first non-empty answer wins. Exceptions and empty answers are recorded in
``diagnostics`` instead of raised, so the caller always gets a list (possibly empty) and can say why. In process, each
backend keeps a streak of bad answers (an exception or an empty answer); three in a row put it in a ten-minute cooldown,
during which it is skipped, and any good answer clears the streak. A transient exception is retried once after a
backoff. One process runs many research lanes at once, and round 20261128-125459 showed their bursts make every backend
refuse together (ConnectError, RequestError and timeouts in the diagnostics of most calls, while an idle probe answered
on four backends; 86 to 95 % of calls still returned sources from the backends that did answer). Calls to one backend are therefore spaced PACE_S apart across the process (a caller whose slot is more
than PACE_WAIT_S away skips that backend for this call), and a streak ended by a transient failure cools for 90 seconds
instead of ten minutes, so a burst does not shut a working backend out of a whole mission. ``discover`` runs the query variants from ``queryplan`` and merges them with ``rank``; registry entries are
appended last and labelled, never mixed in as search hits. Results are cached as JSON under the Prophet data folder,
keyed by a hash of the query settings; news expires after six hours, text after a day. Tracking parameters (utm_*,
fbclid, gclid) and fragments are removed before a URL is stored or compared.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from prophet_agent.config import DATA
from prophet_agent.usage import carry_run
from prophet_agent.research.netguard import HostThrottle
from prophet_agent.research.queryplan import MAX_VARIANTS, plan_query

# Probe of 2026-12-01 on the panel machine, idle: yahoo answered; auto and google timed out on html.duckduckgo.com, bing failed a
# DNS lookup (wt.wikipedia.org), brave and mojeek returned nothing. In round 20261201-105237, 343 of 622 lane queries
# failed on every backend. yahoo goes first, then the native Bing News feed (keyless RSS, real article links), then the rest.
# Probed one at a time on the panel machine (2026-12-01): bing 4 s, google 8-13 s, yahoo 2 s, auto 17 s and often a connect
# error, so auto goes after bing and google; it re-asks the same engines they do.
# Probe of 2026-12-03 (a panel round running): yahoo, bing, google, auto, brave and mojeek failed or returned nothing on every
# probe, and 68 to 78 % of a round's queries failed everywhere; Bing's web search as RSS answered 10 real pages in 0.3 s, with the
# page's own address, so it goes first and is native, like the news feed.
# Probe of 2026-12-22 ("Australian companies four day week trial results productivity"): bingweb, yahoo and google all answered with
# home pages that share one word with the question, brave, mojeek and bing nothing; the news feed and the study indexes were on the
# question. So the news feed goes second, every web engine's rows are checked against the question (_on_topic), and the study
# indexes answer a web search that is still thin.
DEFAULT_BACKENDS = ("bingweb", "bingnews", "yahoo", "openalex", "bing", "google", "auto", "brave", "mojeek", "crossref")
STUDY_BACKENDS = ("openalex", "europepmc", "crossref")
KEYED_BACKENDS = ("exa", "tavily", "firecrawl")   # real indexes on the owner's own keys (research/keyed.py), asked first
NATIVE_BACKENDS = ("bingweb", "bingnews", "freerouter", *KEYED_BACKENDS, *STUDY_BACKENDS)   # answered by this module over HTTP, not by ddgs
OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"   # health and life sciences
ABSTRACT_CHARS = 2500
TRUSTED_ON_TOPIC = ("bingnews", "freerouter", *KEYED_BACKENDS)   # a feed that answered on the question, and indexes that match by meaning, not words
ENOUGH_HITS = 4               # the cascade goes on to the next engine until it has this many results
# FreeRouter's search (Exa, Tavily, Firecrawl through the gateway, research/freerouter.py) has real indexes but a small shared daily
# quota, so by default it is asked only after the free backends found nothing. PROPHET_FR_SEARCH=first asks it first (an
# interactive question), off never; a caller can also ask for it first with prefer_freerouter=True.
FREEROUTER_BACKEND = "freerouter"
BING_NEWS_RSS = "https://www.bing.com/news/search"
BING_WEB_RSS = "https://www.bing.com/search"
NATIVE_TIMEOUT_S = 15.0
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json, application/rss+xml, text/xml, */*;q=0.5"}   # feeds and indexes
NATIVE_MAX_BYTES = 2_000_000
TIMELIMIT_DAYS = {"d": 1, "w": 7, "m": 31, "y": 366}
KINDS = ("text", "news", "studies")
TIMELIMITS = ("d", "w", "m", "y")
TTL_SECONDS = {"text": 24 * 3600, "news": 6 * 3600, "studies": 24 * 3600}
TRACKING_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid"}
MAX_QUERY_CHARS = 300
REGISTRY_SOURCE = "registry"
COOLDOWN_AFTER = 3          # consecutive bad answers before a backend cools down
COOLDOWN_S = 600.0          # seconds a cooling backend is skipped
TRANSIENT_COOLDOWN_S = 90.0 # a streak ended by a timeout, connection error or rate limit cools for this long only
PACE_S = float(os.environ.get("PROPHET_SEARCH_PACE_S", "1.5"))   # least gap between two calls to one backend
TOP_UP_WAIT_S = 3.0          # the same wait once there are some results and another engine would only add to them
PACE_WAIT_S = 20.0          # longest wait for a backend's slot; a busier backend is skipped for this call
# Round 20261201-135440: at the lanes' fan-out peak (about two queries a second, ten to twenty minutes in) 70 to 93 % of queries
# failed on every backend, against 14 to 45 % in the quieter stretches; the same backends answered an idle probe. The
# engines refuse bursts, and a refused query went on to ask every other backend, which adds to the burst. Each backend's gap
# now doubles after a transient failure (up to PACE_MAX_S) and shrinks after an answer, and a query that finds every backend
# busy waits for the soonest slot (up to BUSY_WAIT_S) instead of failing.
PACE_MAX_S = 20.0
REST_MAX_S = 24 * 3600.0     # the longest a refusal that names its own wait is taken at its word
BUSY_WAIT_S = 60.0
GAP_GROWTH = 2.0
GAP_DECAY = 0.7
DISCOVER_WORKERS = 3
VARIANT_FETCH = 10          # hits asked from each variant before ranking
TRANSIENT_NAMES = frozenset({"RatelimitException", "TimeoutException", "ConnectionException"})
TRANSIENT_TEXT = re.compile(r"\b429\b|rate.?limit|timed? ?out|temporar|error sending request|connecterror|requesterror", re.I)


@dataclass
class Hit:
    title: str
    url: str
    snippet: str = ""
    date: str | None = None
    source: str = ""
    backend: str = ""
    rank: int = 0
    tier: int | None = None
    score: int | None = None


class SearchResult(list):
    """A list of Hit objects that also says which backend answered and what failed on the way.

    ``tried`` lists the backends asked (in order), ``answered`` those that gave a usable answer, empty or not. A
    ``discover`` result also carries ``variants`` (the wordings run) and ``answered_by`` (wording to backend)."""

    def __init__(self, hits=(), *, backend: str | None = None, diagnostics=None, cached: bool = False,
                 tried=None, answered=None, variants=None, answered_by=None):
        super().__init__(hits)
        self.backend = backend
        self.diagnostics: list[str] = list(diagnostics or [])
        self.cached = cached
        self.tried: list[str] = list(tried or [])
        self.answered: list[str] = list(answered or [])
        self.variants: list[str] = list(variants or [])
        self.answered_by: dict[str, str] = dict(answered_by or {})


@dataclass
class _BackendState:
    calls: int = 0
    ok: int = 0
    empty: int = 0
    failed: int = 0
    streak: int = 0
    cooling_until: float | None = None


_HEALTH: dict[str, _BackendState] = {}
_HEALTH_LOCK = threading.Lock()
_clock = time.monotonic      # tests replace this to move time
_PACE = HostThrottle(PACE_S)
# Queries that every backend refused or answered empty, with when: another lane asking the same words soon after gets the same
# nothing, and only spends the paced slots the other lanes need (round 20261201-203335: 53 % of queries failed everywhere).
NEGATIVE_TTL_S = 120.0
_FAILED: dict[str, float] = {}


def normalise_url(url: str) -> str:
    """Lower-case scheme and host, drop the fragment, the tracking parameters and a trailing slash."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in TRACKING_KEYS]
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))


def configured_backends(prefer_freerouter: bool = False) -> tuple[str, ...]:
    raw = os.environ.get("PROPHET_SEARCH_BACKENDS", "")
    names = tuple(b.strip() for b in raw.split(",") if b.strip())
    if names:
        return names
    from prophet_agent.research import freerouter, keyed
    own = keyed.configured()
    mode = os.environ.get("PROPHET_FR_SEARCH", "fallback").strip().lower()
    if mode == "off" or not freerouter.configured():
        return own + DEFAULT_BACKENDS
    if prefer_freerouter or mode == "first":
        return own + (FREEROUTER_BACKEND,) + DEFAULT_BACKENDS
    return own + DEFAULT_BACKENDS + (FREEROUTER_BACKEND,)


def _freerouter_rows(query: str, *, timelimit: str | None, max_results: int) -> list[dict]:
    """Rows from FreeRouter's search, in the shape ddgs returns. A time limit becomes a start date."""
    from prophet_agent.research import freerouter
    start = freerouter.since(TIMELIMIT_DAYS[timelimit]) if timelimit in TIMELIMIT_DAYS else None
    found = freerouter.search(query, num_results=max_results, start_date=start)
    return [{"title": r["title"], "href": r["url"], "body": r["snippet"], "date": r.get("date"),
             "source": found["model"].split("/")[0]} for r in found["results"]]


def cache_root() -> Path:
    env = os.environ.get("PROPHET_RESEARCH_CACHE")
    return Path(env).expanduser() if env else DATA / "research_cache"


def cache_key(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def read_cache(path: Path, ttl_s: float) -> dict | None:
    """The cached JSON document if it is younger than ``ttl_s``; None on any problem (a bad cache is a miss)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - float(data["saved_at"]) <= ttl_s:
            return data
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def write_cache(path: Path, data: dict) -> None:
    """Write atomically; a failed write only means the next call is live."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**data, "saved_at": time.time()}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        return


def _short(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return text[:120]


def _is_transient(exc: BaseException) -> bool:
    """A timeout, connection problem or rate limit: worth one retry. Anything else is taken as a real refusal."""
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    if isinstance(getattr(exc, "transient", None), bool):
        return exc.transient          # keyed.KeyedError says so itself
    return type(exc).__name__ in TRANSIENT_NAMES or bool(TRANSIENT_TEXT.search(str(exc)))


def _cooling_left(backend: str) -> float:
    """Seconds left in the backend's cooldown; 0 when it may be asked."""
    with _HEALTH_LOCK:
        state = _HEALTH.get(backend)
        if state is None or state.cooling_until is None:
            return 0.0
        return max(0.0, state.cooling_until - _clock())


_GAPS: dict[str, float] = {}


def _gap(backend: str) -> float:
    """The backend's current least gap between calls: PACE_S, grown by transient failures and shrunk by answers."""
    with _HEALTH_LOCK:
        return _GAPS.get(backend, PACE_S)


LOADED_VARIANTS = 2         # wordings tried per data query while the backends are saturated (otherwise MAX_VARIANTS)


def under_load() -> bool:
    """True while the search backends are saturated: most of them have a widened gap (a transient failure doubled it past twice
    PACE_S) or are cooling. Round 20261201-175429: one data query made up to six searches, 1,206 searches came from 234
    research calls, and 68 % of them failed on every backend; fewer wordings per query is less load on the same engines."""
    names = configured_backends()
    if not names:
        return False
    slow = sum(1 for b in names if _gap(b) > 2 * PACE_S or _cooling_left(b) > 0)
    return slow * 2 >= len(names)


def _asked_to_wait(error: BaseException) -> float:
    """The seconds a refusal says to stay away (Retry-After), 0 when it names none. OpenAlex allows a network about 100 free searches a
    day, then refuses for hours; it was asked again every 90 seconds all night (18 refusals in two missions, 2026-12-23)."""
    try:
        return min(max(float((getattr(error, "headers", None) or {}).get("Retry-After") or 0), 0.0), REST_MAX_S)
    except (TypeError, ValueError):
        return 0.0


def _record(backend: str, outcome: str, transient: bool = False, rest_s: float = 0.0) -> None:
    """Note one answer: ``ok``, ``empty`` or ``failed``. Three bad answers in a row start a cooldown: ten minutes, or 90
    seconds when the answer that ended the streak was a transient failure (a timeout, connection error or rate limit).
    A transient failure also doubles the backend's gap (to PACE_MAX_S at most); an answer shrinks it back toward PACE_S."""
    with _HEALTH_LOCK:
        gap = _GAPS.get(backend, PACE_S)
        if outcome == "failed" and transient:
            _GAPS[backend] = min(PACE_MAX_S, max(gap, PACE_S, 0.5) * GAP_GROWTH)
        elif outcome in ("ok", "empty", "quiet"):
            _GAPS[backend] = max(PACE_S, gap * GAP_DECAY)
        state = _HEALTH.setdefault(backend, _BackendState())
        state.calls += 1
        if outcome == "quiet":
            # A feed this module reads itself answered, and had nothing for these words (a site: query, an off-topic page
            # list): that says nothing about the feed's health, so the streak is left as it was.
            state.empty += 1
            return
        if outcome == "ok":
            state.ok += 1
            state.streak = 0
            state.cooling_until = None
            return
        state.empty += outcome == "empty"
        state.failed += outcome == "failed"
        state.streak += 1
        if rest_s > TRANSIENT_COOLDOWN_S:
            state.cooling_until = _clock() + rest_s
            state.streak = 0
        elif state.streak >= COOLDOWN_AFTER:
            state.cooling_until = _clock() + (TRANSIENT_COOLDOWN_S if transient else COOLDOWN_S)
            state.streak = 0


def backend_health() -> dict[str, dict]:
    """A snapshot of per-backend counts and seconds left in cooldown, for diagnostics."""
    with _HEALTH_LOCK:
        names = list(_HEALTH)
    return {name: {"calls": s.calls, "ok": s.ok, "empty": s.empty, "failed": s.failed,
                   "cooling_s": round(_cooling_left(name), 1)}
            for name, s in ((n, _HEALTH[n]) for n in names)}


def reset_backend_health() -> None:
    with _HEALTH_LOCK:
        _HEALTH.clear()
    with _HEALTH_LOCK:
        _GAPS.clear()
        _FAILED.clear()


def _http_get(url: str, headers: dict[str, str] | None = None) -> bytes:
    """GET a fixed search endpoint with a browser user agent; at most NATIVE_MAX_BYTES are read."""
    import urllib.request
    req = urllib.request.Request(url, headers=HTTP_HEADERS)
    for name, value in (headers or {}).items():
        req.add_unredirected_header(name, value)        # a key is never carried on to wherever a redirect points
    with urllib.request.urlopen(req, timeout=NATIVE_TIMEOUT_S) as resp:     # noqa: S310 - fixed https endpoint
        return resp.read(NATIVE_MAX_BYTES)


def _market(region: str) -> str | None:
    """'au-en' -> 'en-AU'; the worldwide 'wt-wt' and anything unreadable -> None."""
    m = re.fullmatch(r"([a-z]{2})-([a-z]{2})", str(region or "").lower())
    if not m or m.group(1) == "wt":
        return None
    return f"{m.group(2)}-{m.group(1).upper()}"


def _bing_news(query: str, *, timelimit: str | None, region: str, max_results: int, endpoint: str | None = None) -> list[dict]:
    """Bing News search as RSS: no key, real article links (the url parameter of Bing's click link), a date and a source.

    Motivation: on the panel machine ddgs answered from one backend at most (see DEFAULT_BACKENDS). The feed answered the same
    probes in under a second, and it returns nothing, not unrelated pages, when it has no match (a site: query, for one), so
    it does not crowd out a better backend later in the cascade."""
    import xml.etree.ElementTree as ET
    from datetime import datetime, timedelta, timezone
    from email.utils import parsedate_to_datetime

    params = {"q": query, "format": "rss"}
    if (mkt := _market(region)):
        params["setmkt"] = mkt
    root = ET.fromstring(_http_get(f"{endpoint or BING_NEWS_RSS}?{urlencode(params)}"))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=TIMELIMIT_DAYS[timelimit])) if timelimit in TIMELIMIT_DAYS else None
    rows = []
    for item in root.iter("item"):
        link = (item.findtext("link") or "").strip()
        real = dict(parse_qsl(urlsplit(link).query)).get("url") or link
        when = None
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            pass
        if cutoff is not None and when is not None and when < cutoff:
            continue
        source = next((c.text for c in item if c.tag.endswith("}Source") and c.text), "")
        rows.append({"title": item.findtext("title") or "", "href": real, "body": item.findtext("description") or "",
                     "date": when.date().isoformat() if when else None, "source": source})
        if len(rows) >= max_results:
            break
    return rows


def _study_rows(query: str, backend: str, *, timelimit: str | None, max_results: int) -> list[dict]:
    """Published studies from an open index (OpenAlex, Crossref or Europe PMC, no key): title, a readable address, date and abstract."""
    from datetime import date, timedelta

    since = (date.today() - timedelta(days=TIMELIMIT_DAYS[timelimit])).isoformat() if timelimit in TIMELIMIT_DAYS else None
    if backend == "openalex":
        params = {"search": query, "per-page": max_results}
        if since:
            params["filter"] = f"from_publication_date:{since}"
        rows = []
        from prophet_agent.research import freerouter
        key = freerouter._env().get("OPENALEX_API_KEY", "").strip()     # the owner's free key: a larger daily allowance
        address = f"{OPENALEX}?{urlencode(params)}"
        answer = _http_get(address, {"Authorization": f"Bearer {key}"}) if key else _http_get(address)
        for work in json.loads(answer).get("results") or []:
            places = [work.get("best_oa_location") or {}, work.get("primary_location") or {}]
            url = next((p[k] for p in places for k in ("landing_page_url", "pdf_url") if p.get(k)), None) or work.get("doi")
            words = sorted((at, w) for w, spots in (work.get("abstract_inverted_index") or {}).items() for at in spots)
            rows.append({"title": work.get("title") or "", "href": url or "", "date": work.get("publication_date"),
                         "body": " ".join(w for _, w in words)[:ABSTRACT_CHARS],
                         "source": ((work.get("primary_location") or {}).get("source") or {}).get("display_name") or ""})
        return rows
    if backend == "europepmc":
        words = query + (f" AND FIRST_PDATE:[{since} TO {date.today().isoformat()}]" if since else "")
        params = {"query": words, "format": "json", "resultType": "core", "pageSize": max_results}
        found = (json.loads(_http_get(f"{EUROPEPMC}?{urlencode(params)}")).get("resultList") or {}).get("result") or []
        return [{"title": w.get("title") or "", "date": w.get("firstPublicationDate"),
                 "href": f"https://doi.org/{w['doi']}" if w.get("doi") else
                         f"https://europepmc.org/article/{w.get('source')}/{w.get('id')}",
                 "body": re.sub(r"<[^>]+>", " ", w.get("abstractText") or "")[:ABSTRACT_CHARS],
                 "source": ((w.get("journalInfo") or {}).get("journal") or {}).get("title") or ""} for w in found]
    params = {"query": query, "rows": max_results}
    if since:
        params["filter"] = f"from-pub-date:{since}"
    rows = []
    for work in (json.loads(_http_get(f"{CROSSREF}?{urlencode(params)}")).get("message") or {}).get("items") or []:
        parts = ((work.get("issued") or {}).get("date-parts") or [[None]])[0]
        rows.append({"title": " ".join(work.get("title") or []), "href": work.get("URL") or "",
                     "date": "-".join(f"{int(n):02d}" for n in [*parts, 1, 1][:3]) if parts and parts[0] else None,
                     "body": re.sub(r"<[^>]+>", " ", work.get("abstract") or "")[:ABSTRACT_CHARS],
                     "source": " ".join(work.get("container-title") or []) or work.get("publisher") or ""})
    return rows


_STOP = frozenset("the and for with from that this into over than then are was were has have not but you your about after before "
                  "between per via vs".split())


_UNSPACED = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]")   # Thai, Lao, Burmese, Khmer, Japanese, Chinese


def _terms(text: str) -> list[str]:
    """Content words in any language, cut to a rough stem so "trials" and "trial", "companies" and "company" are one word."""
    return [t.rstrip("s")[:6] for t in re.findall(r"[^\W_]+", str(text).lower())
            if (len(t) >= 3 or t.isdigit()) and t not in _STOP]


def _on_topic(rows: list[dict], query: str) -> list[dict]:
    """Rows that carry enough of the query's own words, in their title, text or address.

    Motivation (probe of 2026-12-03): Bing's web feed answers a long query with unrelated pages some of the time ("Australia
    geopolitical risk trade disputes China 2026" returned family-court forms, then crypto-lending guides, on the same words), and an
    agent that is handed them reads a source where there is none, while the engines after it in the cascade are never asked.
    Logic: a query site:host needs that host in the address; its other words are the content words (three letters or more, or a
    number). With three or more, a row keeps when at least 40 % of them (two at the least) appear in its title, text or address; with
    fewer, when any does ("gold price" keeps "Gold at record"). Words of a script written without spaces cannot be counted this
    way, so those queries keep every row. This only drops pages that share nothing with the question: how relevant a kept page
    is stays with the ranking and the agent that reads it."""
    host = re.search(r"\bsite:([^\s]+)", query)
    words = list(dict.fromkeys(_terms(re.sub(r"\bsite:[^\s]+", " ", query))))
    need = 0 if not words or _UNSPACED.search(query) else 1 if len(words) < 3 else max(2, -(-len(words) * 2 // 5))
    kept = []
    for row in rows:
        if host and host.group(1).lower().lstrip(".") not in str(row.get("href", "")).lower():
            continue
        seen = set(_terms(" ".join(str(row.get(k, "")) for k in ("title", "body", "href"))))
        if sum(1 for w in words if w in seen) >= need:
            kept.append(row)
    return kept


def _native_rows(kind: str, query: str, backend: str, *, timelimit: str | None, region: str, max_results: int):
    """Rows from a backend this module answers itself (NATIVE_BACKENDS), in the shape ddgs returns."""
    if backend == FREEROUTER_BACKEND:
        return _freerouter_rows(query, timelimit=timelimit, max_results=max_results)
    if backend in KEYED_BACKENDS:
        from prophet_agent.research import keyed
        return keyed.search(backend, query, kind=kind, timelimit=timelimit, max_results=max_results)
    if backend in STUDY_BACKENDS:
        return _study_rows(query, backend, timelimit=timelimit, max_results=max_results)
    if backend == "bingnews":
        return _bing_news(query, timelimit=timelimit, region=region, max_results=max_results)
    if backend == "bingweb":
        # The web feed carries a date only on some pages: a page without one is kept under a time limit (it cannot be dated).
        return _bing_news(query, timelimit=timelimit, region=region, max_results=max(max_results, 10), endpoint=BING_WEB_RSS)
    raise ValueError(f"no native backend {backend!r}")


def _call_backend(kind: str, query: str, backend: str, *, timelimit: str | None, region: str, max_results: int):
    if backend in NATIVE_BACKENDS:
        return _native_rows(kind, query, backend, timelimit=timelimit, region=region, max_results=max_results)
    from ddgs import DDGS   # looked up at call time so tests can replace ddgs.DDGS

    client = DDGS()
    kwargs = {"region": region, "timelimit": timelimit, "max_results": max_results, "backend": backend}
    if kind == "news":
        return client.news(query, **kwargs)
    return client.text(query, **kwargs)


def _ask(kind: str, query: str, backend: str, *, timelimit: str | None, region: str, max_results: int,
         backoff_s: float):
    """(raw rows, None) or (None, exception). A transient exception gets one retry after a backoff."""
    for attempt in (0, 1):
        try:
            return _call_backend(kind, query, backend, timelimit=timelimit, region=region, max_results=max_results), None
        except Exception as exc:   # a failing backend must never stop the cascade
            if attempt == 0 and _is_transient(exc) and _asked_to_wait(exc) <= TRANSIENT_COOLDOWN_S:
                if backoff_s > 0:
                    time.sleep(backoff_s * 2)
                continue
            return None, exc
    return None, None


def _to_hits(raw, kind: str, backend: str) -> list[Hit]:
    hits: list[Hit] = []
    seen: set[str] = set()
    for item in list(raw or []):
        if not isinstance(item, dict):
            continue
        url = str(item.get("href") or item.get("url") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        url = normalise_url(url)
        if url in seen:
            continue
        seen.add(url)
        hits.append(Hit(
            title=" ".join(str(item.get("title") or "").split()),
            url=url,
            snippet=" ".join(str(item.get("body") or item.get("snippet") or "").split()),
            date=(str(item["date"]) if (kind == "news" or backend in NATIVE_BACKENDS) and item.get("date") else None),
            source=str(item.get("source") or "") if (kind == "news" or backend in NATIVE_BACKENDS) else "",
            backend=backend,
            rank=len(hits) + 1,
        ))
    return hits


def _validate(query: Any, kind: str, max_results: Any, timelimit: str | None) -> str:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    if len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"query is longer than {MAX_QUERY_CHARS} characters")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {list(KINDS)}")
    if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 25:
        raise ValueError("max_results must be a whole number from 1 to 25")
    if timelimit is not None and timelimit not in TIMELIMITS:
        raise ValueError(f"timelimit must be one of {list(TIMELIMITS)} or None")
    return " ".join(query.split())


_SITE = re.compile(r"\bsite:([^\s]+)", re.I)


def web_search(query: str, *, kind: str = "text", max_results: int = 8, timelimit: str | None = None,
               region: str = "wt-wt", backends: tuple[str, ...] | list[str] | None = None,
               backoff_s: float = 0.5, use_cache: bool = True, prefer_freerouter: bool = False) -> SearchResult:
    """Search the web with one wording. Never raises: failures are listed in ``result.diagnostics`` and the result is empty.

    Motivation (round 20261204-164153, four missions' sub-agents): 494 queries carried a site: operator and 230 of them (47 %) failed on
    every backend; 220 plain queries failed 28 times (13 %). Several engines return nothing for the operator, or are the busy ones.
    Logic: a site: query that found nothing is asked once more with the host as a plain word (the same words, the operator
    dropped). Rows from that host come first, other rows follow; the diagnostics say the operator was dropped, so a page from another
    host is never read as the host's own."""
    if prefer_freerouter:
        from prophet_agent.research import freerouter
        with freerouter.interactive_scope():
            return web_search(query, kind=kind, max_results=max_results, timelimit=timelimit, region=region,
                              backends=backends or configured_backends(prefer_freerouter=True), backoff_s=backoff_s,
                              use_cache=use_cache)
    found = _web_search(query, kind=kind, max_results=max_results, timelimit=timelimit, region=region, backends=backends,
                        backoff_s=backoff_s, use_cache=use_cache)
    m = _SITE.search(query) if isinstance(query, str) else None
    if found or not m:
        return found
    host = m.group(1).strip().lower().lstrip(".")
    plain = " ".join((_SITE.sub(" ", query) + " " + host).split())
    if not host or plain == " ".join(query.split()):
        return found
    second = _web_search(plain, kind=kind, max_results=max_results, timelimit=timelimit, region=region, backends=backends,
                         backoff_s=backoff_s, use_cache=use_cache)
    notes = list(found.diagnostics) + [f"site:{host} found nothing; asked again with {host} as a plain word"]
    if not second:
        return SearchResult([], backend=None, diagnostics=notes + list(second.diagnostics),
                            tried=found.tried + second.tried, answered=found.answered + second.answered)
    rows = sorted(second, key=lambda h: host not in str(h.url).lower())          # stable: the host's own pages first
    own = sum(1 for h in rows if host in str(h.url).lower())
    notes.append(f"{own} of {len(rows)} rows are from {host}; the others are other sites on the same words")
    return SearchResult(rows, backend=second.backend, diagnostics=notes, cached=second.cached,
                        tried=found.tried + second.tried, answered=found.answered + second.answered)


def _web_search(query: str, *, kind: str = "text", max_results: int = 8, timelimit: str | None = None,
                region: str = "wt-wt", backends: tuple[str, ...] | list[str] | None = None,
                backoff_s: float = 0.5, use_cache: bool = True) -> SearchResult:
    query = _validate(query, kind, max_results, timelimit)
    names = tuple(backends) if backends else STUDY_BACKENDS if kind == "studies" else configured_backends()
    if kind != "studies" and not backends and (timelimit or kind == "news" or _SITE.search(query)):
        names = tuple(b for b in names if b not in STUDY_BACKENDS)      # a study index has no news, no site: and few recent pages

    key = cache_key(kind, query, timelimit, region)
    path = cache_root() / "search" / f"{key}.json"
    if use_cache:
        cached = read_cache(path, TTL_SECONDS[kind])
        if cached and cached.get("hits"):
            hits = [Hit(**h) for h in cached["hits"]][:max_results]
            return SearchResult(hits, backend=cached.get("backend"), cached=True,
                                tried=[], answered=[cached.get("backend")])

    diagnostics: list[str] = []
    with _HEALTH_LOCK:
        failed_at = _FAILED.get(key)
    if use_cache and failed_at is not None and _clock() - failed_at < NEGATIVE_TTL_S:
        return SearchResult([], backend=None, tried=[], answered=[], diagnostics=[
            f"every backend failed on these words {int(_clock() - failed_at)} s ago; not asked again for "
            f"{int(NEGATIVE_TTL_S)} s. Other wording and another source remain available"])
    live = [b for b in names if _cooling_left(b) <= 0]
    for backend in names:
        if backend not in live:
            diagnostics.append(f"{backend}: cooling down for {int(_cooling_left(backend))} s, skipped")
    if names and not live:
        soonest = min(names, key=_cooling_left)
        diagnostics.append(f"all backends cooling; probing {soonest}")
        live = [soonest]

    tried: list[str] = []
    answered: list[str] = []
    busy: list[str] = []
    gathered: list[Hit] = []
    paced = backoff_s > 0 and PACE_S > 0

    def attempt(backend: str) -> SearchResult | None:
        tried.append(backend)
        raw, error = _ask(kind, query, backend, timelimit=timelimit, region=region, max_results=max_results,
                          backoff_s=0.0 if paced else backoff_s)   # paced: a refused call widens the gap, it is not resent
        if error is not None:
            diagnostics.append(f"{backend}: {type(error).__name__}: {_short(error)}")
            _record(backend, "failed", transient=_is_transient(error), rest_s=_asked_to_wait(error))
            return None
        answered.append(backend)
        rows = [r for r in raw or [] if isinstance(r, dict)]
        kept = rows if kind == "studies" or backend in TRUSTED_ON_TOPIC else _on_topic(rows, query)
        hits = [h for h in _to_hits(kept, kind, backend) if h.url not in {g.url for g in gathered}]
        if hits:
            _record(backend, "ok")
            gathered.extend(hits)
        else:
            _record(backend, "quiet" if backend in NATIVE_BACKENDS else "empty")
            diagnostics.append(f"{backend}: " + (f"{len(rows)} results, none about the question" if rows else "no results"))
        if kind == "studies":
            return None                 # every index is asked: one covers health, another policy, and neither says it is weak on a question
        return done() if len(gathered) >= min(ENOUGH_HITS, max_results) else None

    def done() -> SearchResult:
        if kind == "studies":           # turn about, so that no index crowds out the others
            by_index = [[h for h in gathered if h.backend == b] for b in tried]
            gathered[:] = [h for turn in itertools.zip_longest(*by_index) for h in turn if h is not None]
        if use_cache:
            write_cache(path, {"query": query, "kind": kind, "backend": gathered[0].backend, "hits": [asdict(h) for h in gathered]})
        return SearchResult(gathered[:max_results], backend=gathered[0].backend, diagnostics=diagnostics, tried=tried,
                            answered=answered)

    for index, backend in enumerate(live):
        if paced:
            # One process runs many research lanes at once; unpaced, their bursts make every backend refuse together.
            if _PACE.wait(backend, min_interval=_gap(backend), deadline=time.monotonic() + (TOP_UP_WAIT_S if gathered else PACE_WAIT_S)) is None:
                diagnostics.append(f"{backend}: busy with other searches, skipped")
                busy.append(backend)
                continue
        elif index and backoff_s > 0:
            time.sleep(backoff_s)
        found = attempt(backend)
        if found is not None:
            return found
    if gathered:
        return done()
    if busy and not answered:
        # Every backend that could answer was busy: wait for the soonest slot rather than fail the query.
        soonest = min(busy, key=lambda b: _PACE.next_slot(b))
        if _PACE.wait(soonest, min_interval=_gap(soonest), deadline=time.monotonic() + BUSY_WAIT_S) is not None:
            diagnostics.append(f"{soonest}: waited for a free slot")
            found = attempt(soonest)
            if found is not None or gathered:
                return found or done()
    diagnostics.append("every backend failed or returned nothing; try another wording, or check the network")
    if tried and not answered:           # asked, and only errors came back; an empty answer or a busy skip is not a refusal
        with _HEALTH_LOCK:
            _FAILED[key] = _clock()
    return SearchResult([], backend=None, diagnostics=diagnostics, tried=tried, answered=answered)


def _own_index(backends: tuple[str, ...] | list[str] | None) -> bool:
    """True when the engines about to be asked start with one on the owner's own keys."""
    names = tuple(backends) if backends else configured_backends()
    return bool(names) and names[0] in KEYED_BACKENDS


def discover(query: str, *, kind: str = "text", max_results: int = 8, timelimit: str | None = None,
             region: str = "wt-wt", backends: tuple[str, ...] | list[str] | None = None,
             backoff_s: float = 0.5, use_cache: bool = True, max_variants: int = MAX_VARIANTS,
             search=None) -> SearchResult:
    """Search with several wordings of a data query and merge them.

    Motivation vs Logic
    Motivation: one wording of a data query often misses the data page, while a shorter, file-word or site-targeted
    wording finds it. The agent should not have to guess which wording works.
    Logic: ``plan_query`` gives the variants. Each runs through ``web_search`` (so backend health applies), is ranked
    on its own so that a strong variant cannot fill the list, and the variants are interleaved, de-duplicated by
    normalised URL and capped at ``max_results``. Registry entries for the query's series family follow the search
    hits, labelled with source "registry" and never counted as search results.
    """
    query = _validate(query, kind, max_results, timelimit)
    # Imported here: rank imports Hit and normalise_url from this module.
    from prophet_agent.research.rank import interleave, rank_report, registry_hits

    run = search or web_search      # a caller (the web_search tool) may pass its own search function
    plan = plan_query(query)
    variants = list(plan.variants[:LOADED_VARIANTS if under_load() else max_variants])

    def ask(v: str) -> SearchResult:
        return run(v, kind=kind, max_results=max(max_results, VARIANT_FETCH), timelimit=timelimit,
                   region=region, backends=backends, backoff_s=backoff_s, use_cache=use_cache)
    # An index that matches by meaning gets the agent's own words. The rewordings are for the free engines, which match words; on
    # the owner's keys each one was a paid search for the same thing (2026-12-22: 2,000 calls went in one afternoon).
    first = [ask(variants[0])] if _own_index(backends) else []
    if first and len(first[0]) >= min(ENOUGH_HITS, max_results):
        variants = variants[:1]
    with ThreadPoolExecutor(max_workers=max(1, min(DISCOVER_WORKERS, len(variants)))) as pool:
        results = first + list(pool.map(carry_run(ask), variants[len(first):]))

    diagnostics: list[str] = []
    answered_by: dict[str, str] = {}
    per_variant: list[list[Hit]] = []
    for variant, result in zip(variants, results):
        ranked, _repeats = rank_report(list(result), queries=[query], kind=kind, data_seeking=plan.data_seeking)
        per_variant.append(ranked)
        if result.backend:
            answered_by[variant] = result.backend
        if not result:
            diagnostics.append(f"{variant!r}: " + ("; ".join(result.diagnostics[-2:]) or "no results"))

    registry = registry_hits(query)
    registry_urls = {h.url for h in registry}
    search_hits = [h for h in interleave(per_variant) if h.url not in registry_urls][:max_results]
    if not search_hits:
        diagnostics.append("no search hits for any wording; registry entries, if any, are listed separately")
    winners = list(dict.fromkeys(answered_by.values()))
    return SearchResult(search_hits + registry, backend=winners[0] if winners else None,
                        diagnostics=diagnostics, tried=[], answered=winners, variants=variants,
                        answered_by=answered_by)
