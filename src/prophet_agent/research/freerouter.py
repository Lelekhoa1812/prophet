"""FreeRouter's research services: web search (Exa, Tavily, Firecrawl), page reading (Jina Reader) and passage reranking.

Motivation: Prophet's own search scrapes DuckDuckGo and Bing feeds, which often answer nothing on the panel machine (search.py
keeps the record), and its fetch is refused by sites that block data-centre addresses (403s, bot walls) and does not read PDFs at
all. The FreeRouter gateway the planner already uses (sk-fr- key in FREEROUTE_API_KEY) now serves search engines with real
indexes and a reader that fetches from its own address and reads PDFs.

Logic: one small client. Keys are read from the environment or the git-ignored .env on every call and never logged, stored or
put in an error. Each service has a daily budget kept on disk, because the gateway's search quota is small and shared (about
45 Exa, 30 Tavily and 15 Firecrawl searches a day across every caller) and one panel round makes hundreds of queries; a
spent budget, a 429 with Retry-After or a 402 make the service step aside until it may be asked again, and the callers fall
back to their free paths. Nothing here raises past ``FreeRouterError``.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from prophet_agent.config import DATA, load_dotenv_values

DEFAULT_BASE_URL = "https://free-router-olive.vercel.app/v1"
SEARCH_MODELS = ("exa/search", "tavily/search", "firecrawl/search")
READER_MODEL = "jina/reader"
# The 1b model scored a passage that answers the question 0.034 against 0.022 for an unrelated one; the 8b model 0.20 against 0.03.
RERANK_MODEL = "nvidia/nvidia/nemotron-3.5-rerank-8b"
# Daily budgets per service, overridable with PROPHET_FR_<SERVICE>_PER_DAY. Search sits under the gateway's shared daily quota
# so interactive questions keep working while missions run; the reader has no daily quota upstream (about 20 pages a minute).
DEFAULT_BUDGETS = {"search": 40, "extract": 200, "rerank": 300}
# Calls held back for interactive questions: a background caller (a mission's fallback search) stops this many short of the
# budget, so a mission whose free search engines are failing cannot spend the day's searches before a person asks something.
DEFAULT_RESERVES = {"search": 15, "extract": 40, "rerank": 50}
TIMEOUTS_S = {"search": 55.0, "extract": 45.0, "rerank": 30.0}
MIN_PAGE_CHARS = 200          # a read under this is a cookie wall, a sign-in page or a script shell (the gateway's own rule)
MAX_COOLDOWN_S = 3600.0


class FreeRouterError(Exception):
    """A call that did not give a usable answer. ``code`` is the gateway's error code (or a local one: not_configured,
    budget_spent, cooling, network), ``status`` the HTTP status when there was one."""

    def __init__(self, message: str, *, code: str = "error", status: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.retry_after = retry_after


_INTERACTIVE: contextvars.ContextVar[bool] = contextvars.ContextVar("freerouter_interactive", default=False)


@contextlib.contextmanager
def interactive_scope():
    """Calls made inside count as interactive (a person is waiting): they may use the reserve. Thread pools do not inherit it;
    set it inside the worker."""
    token = _INTERACTIVE.set(True)
    try:
        yield
    finally:
        _INTERACTIVE.reset(token)


def in_interactive_scope() -> bool:
    return _INTERACTIVE.get()


_LOCK = threading.Lock()
_COOLING: dict[str, float] = {}        # service or model -> monotonic time it may be asked again


def _env() -> dict[str, str]:
    return {**load_dotenv_values(), **os.environ}


def configured() -> bool:
    """A key is set and the tools are not switched off (PROPHET_FREEROUTER_TOOLS=0; the offline tests set it)."""
    env = _env()
    return env.get("PROPHET_FREEROUTER_TOOLS", "1").strip() != "0" and bool(env.get("FREEROUTE_API_KEY", "").strip())


def _key() -> str:
    raw = _env().get("FREEROUTE_API_KEY", "").strip()
    return raw.split(",")[0].strip()


def base_url() -> str:
    return (_env().get("FREEROUTE_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")


def budget_path() -> Path:
    return DATA / "freerouter" / "budget.json"


def daily_budget(service: str) -> int:
    raw = _env().get(f"PROPHET_FR_{service.upper()}_PER_DAY", "")
    try:
        return max(0, int(raw)) if raw.strip() else DEFAULT_BUDGETS[service]
    except ValueError:
        return DEFAULT_BUDGETS[service]


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _read_budget() -> dict:
    try:
        data = json.loads(budget_path().read_text())
        return data if isinstance(data, dict) and data.get("date") == _today() else {"date": _today(), "used": {}}
    except (OSError, ValueError):
        return {"date": _today(), "used": {}}


def usage() -> dict:
    """Today's calls per service against the budget, for diagnostics and the settings view."""
    with _LOCK:
        used = _read_budget().get("used", {})
    return {s: {"used": int(used.get(s, 0)), "budget": daily_budget(s), "reserve": reserve(s)} for s in DEFAULT_BUDGETS}


def reserve(service: str) -> int:
    raw = _env().get(f"PROPHET_FR_{service.upper()}_RESERVE", "")
    try:
        return max(0, int(raw)) if raw.strip() else DEFAULT_RESERVES[service]
    except ValueError:
        return DEFAULT_RESERVES[service]


def _spend(service: str, interactive: bool = False) -> None:
    """Count one dispatched call against today's budget, or refuse it. Counted before the call: a refused or failed call
    still used the gateway's admission window. A background call stops ``reserve(service)`` short of the budget."""
    with _LOCK:
        data = _read_budget()
        used = int(data["used"].get(service, 0))
        cap = daily_budget(service) if interactive else max(0, daily_budget(service) - reserve(service))
        if used >= cap:
            which = "" if interactive else " for background research (the rest is kept for interactive questions)"
            raise FreeRouterError(f"today's {service} budget of {cap} calls{which} is spent", code="budget_spent")
        data["used"][service] = used + 1
        path = budget_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.replace(path)
        except OSError:
            pass                       # an unwritable budget file must not stop research; the in-memory cooling still applies


def cooling_left(name: str) -> float:
    with _LOCK:
        return max(0.0, _COOLING.get(name, 0.0) - time.monotonic())


def _cool(name: str, seconds: float) -> None:
    with _LOCK:
        _COOLING[name] = max(_COOLING.get(name, 0.0), time.monotonic() + min(max(seconds, 1.0), MAX_COOLDOWN_S))


def reset() -> None:
    """Forget cooling state (tests)."""
    with _LOCK:
        _COOLING.clear()


def _retry_after(headers: Any) -> float | None:
    try:
        value = headers.get("Retry-After") if headers is not None else None
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _post(path: str, body: dict, timeout: float) -> dict:
    """POST JSON to the gateway and return the decoded body, or raise FreeRouterError. The key never enters a message."""
    req = urllib.request.Request(base_url() + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json",
                                          "User-Agent": "prophet-research/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode("utf-8", "replace")).get("error") or {}
        except (ValueError, AttributeError):
            err = {}
        code = str(err.get("code") or err.get("type") or f"http_{exc.code}")
        message = str(err.get("message") or "")[:160]
        if exc.code == 402 and not message:
            # The gateway sent no text (seen 2026-12-17). Say what the owner must do, not a bare status.
            message = "the gateway account needs credit or a plan change; top it up at the gateway"
        raise FreeRouterError(f"HTTP {exc.code} {code}: {message}", code=code, status=exc.code,
                              retry_after=_retry_after(exc.headers)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FreeRouterError(f"network: {type(exc).__name__}", code="network") from None
    except ValueError:
        raise FreeRouterError("the gateway answered with a body that is not JSON", code="bad_body") from None


def _call(service: str, name: str, path: str, body: dict, interactive: bool = False) -> dict:
    """One budgeted call. ``name`` is what cools down on a rate limit (a search model, or the service)."""
    if not configured():
        raise FreeRouterError("FreeRouter is not configured (no FREEROUTE_API_KEY)", code="not_configured")
    left = cooling_left(name)
    if left > 0:
        raise FreeRouterError(f"{name} is resting for {int(left)} s after a rate limit", code="cooling")
    _spend(service, interactive or in_interactive_scope())
    try:
        return _post(path, body, TIMEOUTS_S[service])
    except FreeRouterError as exc:
        if exc.status == 429:
            # provider_quota_exhausted is the month's or day's credit: rest an hour; a busy window rests for Retry-After.
            _cool(name, MAX_COOLDOWN_S if exc.code in ("provider_quota_exhausted", "quota_exhausted") else (exc.retry_after or 20.0))
        elif exc.status in (402, 403):
            _cool(name, MAX_COOLDOWN_S)
        elif exc.status is not None and exc.status >= 500 or exc.code == "network":
            _cool(name, 30.0)
        raise


def search(query: str, *, num_results: int = 8, start_date: str | None = None, end_date: str | None = None,
           include_domains: list[str] | None = None, read_results: int = 0, read_max_chars: int = 6000,
           models: tuple[str, ...] = SEARCH_MODELS, interactive: bool = False) -> dict:
    """Search with the first search model that answers. Returns {"model", "results": [{title, url, snippet, date, page?}],
    "notes"}. A model that is rate limited or out of credit is skipped for this and later calls until it may be asked again.
    Raises FreeRouterError only when no model answered."""
    body: dict[str, Any] = {"query": str(query)[:2000], "num_results": max(1, min(int(num_results), 10)), "contents": "highlights"}
    if start_date:
        body["start_published_date"] = start_date
    if end_date:
        body["end_published_date"] = end_date
    if include_domains:
        body["include_domains"] = [d for d in include_domains if d][:20]
    if read_results:
        body["read_results"] = max(0, min(int(read_results), 5))
        body["read_max_chars"] = max(1000, min(int(read_max_chars), 50000))
    notes: list[str] = []
    last: FreeRouterError | None = None
    for model in models:
        if model == "firecrawl/search" and len(body["query"]) > 500:
            continue
        try:
            data = _call("search", model, "/search", {**body, "model": model}, interactive)
        except FreeRouterError as exc:
            notes.append(f"{model}: {exc}")
            last = exc
            if exc.code in ("budget_spent", "not_configured") or exc.status in (400, 401):
                break                  # no other model can change a spent budget, a bad request or a refused key
            continue
        rows = []
        for item in data.get("data") or []:
            if not isinstance(item, dict) or not str(item.get("url") or "").startswith(("http://", "https://")):
                continue
            highlights = item.get("highlights")
            snippet = " ".join(highlights) if isinstance(highlights, list) else str(item.get("text") or highlights or "")
            row = {"title": " ".join(str(item.get("title") or "").split()), "url": item["url"],
                   "snippet": " ".join(snippet.split())[:600],
                   "date": str(item.get("published_date") or "")[:10] or None}
            page = item.get("page")
            if isinstance(page, dict) and len(str(page.get("content") or "")) >= MIN_PAGE_CHARS:
                row["page"] = {"final_url": page.get("final_url") or item["url"], "title": page.get("title") or row["title"],
                               "content": page.get("content"), "truncated": bool(page.get("truncated"))}
            rows.append(row)
        return {"model": model, "results": rows, "notes": notes}
    raise last or FreeRouterError("no search model answered", code="unavailable")


def extract(url: str, *, interactive: bool = False) -> dict:
    """The readable text of one public page through the gateway's reader, which fetches from its own address and reads PDFs.
    Returns {"final_url", "title", "content", "published_time"}; a read under MIN_PAGE_CHARS characters raises."""
    data = _call("extract", "extract", "/extract", {"url": url, "model": READER_MODEL}, interactive)
    page = data.get("page") if isinstance(data.get("page"), dict) else data
    content = str(page.get("content") or page.get("text") or "")
    if len(content.strip()) < MIN_PAGE_CHARS:
        raise FreeRouterError(f"the reader returned {len(content.strip())} characters (a wall or a script shell)",
                              code="too_short")
    return {"final_url": str(page.get("final_url") or page.get("url") or url), "title": str(page.get("title") or ""),
            "content": content, "published_time": page.get("published_time") or page.get("publishedTime")}


def rerank(query: str, documents: list[str], *, top_n: int | None = None, interactive: bool = False) -> list[tuple[int, float]]:
    """(index into documents, relevance) pairs, most relevant first."""
    docs = [str(d)[:200_000] for d in documents][:100]
    body: dict[str, Any] = {"model": RERANK_MODEL, "query": str(query)[:8192], "documents": docs, "truncate": "END"}
    if top_n:
        body["top_n"] = max(1, min(int(top_n), len(docs)))
    data = _call("rerank", "rerank", "/rerank", body, interactive)
    rows = data.get("results") or data.get("data") or []
    out = [(int(r["index"]), float(r.get("relevance_score", r.get("score", 0.0)))) for r in rows
           if isinstance(r, dict) and isinstance(r.get("index"), int)]
    return sorted(out, key=lambda p: -p[1])


def since(days: int, today: date | None = None) -> str:
    """The ISO date ``days`` before today, for start_date."""
    return ((today or datetime.now(timezone.utc).date()) - timedelta(days=days)).isoformat()
