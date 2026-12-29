"""The web research tools the goal loop can call: search, fetch one page, search a page already read, and a combined
research pass.

Motivation vs Logic
Motivation: the planner needs outside facts with sources it can cite. One search rarely gives enough; reading whole pages
floods the context. The planner should be able to ask for several angles at once and get back quotable passages, each
tied to a page fingerprint, plus a list of what could not be read.
Logic: each tool validates its arguments strictly (unknown names are refused and the allowed ones are named), then calls
the research modules. web_research works in rounds: round 0 reads the primary registry pages for the series family (no
search, the same fetch path as any page), round 1 searches the queries and reads the top new pages. Repeats are removed by
normalised URL and near-identical title, and URLs the planner already read (exclude_urls) are never fetched again. Each
call reports metrics (domains, tier-1 sources, dated sources, date range, new and duplicate counts) so that the planner
can stop when a round adds nothing. find_in_page reads only the research cache, so a page already fetched is searched
again (for a table, say) without a second download. The tools are idempotent: the ledger keeps the result of a finished call, so a
resumed mission never searches or fetches twice, and the duplicate check uses only the arguments, never earlier calls.
The observe function trims what the planner sees to about 9,000 characters and says how much was cut; the ledger keeps
all. No tool runs JavaScript, submits a form or opens a file:// URL.
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from prophet_agent.research.events import dated_events, iso_day
from prophet_agent.research.fetch import HTML_MEDIA, Page, fetch_page, looks_like_data_table, store_abstract, stored_page
from prophet_agent.research.passages import Passage, best_passages, score_passages, select_passages, stated_date, with_spans
from prophet_agent.research.primary import (REGIONAL_FAMILIES, detect_family, family_names, is_us_grid_query,
                                            is_us_region, registry_pages, resolve_family)
from prophet_agent.usage import carry_run
from prophet_agent.research.rank import credibility, host_of, parse_date, rank_hits, rank_report
from prophet_agent.research.queryplan import is_data_seeking
from prophet_agent.research import keyed
from prophet_agent.research.search import (KINDS, REGISTRY_SOURCE, STUDY_BACKENDS, TRANSIENT_TEXT, Hit, discover,
                                           normalise_url, web_search)
from prophet_agent.runtime.runner import Tool
from prophet_agent.tools.arguments import settle

WORKERS = 4
# Eleven panel rounds (2026-11-30): 524 of 2,374 web_research calls returned no source; 472 of them because every backend
# timed out or refused the connection, not because nothing matched. When the same query ran again later in the mission,
# 122 of 218 found sources; 254 were never asked again, so their lanes came back empty. Round 20261130-111357 measured the
# first version (every stalled query asked again after 60 s): it fired on 142 of 236 calls and recovered 35 of 506 queries,
# rescuing 5 of the 59 calls whose every query had stalled, because 60 s is inside the backends' 90 s transient cooldown and
# most calls had sources from their other queries or the registry anyway. A retry now runs only for a call that would
# come back empty (every query stalled, no registry page read), after the cooldown has passed.
RETRY_WAIT_S = 95.0
_sleep = time.sleep
MAX_QUERIES = 8
MAX_QUERY_CHARS = 300
MAX_FETCH = 8
MAX_PASSAGES_PER_PAGE = 6
PASSAGE_SEEN_CHARS = 500
OBSERVE_CHARS = 9000
RECENCY = {"day": ("d", 1), "week": ("w", 7), "month": ("m", 31), "year": ("y", 366)}
SEARCH_ARGS = {"query", "kind", "max_results", "recency"}
FETCH_ARGS = {"url", "queries", "max_chars", "start", "render"}
RESEARCH_ARGS = {"queries", "kind", "recency", "fetch_top", "passages_per_page", "exclude_urls", "family", "region",
                 "units", "data_end", "horizon_end"}
MAX_EXCLUDE = 200
MAX_REGISTRY = 6
MIN_USABLE_CHARS = 100   # a fetched page with less text than this is thin: it counts as failed and is backfilled (A3-07)
MAX_CHARS_LIMIT = 20000  # the web_fetch schema cap; a larger request is clamped and the clamp is reported (A3-07)
FIND_ARGS = {"url", "queries", "regex"}
MAX_FIND_PASSAGES = 6    # passages find_in_page returns, for queries or for regex matches
MAX_REGEX_CHARS = 200    # the longest regex find_in_page accepts
REGEX_CONTEXT = 350      # characters of page text on each side of a regex match
MAX_REGEX_SCAN = 500     # matches looked at before find_in_page stops scanning a page
FETCH_PASSAGES = 4       # passages web_fetch returns when no size is asked for
LINKS_LISTED = 8         # links of a page's own text listed on a page read, the ones nearest the queries first
TABLES_LISTED = 8        # data tables listed on a page result; the rest are counted
TABLE_HEADER_COLUMNS = 8 # header names listed per table
TABLE_NAME_CHARS = 40    # characters kept per header name


def _allow(args: Any, allowed: set[str]) -> dict:
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    args = settle(args, allowed)
    extra = sorted(set(args) - allowed)
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: {sorted(allowed)}")
    return args


def _int(args: dict, name: str, default: int, low: int, high: int) -> int:
    """How many pages, passages or results a look-up may use. It is an allowance, not part of the question, so a count outside the
    limits is read as the nearest one allowed instead of costing the agent the whole call (mission TENNIS, 2026-12-22)."""
    value = args.get(name)
    if value is None:
        return default
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a whole number from {low} to {high}")
    return max(low, min(high, int(value)))


def _query(value: Any, name: str = "query") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    if len(value) > MAX_QUERY_CHARS:
        raise ValueError(f"{name} is longer than {MAX_QUERY_CHARS} characters")
    return " ".join(value.split())


def _queries(value: Any, *, low: int, high: int) -> list[str]:
    """The query list, with the first `high` kept when more are sent.

    Motivation: panel NEM (2026-11-26) sent web_fetch nine queries and was refused five times in a row with the same
    error, until the stall rule stopped the mission. A list that is only too long has a safe repair.
    Logic: a single string becomes a one-item list; a list longer than `high` keeps its first `high` items, in order.
    Empty lists and non-text items are still refused.
    """
    if isinstance(value, str):
        value = [value]
    if isinstance(value, list) and len(value) > high:
        value = value[:high]
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise ValueError(f"queries must be a list of {low} to {high} search strings, each a different angle")
    return [_query(q, "each query") for q in value]


def _kind(args: dict) -> str:
    kind = args.get("kind", "text")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {list(KINDS)}")
    return kind


def _recency(args: dict, texts: list[str] | None = None) -> tuple[str | None, float | None]:  # noqa: ARG001
    """The recency window the caller asked for, kept as asked.

    Deep research (2026-12-23): the window was dropped silently whenever every query looked like a dataset or a history (a word
    such as "monthly" or "data" was enough), so the caller's explicit window was never applied and the result did not say so.
    Logic: an explicit recency is applied whatever the words of the query. ``texts`` is kept for the callers and is not read."""
    value = args.get("recency")
    if value is None:
        return None, None
    if value not in RECENCY:
        raise ValueError(f"recency must be one of {list(RECENCY)} or left out")
    return RECENCY[value]


def _exclude(value: Any) -> set[str]:
    """Normalised URLs the planner has already read; they are counted as repeats and never fetched again."""
    if value is None:
        return set()
    if not isinstance(value, list) or len(value) > MAX_EXCLUDE:
        raise ValueError(f"exclude_urls must be a list of up to {MAX_EXCLUDE} http or https addresses")
    keys = set()
    for item in value:
        if not isinstance(item, str) or not item.strip().lower().startswith(("http://", "https://")):
            raise ValueError("each exclude_urls entry must be an http or https address")
        keys.add(normalise_url(item.strip()))
    return keys


def _family(args: dict) -> str | None:
    """The series family whose official pages the caller asked for (aliases such as 'tariffs' are mapped), or None.

    It is never guessed from the query words: a question about a four-day week that said "labour" got the unemployment series on
    top of all 20 of its searches (mission FOURDAY, 2026-12-22), and a guessed regional family refused to search at all."""
    value = args.get("family")
    return resolve_family(value) if isinstance(value, str) else None


def _short_text(args: dict, name: str, limit: int) -> str:
    value = args.get(name)
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{name} must be a string of up to {limit} characters or left out")
    return " ".join(value.split())


def _transient_only(result: Any) -> bool:
    """No hit, no backend answered, and the failures were timeouts, refused connections or rate limits."""
    diags = list(getattr(result, "diagnostics", None) or [])
    return (not result and not getattr(result, "answered", None) and bool(diags)
            and any(TRANSIENT_TEXT.search(d) for d in diags))


def _scope_queries(queries: list[str], region: str, units: str) -> tuple[list[str], list[dict]]:
    """The queries to send, scoped to the data's region and units (A4-08), and the queries dropped because they name
    US grid operators for a region that is not the United States (A3-06). Without a region nothing is added."""
    kept, dropped = [], []
    for query in queries:
        if region and not is_us_region(region) and is_us_grid_query(query):
            dropped.append({"query": query, "why": f"names US grid operators; the data's region is {region!r}"})
            continue
        extra = [part for part in (region, units) if part and part.lower() not in query.lower()]
        kept.append(" ".join([query, *extra]))
    return kept, dropped


def _date_of(page, hit: Hit | None) -> tuple[str | None, str]:
    """The page's own publication date when it has one; then a date the text states about itself ("released November
    10", source 'text', or 'text_year_inferred' when the year is not written); then the search engine's news date."""
    if page.date and page.date_source != "none":
        return page.date, page.date_source
    hit_year = parse_date(hit.date).year if hit is not None and hit.date and parse_date(hit.date) else None
    stated = stated_date(page.text, hit_year or datetime.now(timezone.utc).year)
    if stated:
        return stated[0], "text" if stated[1] else "text_year_inferred"
    if hit is not None and hit.date and parse_date(hit.date):
        return hit.date, "search"
    return None, "none"


def _dedupe_queries(queries: list[str]) -> tuple[list[str], int]:
    """Queries with case and spacing ignored, first occurrence kept; and how many were repeats (A3-07, round 3:
    the electricity researcher sent 96 query strings, 45 distinct)."""
    seen, kept = set(), []
    for query in queries:
        key = " ".join(query.lower().split())
        if key not in seen:
            seen.add(key)
            kept.append(query)
    return kept, len(queries) - len(kept)


def _fetch_with_backfill(ranked: list[Hit], fetch_top: int) -> tuple[list[tuple[Hit, Page]], list[dict]]:
    """Read ranked candidates until fetch_top are usable (ok and at least MIN_USABLE_CHARS of text), with at most
    2 x fetch_top attempts. Returns the usable (hit, page) pairs and the failed or thin attempts (A3-07: round 3 WTI
    run had 3 failed search pages, so the cap of 6 was spent and the OPEC+ page was never read)."""
    usable: list[tuple[Hit, Page]] = []
    failed: list[dict] = []
    index, cap = 0, 2 * fetch_top
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        while len(usable) < fetch_top and index < len(ranked) and index < cap:
            batch = ranked[index:index + min(fetch_top - len(usable), cap - index)]
            index += len(batch)
            for hit, page in zip(batch, pool.map(carry_run(lambda h: fetch_page(h.url)), batch)):
                unread = page.note or "fetch failed" if not page.ok else "" if len(page.text) >= MIN_USABLE_CHARS else "thin"
                if unread and hit.backend in STUDY_BACKENDS and len(hit.snippet) >= MIN_USABLE_CHARS:
                    # Most journals refuse a reader, and the abstract the index gave is still evidence.
                    page = store_abstract(hit.url, hit.title, hit.date, hit.snippet, unread)
                if not page.ok:
                    failed.append({"url": hit.url, "why": page.note or "fetch failed", "origin": "search"})
                elif len(page.text) < MIN_USABLE_CHARS:
                    failed.append({"url": hit.url, "why": f"thin: {len(page.text)} characters of text",
                                   "origin": "search"})
                else:
                    usable.append((hit, page))
    return usable, failed


def _metrics(sources: list[dict]) -> dict:
    """Coverage of one call: how many domains, how many official sources, how many dated, and the date range."""
    stamps = [(parse_date(s["date"]), s["date"]) for s in sources if s.get("date") and parse_date(s["date"])]
    newest = max(stamps)[0].date().isoformat() if stamps else None
    oldest = min(stamps)[0].date().isoformat() if stamps else None
    return {"unique_domains": len({host_of(s["final_url"] or s["url"]) for s in sources}),
            "tier1_sources": sum(1 for s in sources if s["tier"] == 1),
            "dated_sources": len(stamps), "newest_date": newest, "oldest_date": oldest,
            "new_sources": len(sources)}


def _hit_view(hit) -> dict:
    return {"rank": hit.rank, "title": hit.title, "url": hit.url, "snippet": hit.snippet, "date": hit.date,
            "source": hit.source, "tier": hit.tier, "backend": hit.backend}


def _page_view(page, url: str) -> dict:
    tier, _ = credibility(page.final_url or url)
    return {"url": url, "final_url": page.final_url, "title": page.title, "date": page.date,
            "date_source": page.date_source, "tier": tier,
            "ok": page.ok, "sha256": page.sha256, "chars": len(page.text), "note": page.note,
            "cached": page.cached}


_FILE_LINK_NOTE = ("file_links are the data files this page links to. download_web_data with one of those "
                   "urls is the usual way to land one. Do not invent a path.")


def _with_file_links(out: dict, page: Page) -> dict:
    if not page.file_links:
        return out
    out["file_links"] = page.file_links
    out["note"] = "; ".join(part for part in (out.get("note"), _FILE_LINK_NOTE) if part)
    return out


SPENT_NOTE = ("today's allowance on the full web index is used up, so only free news-heavy engines were searched and official pages are "
              "often missed. Go to the publisher directly (search_open_data, download_open_data, or web_fetch on its address), and say in "
              "the report that search was limited")


def _limits(out: dict) -> dict:
    """The result, saying so when the owner's search keys have reached today's cap. Without it a researcher read thin results as
    "nothing is published" (mission HOUSING, 2026-12-22)."""
    return {**out, "search_limit": SPENT_NOTE} if keyed.spent() else out


def web_search_tool(args: Any, key: str) -> dict:
    return _limits(_web_search_tool(args, key))


def web_research_tool(args: Any, key: str) -> dict:
    return _limits(_web_research_tool(args, key))


def _web_search_tool(args: Any, _key: str) -> dict:
    if isinstance(args, dict):
        args = dict(args)
        # Live SPX c621cbb1 (2026-12-25): the planner sent queries, a list, instead of query. The first angle is searched.
        if "query" not in args and isinstance(args.get("queries"), list) and args["queries"]:
            first = args["queries"][0]
            if isinstance(first, str):
                args["query"] = first
        args.pop("queries", None)
    args = _allow(args, SEARCH_ARGS)
    query = _query(args.get("query"))
    kind = _kind(args)
    max_results = _int(args, "max_results", 8, 1, 10)
    timelimit, days = _recency(args, [query])
    # A data-seeking query runs several wordings (discover); registry entries never count as search hits and follow them.
    # On 2026-11-26 "NVDA historical stock price CSV download" showed SEC and Federal Reserve registry pages first.
    if kind == "text" and is_data_seeking(query):
        result = discover(query, kind=kind, max_results=max_results, timelimit=timelimit, search=web_search)
    else:
        result = web_search(query, kind=kind, max_results=max_results, timelimit=timelimit)
    found = [h for h in result if h.source != REGISTRY_SOURCE]
    hits = [_hit_view(h) for h in rank_hits(found, recency_days=days, queries=[query], kind=kind)]
    # A registry entry that is itself the data file (the NOAA daily CO2 file) is always listed, because search did not return it and
    # the planner then invented an address. It follows the search hits: an S&P 500 file led the results for Nvidia's price.
    registry = _registry_hits(query)
    files = [h for h in registry if _is_data_file_url(h["url"])]
    # The family is read from words in the query, so for "RBA cash rate" these were the US, European, UK and Japanese central banks
    # (2026-12-22). They are for a search that found nothing, not an addition to one that worked.
    pages = [h for h in registry if not _is_data_file_url(h["url"])] if not hits else []
    ordered = hits + files + pages
    out: dict[str, Any] = {"query": query, "kind": kind, "backend": result.backend, "cached": result.cached,
                           "hits": [dict(h, rank=i + 1) for i, h in enumerate(ordered)]}
    if not hits:
        out["diagnostics"] = result.diagnostics or ["no results"]
    if files or pages:
        out["note"] = ("registry entries are labelled source registry: they are official addresses matched on a word in "
                       "the query, so check that each one is about the question")
    return out


DATA_FILE_SUFFIXES = (".csv", ".txt", ".json", ".xlsx", ".xls", ".zip", ".tsv")


def _is_data_file_url(url: str) -> bool:
    path = urlsplit(url).path.lower()
    return path.endswith(DATA_FILE_SUFFIXES)


def _registry_hits(query: str) -> list[dict]:
    """The official pages for the query's family. Search did not return the NOAA daily file, so the planner invented a 404."""
    pages = registry_pages(detect_family(query), query)
    hits = []
    for page in pages:
        tier, _score = credibility(page["url"])
        hits.append({"rank": len(hits) + 1, "title": page["name"], "url": page["url"], "snippet": page["what"],
                     "date": None, "source": "registry", "tier": tier, "backend": "registry"})
    return hits


def _is_data_page(page: Page) -> bool:
    """A numeric table, or a JSON API answer holding records. A cached page has no media type. An HTML page stays an
    article. VN Unemployment (2026-11-27): the World Bank API's JSON was shown as passages, the analyst copied five of its
    66 values by hand, and the copy was forecast; as a data file it lands whole in in/."""
    if (page.media or "") in HTML_MEDIA:
        return False
    return looks_like_data_table(page.text) or _json_records(page.text)


def _json_records(text: str) -> bool:
    """True when the text is JSON holding a list of at least three objects, at the top or one level down."""
    head = (text or "").lstrip()[:1]
    if head not in ("[", "{"):
        return False
    try:
        data = json.loads(text)
    except ValueError:
        return False
    candidates = [data] + (list(data.values()) if isinstance(data, dict) else list(data) if isinstance(data, list) else [])
    for item in candidates:
        if isinstance(item, list) and len(item) >= 3 and all(isinstance(x, dict) for x in item[:3]):
            return True
        if isinstance(item, dict):
            for inner in item.values():
                if isinstance(inner, list) and len(inner) >= 3 and all(isinstance(x, dict) for x in inner[:3]):
                    return True
    return False


def _data_preview(page: Page) -> str:
    lines = [line for line in page.text.splitlines() if line.strip() and not line.strip().startswith("#")]
    return "\n".join(lines[:8])


_DATA_FILE_NOTE = ("this is a data table, not an article. preview is the first rows only. "
                   "download_web_data with this url is the usual way to get the full file if it is not already mounted. "
                   "Do not paste rows into sandbox code and do not build a stand-in series.")


_TABLE_NOTE = ("tables are the data tables on this page, by index, with header, row_count and locator. "
               "download_web_data with this url and table set to an index is the usual way to land one as a file.")


def _table_view(tables: list, sha256: str = "") -> list[dict]:
    """The page's table candidates as a bounded list: index, header names and row count, with the locator download_web_data
    takes. The full grid stays in the cache and is landed by download_web_data, not returned here. With the page's sha256, each
    table carries a span (roadmap item 8): the page hash prefix, its locator and the row range 0 to row_count, so a figure taken
    from it can be named exactly. Without a page hash the span is None."""
    listed = []
    for table in tables[:TABLES_LISTED]:
        columns = [str(name)[:TABLE_NAME_CHARS] for name in (table.get("columns") or [])]
        header = columns[:TABLE_HEADER_COLUMNS] + (["..."] if len(columns) > TABLE_HEADER_COLUMNS else [])
        locator = table.get("locator")
        rows = table.get("row_count")
        span = f"{sha256[:12]}:{locator}:0-{rows}" if sha256 and locator and isinstance(rows, int) else None
        listed.append({"index": table.get("index"), "header": header, "row_count": rows,
                       "locator": locator, "span": span})
    return listed


def _with_links(out: dict, page: Page, queries: list[str] | None) -> dict:
    """The links in the page's own text, nearest to what was asked first, so "see the full table here" can be followed."""
    files = {link["url"] for link in page.file_links}
    links = [link for link in page.links if link["url"] not in files]
    if queries and links:
        scores = score_passages([Passage(f"{link['text']} {link['around']}", 0) for link in links], queries)
        links = [link for _, link in sorted(zip(scores, links), key=lambda pair: -pair[0])]
    if links:
        out["links"] = [{k: v for k, v in link.items() if v} for link in links[:LINKS_LISTED]]
    return out


def _running_text(out: dict, page: Page, start: int, max_chars: int) -> dict:
    """``max_chars`` of the page's text from ``start``, and where to read on."""
    text = page.text[start:start + max_chars]
    out.update(text=text, start=start, text_truncated=start + len(text) < len(page.text))
    if out["text_truncated"]:
        out["next_start"] = start + len(text)
    return out


def web_fetch_tool(args: Any, _key: str) -> dict:
    if isinstance(args, dict):
        args = dict(args)
        # Live SPX 57eb17a1 (2026-12-28): the planner sent urls, a list, instead of url. The first address is the page.
        if "url" not in args and isinstance(args.get("urls"), list) and args["urls"]:
            first = args["urls"][0]
            if isinstance(first, str):
                args["url"] = first
        args.pop("urls", None)
        if args.get("queries") == []:
            args.pop("queries")
        # Live SPX baee24a6 (2026-12-25): passages_per_page belongs to web_research and does not change this page read.
        args.pop("passages_per_page", None)
    args = _allow(args, FETCH_ARGS)
    url = args.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url must be a non-empty http or https string" + ("" if not args.get("queries") else
                         ": web_fetch reads one page. To search with queries, use web_research; to pick passages from a page, "
                         "send its url with the queries"))
    queries = args.get("queries")
    if queries is not None:
        queries = _queries(queries, low=1, high=MAX_QUERIES)
    requested = args.get("max_chars", 6000)
    clamp = None
    if isinstance(requested, int) and not isinstance(requested, bool) and requested > MAX_CHARS_LIMIT:
        clamp = f"max_chars {requested} clamped to {MAX_CHARS_LIMIT} (the schema limit)"   # A3-07 (e)
        requested = MAX_CHARS_LIMIT
    max_chars = _int({"max_chars": requested}, "max_chars", 6000, 500, MAX_CHARS_LIMIT)
    start = None if args.get("start") is None else _int(args, "start", 0, 0, 10 ** 9)
    page = fetch_page(url.strip(), render=args.get("render") is True)
    out = _page_view(page, url.strip())
    if clamp:
        out["note"] = "; ".join(n for n in [out.get("note"), clamp] if n)
    if not page.ok:
        return out
    out = _with_file_links(out, page)
    if page.tables:
        out["tables"] = _table_view(page.tables, page.sha256)
        out["table_count"] = len(page.tables)
        out["note"] = "; ".join(part for part in (out.get("note"), _TABLE_NOTE) if part)
    if _is_data_page(page):
        # SciRes re-run 2026-11-24 read a cached page with no media type and pasted 13 rows from 1974.
        out["data_file"] = True
        out["preview"] = _data_preview(page)
        out["text_truncated"] = "clipped" in (page.note or "")
        out["note"] = "; ".join(part for part in (out.get("note"), _DATA_FILE_NOTE) if part)
        return out
    out = _with_links(out, page, queries)
    if queries and start is None:
        # Mission ELECTION (2026-12-22): 20,000 characters were asked of a 12,962-character page and four passages came back, three times.
        k = FETCH_PASSAGES if args.get("max_chars") is None else max(FETCH_PASSAGES, max_chars // PASSAGE_SEEN_CHARS)
        out["passages"] = with_spans(select_passages(page, queries, k=k), page.sha256)
        if sum(len(p["text"]) for p in out["passages"]) < 0.9 * len(page.text):
            out["read_on"] = ("these are the passages nearest the queries; the running text is available from web_fetch "
                              "with start 0 and each next_start")
        return out
    return _running_text(out, page, start or 0, max_chars)


def _regex(value: Any) -> re.Pattern:
    if not isinstance(value, str) or not value:
        raise ValueError("regex must be a non-empty pattern string")
    if len(value) > MAX_REGEX_CHARS:
        raise ValueError(f"regex is longer than {MAX_REGEX_CHARS} characters")
    try:
        return re.compile(value, re.IGNORECASE)
    except re.error as exc:
        raise ValueError(f"regex does not compile: {exc}") from None


def _regex_passages(text: str, pattern: re.Pattern) -> list[dict]:
    """Each regex match with REGEX_CONTEXT characters either side, as exact slices of the page text. A window that overlaps
    the one before it is skipped, since its match is already in that passage."""
    passages: list[dict] = []
    covered = -1
    for scanned, match in enumerate(pattern.finditer(text)):
        if scanned >= MAX_REGEX_SCAN or len(passages) >= MAX_FIND_PASSAGES:
            break
        if match.end() == match.start():
            continue
        start = max(0, match.start() - REGEX_CONTEXT)
        end = min(len(text), match.end() + REGEX_CONTEXT)
        if start < covered:
            continue
        covered = end
        passages.append({"text": text[start:end], "start": start, "end": end, "match": match.group(0)[:200]})
    return passages


def find_in_page_tool(args: Any, _key: str) -> dict:
    """Searches a page this mission already read, from the research cache. No network: a page not in the cache is
    refused with the advice to call web_fetch, so the planner does not fetch the same page again to look for a table."""
    args = _allow(args, FIND_ARGS)
    url = args.get("url")
    if not isinstance(url, str) or not url.strip().lower().startswith(("http://", "https://")):
        raise ValueError("url must be the http or https address of a page read with web_fetch")
    url = url.strip()
    queries, pattern = args.get("queries"), args.get("regex")
    if (queries is None) == (pattern is None):
        raise ValueError("give exactly one of queries (1 to 8 strings) or regex (one pattern)")
    if queries is not None:
        queries = _queries(queries, low=1, high=MAX_QUERIES)
    else:
        pattern = _regex(pattern)
    cached = stored_page(url)
    if cached is None:
        return {"ok": False, "url": url, "in_cache": False,
                "note": "this page is not in the research cache, so it was not searched and nothing was fetched. "
                        "web_fetch can read this url, and find_in_page searches a stored page."}
    text = cached.get("text") or ""
    if queries is not None:
        passages = [{"text": p["text"], "start": p["start"], "end": p["start"] + len(p["text"]), "score": p["score"]}
                    for p in select_passages(text, queries, k=MAX_FIND_PASSAGES) if p["reason"] == "query"]
        mode = "queries"
    else:
        passages = _regex_passages(text, pattern)
        mode = "regex"
    passages = with_spans(passages, cached.get("sha256") or "")
    tables = cached.get("tables") or []
    out: dict[str, Any] = {"ok": True, "url": url, "in_cache": True, "mode": mode, "final_url": cached.get("final_url"),
                           "title": cached.get("title") or "", "fetched_at": cached.get("fetched_at") or "",
                           "chars": len(text), "sha256": cached.get("sha256") or "", "passages": passages, "table_count": len(tables),
                           "tables": _table_view(tables, cached.get("sha256") or "")}
    if not passages:
        out["note"] = ("no passage matches in the cached page. Try other words or a regex; "
                       f"the page has {len(text)} characters.")
    if tables:
        out["note"] = "; ".join(part for part in (out.get("note"), _TABLE_NOTE) if part)
    return out


def mark_older_than_data(sources: list[dict], data_end: str | None) -> list[dict]:
    """Sources dated before the data's last point are marked and listed after the newer ones (stable order otherwise).

    Round 20261129-203444 (AURATE): an old page's "the cash rate target is 4.35%" (the November 2023 decision) reached the
    answer as the current rate, when the download said 4.85% in force since 4 November 2026. A page dated before the data's
    last point describes an earlier state: it is kept (a structural finding can still hold), marked, and listed after the
    newer pages, so the observation's size limit leaves it out first. Undated pages are not marked."""
    if not data_end:
        return sources
    for source in sources:
        if source.get("date") and str(source["date"])[:10] < data_end:
            source["older_than_data"] = (f"dated {str(source['date'])[:10]}, before the data's last point {data_end}: its "
                                         "levels and forecasts describe an earlier state; the series is newer")
    return sorted(sources, key=lambda src: bool(src.get("older_than_data")))


def _reranker():
    """FreeRouter's passage reranker for an interactive question, or None. Off unless PROPHET_FR_RERANK=1: measured on
    2026-12-11 against the RBA's November SMP (263,796 characters), word scores and the reranker chose the same passage for
    the trimmed-mean question, the 8b reranker put a page header first for the unemployment question, and each call added 3
    to 17 seconds to a chat answer."""
    import os

    from prophet_agent.research import freerouter
    if os.environ.get("PROPHET_FR_RERANK", "0").strip() != "1" or not freerouter.configured():
        return None
    return lambda query, docs: freerouter.rerank(query, docs, interactive=True)


def _web_research_tool(args: Any, _key: str) -> dict:
    # An interactive question (api/quick_answer.py) asks FreeRouter's search first; a mission keeps it as the last backend, because
    # its daily quota is small and shared. The flag is set by code, never by the model: _allow refuses unknown arguments.
    premium = isinstance(args, dict) and args.get("_premium_search") is True
    if isinstance(args, dict):
        args = {k: v for k, v in args.items() if k != "_premium_search"}
    args = _allow(args, RESEARCH_ARGS)
    queries, repeated = _dedupe_queries(_queries(args.get("queries"), low=1, high=MAX_QUERIES))
    kind = _kind(args)
    timelimit, days = _recency(args, list(queries))
    fetch_top = _int(args, "fetch_top", 4, 1, MAX_FETCH)
    per_page = _int(args, "passages_per_page", 3, 1, MAX_PASSAGES_PER_PAGE)
    exclude = _exclude(args.get("exclude_urls"))
    family = _family(args)
    region = _short_text(args, "region", 80)
    units = _short_text(args, "units", 40)
    data_end = iso_day(args.get("data_end"), "data_end")
    horizon_end = iso_day(args.get("horizon_end"), "horizon_end")
    needs_region = family in REGIONAL_FAMILIES and not region
    scoped, dropped_queries = _scope_queries(queries, region, units)

    # round 0: the official pages the caller asked for, read directly without a search
    registry = [] if needs_region else registry_pages(family, " ".join([*queries, region]))[:MAX_REGISTRY]
    registry_keys = {normalise_url(p["url"]) for p in registry}
    registry_todo = [p for p in registry if normalise_url(p["url"]) not in exclude]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        registry_read = list(pool.map(carry_run(lambda p: fetch_page(p["url"])), registry_todo))

    # round 1: searches for the queries, then the top new pages
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(carry_run(lambda q: web_search(q, kind=kind, max_results=10, timelimit=timelimit,
                                                              prefer_freerouter=premium)), scoped))
    stalled = [i for i, r in enumerate(results) if _transient_only(r)]
    retried = 0
    registry_ok = any(getattr(page, "ok", False) for page in registry_read)
    if stalled and len(stalled) == len(results) and not registry_ok:
        _sleep(RETRY_WAIT_S)
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            again = list(pool.map(carry_run(lambda i: web_search(scoped[i], kind=kind, max_results=10, timelimit=timelimit)),
                                  stalled))
        for i, r in zip(stalled, again):
            retried += 1
            if r or not getattr(r, "diagnostics", None):
                results[i] = r
            else:
                results[i].diagnostics.append(f"asked again after {RETRY_WAIT_S:g} s: " + "; ".join(r.diagnostics[-2:]))
    merged, diagnostics = [], []
    for query, result in zip(scoped, results):
        merged.extend(result)
        if not result:
            diagnostics.append(f"{query!r}: " + ("; ".join(result.diagnostics[-2:]) or "no results"))
    fresh = [h for h in merged if normalise_url(h.url) not in exclude and normalise_url(h.url) not in registry_keys]
    ranked, repeats = rank_report(fresh, recency_days=days, queries=scoped, kind=kind)
    duplicates = (len(merged) - len(fresh)) + repeats + (len(registry) - len(registry_todo))
    chosen, search_failed = _fetch_with_backfill(ranked, fetch_top)

    reads = ([("registry", p["url"], page, None, p["name"]) for p, page in zip(registry_todo, registry_read)]
             + [("search", h.url, page, h, None) for h, page in chosen])
    sources, failed, data_files = [], list(search_failed), []
    for origin, url, page, hit, name in reads:
        if not page.ok:
            failed.append({"url": url, "why": page.note or "fetch failed", "origin": origin})
            continue
        if _is_data_page(page):
            # A research round must not return the rows of a data file as passages. The lander stores the full file.
            date, date_source = _date_of(page, hit)
            source = {"origin": origin, "url": url, "final_url": page.final_url,
                      "title": page.title or (hit.title if hit else name), "date": date, "date_source": date_source,
                      "tier": credibility(page.final_url or url)[0], "sha256": page.sha256, "passages": [],
                      "data_file": True, "preview": _data_preview(page), "note": _DATA_FILE_NOTE}
            if name:
                source["name"] = name
            sources.append(source)
            data_files.append(url)
            continue
        passages = with_spans(select_passages(page, scoped, k=per_page, rerank=_reranker() if premium else None), page.sha256)
        date, date_source = _date_of(page, hit)
        source = {"origin": origin, "url": url, "final_url": page.final_url,
                  "title": page.title or (hit.title if hit else name), "date": date, "date_source": date_source,
                  "tier": credibility(page.final_url or url)[0], "sha256": page.sha256, "passages": passages}
        if name:
            source["name"] = name
        if page.note.startswith("only the abstract"):
            source["note"] = page.note
        elif all(p["reason"] == "head" for p in passages):
            source["note"] = "no passage matched the queries; the opening of the page is shown"
        if page.file_links:
            source["file_links"] = page.file_links
        sources.append(source)
    sources = mark_older_than_data(sources, data_end)
    for number, source in enumerate(sources, 1):
        source["id"] = f"S{number}"
    out: dict[str, Any] = {"queries": queries, "repeated_queries": repeated, "searched_queries": scoped,
                           "dropped_queries": dropped_queries,
                           "family": family, "region": region or None, "units": units or None,
                           "sources": sources, "failed": failed, "searched": len(ranked),
                           "new_sources": len(sources), "duplicate_sources": duplicates,
                           "metrics": _metrics(sources)}
    if retried:
        out["retried_queries"] = retried
    if needs_region:
        out["family_note"] = (f"the official pages for {family} differ by place, so none were read; give region to add them. "
                              "The searches ran as written")
    elif args.get("family") and family is None:
        out["family_note"] = f"no official pages are listed for {args['family']!r}; the searches ran as written"
    if data_files:
        out["data_files"] = data_files
    out["events"] = dated_events(sources, data_end, horizon_end)
    if diagnostics:
        out["search_diagnostics"] = diagnostics
    return out


def _clip_passages(data: dict) -> int:
    """Clip web_research passages to PASSAGE_SEEN_CHARS.

    Motivation: web_research returns passages from many sources, so each is clipped to keep the round readable. A
    page-level read (web_fetch with queries, find_in_page) returns passages at the top level: those are the text the
    planner asked for, often a table, and clipping them at 500 characters cut the EPL standings again.
    Logic: only passages under `sources` are clipped; top-level passages are bounded by the observation size alone.
    """
    clipped = 0
    for source in data.get("sources", []):
        for passage in source.get("passages", []):
            if len(passage["text"]) > PASSAGE_SEEN_CHARS:
                passage["text"] = passage["text"][:PASSAGE_SEEN_CHARS] + "..."
                clipped += 1
    return clipped


def _drop_last_passage(data: dict) -> bool:
    for source in reversed(data.get("sources", [])):
        if source.get("passages"):
            source["passages"].pop()
            return True
    if data.get("passages"):
        data["passages"].pop()      # find_in_page returns its passages at the top level
        return True
    return False


def observe(result: dict) -> dict:
    """The planner's view: each passage at most 500 characters, the whole observation about 9,000 characters."""
    data = json.loads(json.dumps(result, default=str, ensure_ascii=False))
    size = lambda: len(json.dumps(data, ensure_ascii=False))  # noqa: E731
    original = size()
    clipped = _clip_passages(data)
    dropped: dict[str, int] = {}
    if size() > OBSERVE_CHARS and isinstance(data.get("links"), list):
        del data["links"][LINKS_LISTED // 2:]
    while size() > OBSERVE_CHARS:
        if _drop_last_passage(data):
            dropped["passages"] = dropped.get("passages", 0) + 1
        elif data.get("hits"):
            data["hits"].pop()
            dropped["hits"] = dropped.get("hits", 0) + 1
        elif data.get("sources"):
            data["sources"].pop()
            dropped["sources"] = dropped.get("sources", 0) + 1
        elif data.get("events"):
            data["events"].pop()
            dropped["events"] = dropped.get("events", 0) + 1
        elif data.get("tables"):
            data["tables"].pop()
            dropped["tables"] = dropped.get("tables", 0) + 1
        elif isinstance(data.get("text"), str):
            excess = size() - OBSERVE_CHARS
            data["text"] = data["text"][:max(len(data["text"]) - excess - 200, 500)]
            dropped["text_chars"] = dropped.get("text_chars", 0) + excess
            if isinstance(data.get("start"), int):         # reading on starts where the shown text ends, so nothing is skipped
                data.update(next_start=data["start"] + len(data["text"]), text_truncated=True)
            break
        else:
            break
    if clipped or dropped:
        bits = []
        if clipped:
            bits.append(f"{clipped} passages clipped to {PASSAGE_SEEN_CHARS} characters")
        for name, count in dropped.items():
            bits.append(f"{count} {name} left out")
        data["observation_note"] = f"observation cut from {original} to about {min(size(), OBSERVE_CHARS)} characters: " \
                                   + "; ".join(bits) + " (the ledger keeps the full result)"
    return data


def _spec_doc(spec: dict) -> str:
    args = "; ".join(f"{name}: {desc}" for name, desc in spec["args"].items())
    return f"{spec['description']} Arguments (use these names only): {args}."


WEB_SEARCH_SPEC = {
    "name": "web_search",
    "title": "Web search",
    "activity": "Searching the web",
    "description": "Search the public web for candidate sources. Returns ranked hits with a source tier (1 official or "
                   "primary, 2 established outlet, 3 other, 4 low quality), url, snippet and date. Search is one query per "
                   "call; use web_research to try several angles and read the pages.",
    "args": {"query": "the search, at most 300 characters",
             "kind": "'text' (default) for web pages, 'news' for recent news or 'studies' for published research",
             "max_results": "whole number 1 to 10 (default 8)",
             "recency": "optional 'day', 'week', 'month' or 'year'; older dated hits are dropped. Leave it out when looking for a "
                        "dataset or a history: it is ignored for queries that ask for data, statistics or a series"},
}

WEB_FETCH_SPEC = {
    "name": "web_fetch",
    "title": "Read a page",
    "activity": "Reading a web page",
    "description": "Read one web page (http or https only; no forms). Returns title, date, final_url, tier and "
                   "sha256 of the text. With queries, returns the best-matching quotable passages (each with start offset "
                   "and score); without them, max_chars of the running text, with next_start to read on. links are the links in the "
                   "page's own text, so a table or report it points to can be opened. When the page is a data table, data_file is "
                   "set and only a short preview is returned: download_web_data with the same url gets the full file; the preview is not the whole file, "
                   "and do not paste the preview into sandbox code. A page that is an adblock notice, consent screen, bot "
                   "check, CAPTCHA, login wall or paywall returns ok false with the kind in note; it is not read, and it "
                   "is not a source. When the Internet Archive holds a copy of such a page, that copy is returned instead, "
                   "marked archived with its snapshot date: its figures are as of that date, so cite the original address "
                   "and the date. Each passage and table carries a span; when a scenario rests on one, put that span in its "
                   "evidence (for example 'a1b2c3d4e5f6:120-480') so the figure can be checked against this page.",
    "args": {"url": "the page address from a search hit",
             "queries": "optional list of 1 to 8 strings: what you want from the page",
             "max_chars": "whole number 500 to 20000 (default 6000; a larger value is clamped and reported): how much of "
                          "the page to return. With queries, more passages",
             "start": "optional whole number: read the running text from this character on (0, then each next_start)",
             "render": "optional true to draw the page in a headless browser first, for a page whose table or text is "
                       "built by JavaScript (slower; default false). A JavaScript-looking page is drawn without it"},
}

FIND_IN_PAGE_SPEC = {
    "name": "find_in_page",
    "title": "Find in a page",
    "activity": "Searching a page already read",
    "description": "Search a page that web_fetch already read, from the research cache, with no network. Returns the best "
                   "matching passages with start and end character offsets in the page text, and the page's data tables "
                   "(index, header, row_count, locator), so a table is found without fetching the page again. Each passage and table "
                   "carries a span to cite as web_fetch does. Give queries "
                   "or one regex. A page that is not in the cache is not searched: the result says so and asks for web_fetch "
                   "first.",
    "args": {"url": "the address of a page already read with web_fetch",
             "queries": "list of 1 to 8 strings to find in the page, best passages first",
             "regex": f"one regular expression, case-insensitive, up to {MAX_REGEX_CHARS} characters; each match comes back "
                      f"with {REGEX_CONTEXT} characters of context on each side"},
}

WEB_RESEARCH_SPEC = {
    "name": "web_research",
    "title": "Research",
    "activity": "Researching the question from several angles",
    "description": "Research a question from 1 to 8 angles in one call. It runs the searches in parallel and reads the top new "
                   "pages, reports in PDF included (origin 'search'); with family it first reads that series' official data "
                   "pages (origin 'registry'). Each source gives its best passages for all "
                   "the queries, its date and date_source ('meta' from the page, 'url' from the address, 'search' from the "
                   "news index, 'none'), and a sha256 of the page text. Each passage carries a span: a scenario's evidence can cite it. "
                   "Quote only from these passages and cite the source "
                   "id (S1, S2 ...). Pass in exclude_urls the URLs you already read, so they are not fetched again; the "
                   "result counts them in duplicate_sources. metrics shows unique_domains, tier1_sources, dated_sources, "
                   "the date range and new_sources: stop when a round adds no new primary domain and no dated claim. "
                   "Pages that could not be read or are thin are replaced by the next ranked results and listed in "
                   "failed. Repeated queries are searched once (repeated_queries counts them). Dated passages are kept "
                   "even without query words. events lists each dated sentence (date, event, source_url, how_sure: high, medium or "
                   "low, a rule not a judgement) and its position against data_end and horizon_end.",
    "args": {"queries": "list of 1 to 8 search strings, each a different angle. Plain words a person would search for work best; "
                        "a long list of terms finds little",
             "kind": "'text' (default) for web pages, 'news' for recent reporting, or 'studies' for published research with abstracts",
             "recency": "optional 'day', 'week', 'month' or 'year'",
             "fetch_top": "how many top-ranked new pages to read, whole number 1 to 8 (default 4)",
             "passages_per_page": "passages per source, whole number 1 to 6 (default 3)",
             "exclude_urls": "optional list of up to 200 URLs already read in this mission",
             "family": "optional, only when the official data pages of one of these series are wanted as well: "
                       f"{', '.join(family_names())}. Leave it out for any other question",
             "region": "the place the question is about, e.g. 'Portugal' or 'Beijing'; queries are scoped to it",
             "units": "optional units of the data, e.g. 'kWh per day'; added to the queries",
             "data_end": "optional ISO date (YYYY-MM-DD) of the last observed point; each event is placed against it",
             "horizon_end": "optional ISO date (YYYY-MM-DD) of the forecast horizon end; events between the two are in the window"},
}


def tools() -> list[tuple[Tool, dict]]:
    """The three research tools with their specs, in the same shape as the other tool modules."""
    specs = [(WEB_SEARCH_SPEC, web_search_tool), (WEB_FETCH_SPEC, web_fetch_tool),
             (FIND_IN_PAGE_SPEC, find_in_page_tool), (WEB_RESEARCH_SPEC, web_research_tool)]
    return [(Tool(spec["name"], fn, idempotent=True, doc=_spec_doc(spec), title=spec["title"],
                  activity=spec["activity"], observe=observe), spec) for spec, fn in specs]
