"""Web search and page reading on the owner's own search keys: Exa, Tavily and Firecrawl, several keys each.

Motivation (2026-12-22): on Prophet's free engines, 24 searches of a policy question returned 49 sources, nearly all news sites, and
every researcher fell short because it could not find a budget paper, a statistics release or an Act. One Exa call found the
release a researcher had missed in 13 tries. FreeRouter serves the same engines but through a small shared daily quota.

Logic: each engine has its keys (``EXA_API_KEY_1`` and so on, or one ``EXA_API_KEY``) read from the environment or the git-ignored
.env on every call. A call takes the next key that is not resting; a key that is refused, out of credit or rate limited rests and
the next one is asked at once. Every call that was not refused counts against one daily cap kept on disk (``PROPHET_KEYED_PER_DAY``), because
the credits are monthly and FreeRouter draws on the same accounts. When no key can answer, the caller goes on to the free
engines. A key is never logged, stored or put in an error, and nothing here raises past ``KeyedError``."""
from __future__ import annotations

import itertools
import json
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from prophet_agent.config import DATA
from prophet_agent.research import freerouter
from prophet_agent.usage import CURRENT_RUN

ENGINES = ("exa", "tavily", "firecrawl")
SLOTS = 9
PER_DAY = 400                     # about the month's credits of eighteen keys spread over the month
TIMEOUT_S = 25.0
REST_CREDIT_S = 6 * 3600.0        # out of credit or refused: asked again in a later part of the day
REST_BUSY_S = 20.0
REST_DOWN_S = 30.0
MIN_PAGE_CHARS = 200
RANGES = {"d": "day", "w": "week", "m": "month", "y": "year"}
_SITE = re.compile(r"\bsite:([^\s/]+)(\S*)", re.I)

_LOCK = threading.Lock()
_RESTING: dict[tuple[str, int], float] = {}
_FIRST = itertools.count()
_TURN = {e: itertools.count() for e in ENGINES}
_FREE_RUNS: set[str] = set()     # missions whose notebook keeps them off the paid keys (the all-day panel loop)


class KeyedError(RuntimeError):
    """No key of this engine answered. ``transient`` when asking again soon may work."""

    def __init__(self, message: str, *, transient: bool = False):
        super().__init__(message)
        self.transient = transient


def _keys(engine: str) -> list[str]:
    env, name = freerouter._env(), f"{engine.upper()}_API_KEY"
    if env.get("PROPHET_KEYED_SEARCH", "1").strip() == "0" or CURRENT_RUN.get() in _FREE_RUNS:
        return []
    found = [env.get(f"{name}_{n}", "").strip() for n in range(1, SLOTS + 1)] + [env.get(name, "").strip()]
    return list(dict.fromkeys(k for k in found if k))


def free_only(run_id: str, on: bool) -> None:
    """Keep the searches and page reads of one mission on the free engines, or give it back the paid keys."""
    with _LOCK:
        (_FREE_RUNS.add if on else _FREE_RUNS.discard)(run_id)


def configured() -> tuple[str, ...]:
    """The engines that can be asked, starting with a different one each time so their monthly credits run down together. None once
    today's cap is spent: the refusal used to count as three bad answers, so every engine was reported as "cooling down"."""
    have, first = () if spent() else tuple(e for e in ENGINES if _keys(e)), next(_FIRST)
    return have[first % len(have):] + have[:first % len(have)] if have else ()


def reset() -> None:
    """Forget which keys are resting and whose turn it is (tests)."""
    global _FIRST
    with _LOCK:
        _RESTING.clear()
        _FREE_RUNS.clear()
        _FIRST = itertools.count()
        _TURN.update({e: itertools.count() for e in ENGINES})


def per_day() -> int:
    raw = freerouter._env().get("PROPHET_KEYED_PER_DAY", "").strip()
    return int(raw) if raw.isdigit() else PER_DAY


def _budget_path():
    return DATA / "freerouter" / "keyed.json"


def used_today() -> int:
    try:
        data = json.loads(_budget_path().read_text())
        return int(data["used"]) if data.get("date") == freerouter._today() else 0
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def spent() -> bool:
    """True when there are keys and today's cap on them is used up."""
    return any(_keys(e) for e in ENGINES) and used_today() >= per_day()


def _spend() -> None:
    """Count one call that may have used a credit. A refused one used none: counted before each try, the rate-limit refusals of five
    missions running together took half of a day's cap in 28 minutes (2026-12-22)."""
    with _LOCK:
        used = used_today()
        path = _budget_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"date": freerouter._today(), "used": used + 1}))
            tmp.replace(path)
        except OSError:
            pass                  # an unwritable file must not stop research


def _post(url: str, headers: dict[str, str], body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={**headers, "Content-Type": "application/json", "User-Agent": "prophet-research/1"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _ask(engine: str, url: str, body: dict) -> dict:
    """POST with the engine's next free key, then the one after it, until one answers."""
    keys, turn = _keys(engine), next(_TURN[engine])
    if not keys:
        raise KeyedError(f"{engine} has no key")
    why, transient = "every key is resting", True
    for k in range(len(keys)):
        slot = (turn + k) % len(keys)
        if _RESTING.get((engine, slot), 0.0) > time.monotonic():
            continue
        if used_today() >= per_day():
            raise KeyedError(f"today's cap of {per_day()} searches on the owner's keys is spent (PROPHET_KEYED_PER_DAY)")
        auth = {"x-api-key": keys[slot]} if engine == "exa" else {"Authorization": f"Bearer {keys[slot]}"}
        try:
            got = _post(url, auth, body)
            _spend()
            return got
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404, 422):
                raise KeyedError(f"{engine} refused the request (HTTP {exc.code})") from None      # no other key changes that
            wait = freerouter._retry_after(exc.headers)
            rest = REST_CREDIT_S if exc.code in (401, 402, 403, 432, 433) else (wait or REST_BUSY_S) if exc.code == 429 else REST_DOWN_S
            why, transient = f"HTTP {exc.code}", rest < REST_CREDIT_S
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            _spend()                                       # no answer came back, so it may have been charged
            rest, why, transient = REST_DOWN_S, type(exc).__name__, True
        with _LOCK:
            _RESTING[(engine, slot)] = time.monotonic() + rest
    raise KeyedError(f"no {engine} key answered (last: {why})", transient=transient)


def _row(title: Any, url: Any, text: Any, date: Any) -> dict | None:
    if not str(url or "").startswith(("http://", "https://")):
        return None
    return {"title": " ".join(str(title or "").split()), "href": str(url), "body": " ".join(str(text or "").split())[:700],
            "date": str(date)[:10] if re.match(r"\d{4}-\d{2}-\d{2}", str(date or "")) else None, "source": ""}


def search(engine: str, query: str, *, kind: str = "text", timelimit: str | None = None, max_results: int = 8) -> list[dict]:
    """Rows in the shape search.py reads ({title, href, body, date}). ``site:host`` becomes the engine's own host filter."""
    n = max(1, min(int(max_results), 10))
    hosts = [m.group(1).lower().lstrip(".") for m in _SITE.finditer(query)]
    words = " ".join(_SITE.sub(lambda m: m.group(2).replace("/", " "), query).split()) or " ".join(hosts)
    if engine == "exa":
        days = {"d": 1, "w": 7, "m": 31, "y": 366}.get(timelimit or "")
        data = _ask(engine, "https://api.exa.ai/search", {
            "query": words, "type": "auto", "numResults": n, "contents": {"highlights": True},
            **({"includeDomains": hosts} if hosts else {}), **({"category": "news"} if kind == "news" else {}),
            **({"startPublishedDate": freerouter.since(days)} if days else {})})
        rows = [_row(r.get("title"), r.get("url"), " ".join(r.get("highlights") or []), r.get("publishedDate"))
                for r in data.get("results") or [] if isinstance(r, dict)]
    elif engine == "tavily":
        data = _ask(engine, "https://api.tavily.com/search", {
            "query": words, "search_depth": "basic", "topic": "news" if kind == "news" else "general", "max_results": n,
            **({"include_domains": hosts} if hosts else {}), **({"time_range": RANGES[timelimit]} if timelimit in RANGES else {})})
        rows = [_row(r.get("title"), r.get("url"), r.get("content"), r.get("published_date"))
                for r in data.get("results") or [] if isinstance(r, dict)]
    elif engine == "firecrawl":
        source = "news" if kind == "news" else "web"
        data = _ask(engine, "https://api.firecrawl.dev/v2/search", {
            "query": " ".join([words, *(f"site:{h}" for h in hosts)])[:500], "limit": n, "sources": [source],
            **({"tbs": f"qdr:{timelimit}"} if timelimit else {})})
        rows = [_row(r.get("title"), r.get("url"), r.get("description") or r.get("snippet"), r.get("date"))
                for r in (data.get("data") or {}).get(source) or [] if isinstance(r, dict)]
    else:
        raise ValueError(f"engine must be one of {list(ENGINES)}")
    return [r for r in rows if r]


def read(url: str) -> dict:
    """The text of one public page that Prophet's own fetch could not read: Tavily's reader, then Firecrawl's, which runs the
    page's scripts. Returns {"content", "title", "engine"}; KeyedError when neither gives MIN_PAGE_CHARS characters."""
    notes, transient = [], False
    for engine in ("tavily", "firecrawl"):
        if not _keys(engine):
            continue
        try:
            if engine == "tavily":
                got = (_ask(engine, "https://api.tavily.com/extract", {"urls": [url], "extract_depth": "basic"}).get("results") or [{}])[0]
                content, title = str(got.get("raw_content") or ""), str(got.get("title") or "")
            else:
                got = _ask(engine, "https://api.firecrawl.dev/v2/scrape", {"url": url, "formats": ["markdown"], "onlyMainContent": True}).get("data") or {}
                content, title = str(got.get("markdown") or ""), str((got.get("metadata") or {}).get("title") or "")
        except KeyedError as exc:
            notes.append(str(exc))
            transient = transient or exc.transient
            continue
        if len(content.strip()) >= MIN_PAGE_CHARS:
            return {"content": content, "title": title, "engine": engine}
        notes.append(f"{engine} read {len(content.strip())} characters")
    raise KeyedError("; ".join(notes) or "no reader has a key", transient=transient)
