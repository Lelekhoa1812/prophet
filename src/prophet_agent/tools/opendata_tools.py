"""Planner tools for open data: list the no-key sources, download one into the mission's files, or download one CSV or JSON
file from an https address. Every stored download keeps its provenance and joins the mission's files, so sandbox_python
reads it at in/<name> in the same run.

Motivation vs Logic
Motivation: a forecast often needs a public series the person did not upload. The planner should fetch it itself, but only
through the checked sources and the guarded download, and the file must be usable by the analysis code straight away.
Logic: list and source downloads go through sources.py and opendata.store, which store the bytes with their provenance and
return the same dataset for the same source and parameters. A web download goes through fetch.download (netguard, size,
type and redirect rules) and is refused unless the body parses as a CSV, JSON or plain-text numeric table. A plain-text
table (space-separated columns, '#' comment lines) is stored whole, so a file larger than the research text cap still
reaches the sandbox. Both paths record the new dataset
on the mission (OpenDataContext.attach) so a later build of the mission's tools mounts it, and LiveMounts lets the sandbox
read it in the current run, since the sandbox's inputs are otherwise fixed when the tools are built.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from prophet_agent.datasets import DatasetStore, clean_name
from prophet_agent.opendata import catalogue, containers, fetch, html_landing, market, pdf_landing, sources
from prophet_agent.opendata.csvlines import table_lines
from prophet_agent.opendata.store import REUSE_S, download_to_dataset, nested_json, preview
from prophet_agent.runtime.runner import ArgumentRejected, Tool
from prophet_agent.source_table.validate import GENERIC, validate_table
from prophet_agent.tools.arguments import settle
from prophet_agent.tools.sandbox_tool import SANDBOX_PYTHON_SPEC, make_run, sandbox_python_tool

# The most files one mission may hold, uploaded or downloaded. It was ten: 22 of 85 stored missions reached it (128 refused
# downloads) and researchers dropped evidence they had found (gold, 2026-12-22). It only bounds what each cell mounts.
MAX_MISSION_FILES = 100
UNVERIFIED = "unverified"       # licence_key for a web download whose source has no recorded key
KNOWN_LICENCE_KEYS = frozenset(source.licence_key for source in sources.SOURCES.values())
WEB_NAME_FALLBACK = "web-data"


@dataclass(frozen=True)
class OpenDataContext:
    """What the download tools need from one mission: its dataset store (the root the sandbox mounts from) and a way to
    record a new dataset on the mission. A listing built without a mission has store None and the downloads refuse."""
    store: DatasetStore | None
    attach: Callable[[str], None] | None


class LiveMounts:
    """The files the sandbox mounts for a mission: the ones it started with, then each download as it lands. The sandbox
    reads this at every call, so a file downloaded earlier in the run is an input of the next sandbox_python call."""

    def __init__(self, start: dict[str, Path] | None):
        self._mounts: dict[str, Path] = dict(start or {})
        # Addresses that failed for good in this mission (HTTP 401, 403, 404 or 410, or a refused type), with the reason.
        # Panel NGSTORAGE (2026-11-26): the lead and an analyst fetched the same five refused EIA addresses twelve times.
        self.failed: dict[str, str] = {}
        # Addresses whose mirror copy came back stale (its last period is long past). Audit 2026-12-20 (INFL_UK run 3): the
        # planner read the warning, then sent the same stale request twice more and never tried another source.
        self.stale: dict[str, str] = {}

    def mounts(self) -> dict[str, Path]:
        return dict(self._mounts)

    def __len__(self) -> int:
        return len(self._mounts)

    def name_of(self, path: Path) -> str | None:
        return next((name for name, mounted in self._mounts.items() if mounted == path), None)

    def add(self, name: str, path: Path) -> str:
        """Mount path under name, with a numeric suffix when the name is taken (as DatasetStore.mount does)."""
        stem, suffix, mount, n = Path(name).stem, Path(name).suffix, name, 1
        while mount in self._mounts:
            n += 1
            mount = f"{stem}_{n}{suffix}"
        self._mounts[mount] = path
        return mount


PERMANENT_FAILURE = re.compile(r"^HTTP (?:401|403|404|410)\b|content type .* is not allowed")


def live_sandbox_tool(live: LiveMounts) -> Tool:
    """sandbox_python, reading the mission's live files at each call instead of the set fixed when the tools were built."""
    return replace(sandbox_python_tool(), fn=lambda args, key: make_run(live.mounts())(args, key))


def _arguments(args: Any, allowed: set[str], required: set[str]) -> dict:
    if not isinstance(args, dict):
        raise ArgumentRejected("the arguments must be an object")
    args = settle(args, allowed)
    extra = sorted(set(args) - allowed)
    if extra:
        raise ArgumentRejected(f"unknown arguments {extra}; allowed: {', '.join(sorted(allowed)) or 'none'}")
    missing = sorted(required - set(args))
    if missing:
        raise ArgumentRejected(f"missing arguments {missing}")
    return args


def _store(ctx: OpenDataContext) -> DatasetStore:
    if ctx.store is None:
        raise ValueError("open-data downloads are not available outside a mission")
    return ctx.store


def _room(live: LiveMounts) -> None:
    """Refuse a new file when the mission holds MAX_MISSION_FILES, naming the files held and what to do for one that is not.

    Round 20261212-062633 (EPL 3e4ba108): the lead asked four times for a results file the mission did not hold; the refusal
    named no file and no other route, and the run ended stalled."""
    if len(live) >= MAX_MISSION_FILES:
        held = ", ".join(f"in/{name}" for name in sorted(live.mounts()))
        raise ValueError(f"this mission already holds {MAX_MISSION_FILES} files ({held}); sandbox_python can read them, "
                         "but no more can be added. Asking for another download will not add a file: work with the files held, or read "
                         "the table you need with web_fetch (it returns the text) and use the figures it prints")


def _mount(ctx: OpenDataContext, live: LiveMounts, meta: dict) -> str:
    """Record a stored dataset on the mission and mount it; returns the name it is mounted under."""
    path = _store(ctx).path(meta["id"])
    mounted = live.name_of(path)
    if mounted is not None:
        return mounted
    if ctx.attach is not None:
        ctx.attach(meta["id"])      # first, so a dataset that cannot be recorded is not mounted for this run only
    return live.add(meta["name"], path)


def _result(meta: dict, mount: str, extra: dict) -> dict:
    table = meta["preview"]
    result = {**extra, "dataset_id": meta["id"], "name": meta["name"], "sandbox_file": f"in/{mount}",
              "row_count": table["row_count"], "columns": table["columns"], "first_rows": table["rows"]}
    if names := (meta.get("provenance") or {}).get("names"):
        result["codes_mean"] = names        # what the codes that hold for every row stand for, in the publisher's words
    if table.get("last_row"):
        result["last_row"] = table["last_row"]
    if table.get("outline"):
        result["outline"] = table["outline"]
        if table.get("records_at"):
            result["records_at"] = table["records_at"]
        result["note"] = ("nested JSON, stored as it came: read it in sandbox_python with json.load"
                          + (", and take the rows shown here from records_at" if table.get("records_at") else ""))
    # Roadmap item 8, rows: a landed CSV names its data rows by the hash of the bytes and their range, "<sha12>:data:0-<rows>",
    # so a value taken from it can be checked against the file the call landed.
    provenance = meta.get("provenance") or {}
    sha, rows = provenance.get("sha256"), table.get("row_count")
    if provenance.get("format") == "csv" and isinstance(sha, str) and sha and isinstance(rows, int):
        result["span"] = f"{sha[:12]}:data:0-{rows}"
        # Each row the result prints names its own row: "<sha12>:row[i]" is data row i, counted from 0 under the header.
        # Rows are printed in file order, so row i of first_rows is data row i.
        result["row_spans"] = [f"{sha[:12]}:row[{i}]" for i in range(len(result.get("first_rows") or []))]
        if result.get("last_row") is not None and rows >= 1:
            result["last_row_span"] = f"{sha[:12]}:row[{rows - 1}]"
    return result


def list_sources_tool() -> Tool:
    def run(args: dict, _key: str) -> dict:
        _arguments(args, set(), set())
        return {"sources": sources.describe()}
    return Tool("open_data_sources", run, idempotent=True)


def search_open_data_tool() -> Tool:
    def run(args: dict, _key: str) -> dict:
        args = _arguments(args, {"query", "dataset", "limit", "provider"}, {"query"})
        try:
            return catalogue.search(args["query"], args.get("dataset"), args.get("limit", 10), args.get("provider"))
        except fetch.DownloadError as exc:
            raise ValueError(f"the catalogue search failed ({exc}); use open_data_sources or web_search") from None
    return Tool("search_open_data", run, idempotent=True)


def download_open_data_tool(ctx: OpenDataContext, live: LiveMounts) -> Tool:
    def run(args: dict, _key: str) -> dict:
        if isinstance(args, dict) and "source" not in args and "url" in args:
            raise ArgumentRejected("this tool takes a source key from open_data_sources and that source's params; to "
                                   "download a web address call download_web_data with url")
        if isinstance(args, dict) and isinstance(args.get("params", {}), dict):
            # A source's own parameter written beside ``source`` belongs in params, where it is checked. A file name is not a
            # parameter: the file is named for its series.
            beside = {k: v for k, v in args.items() if k not in ("source", "params", "name")}
            args = {**{k: args[k] for k in ("source",) if k in args}, "params": {**beside, **args.get("params", {})}}
        args = _arguments(args, {"source", "params"}, {"source"})
        params = args.get("params", {})
        if not isinstance(params, dict):
            raise ArgumentRejected("params must be an object of parameter names to values")
        source, params, resolved = sources.resolve(args["source"], params)
        store = _store(ctx)
        sources.get(source)         # an unknown key is refused before anything else is checked
        url = sources.build_url(source, params)       # validates every parameter
        if url in live.stale:
            raise ValueError(f"this request already came back stale in this mission ({live.stale[url]}), so it is not sent "
                             "again. The provider's own service remains a route, and ons_timeseries remains a route for UK "
                             "official statistics (download_open_data with source ons_timeseries and the ONS path as uri)")
        if url in live.failed:
            stored = live.failed[url]
            extra = (" " + _next_after_failure(source, params)
                     if stored.startswith("HTTP 404") or stored.startswith("HTTP 410") else "")
            raise ValueError(f"this request already failed in this mission ({stored}), so it is not sent again.{extra}")
        _room(live)
        try:
            meta = download_to_dataset(source, params, store)
        except fetch.DownloadError as exc:
            if PERMANENT_FAILURE.search(str(exc)) or str(exc).startswith("HTTP 5"):
                live.failed[url] = str(exc)[:160]
                extra = (" " + _next_after_failure(source, params)
                         if str(exc).startswith("HTTP 404") or str(exc).startswith("HTTP 410") else "")
                raise ValueError(f"{exc}.{extra}") from None
            raise
        dbn = meta.get("provenance", {}).get("dbnomics")
        stale = _stale_mirror(dbn) if source == "dbnomics" and dbn else None
        rerouted = None
        provider = str(params.get("provider", "")).upper()
        if stale and provider == "ILO":
            rerouted = _from_ilostat(store, live, params)
            if rerouted:
                stale_meta, meta, source = meta, rerouted, "ilostat_sdmx"
        elif stale and provider == "RBA":
            rerouted = _from_rba(store, live, params, stale)
            if rerouted:
                stale_meta, meta, source = meta, rerouted, "rba_cash_rate"
        if stale and not rerouted:
            live.stale[url] = f"the mirror's copy ends {stale['last_period']}"
        mount = _mount(ctx, live, meta)
        extra = {"source": source}
        if resolved:
            extra["resolved"] = resolved
        if dbn:
            extra["mirror"] = dbn
        if stale and rerouted:
            origin = "ILOSTAT itself" if source == "ilostat_sdmx" else "the RBA's own statistics table"
            extra["rerouted"] = (f"the mirror's copy ends {stale['last_period']} ({stale['age_days']} days ago), so the series "
                                 f"was fetched from {origin}; the mirror's copy is dataset {stale_meta['id']}")
            if source == "rba_cash_rate":
                extra["rerouted"] += (f" (table {meta['provenance']['params'].get('table')}, series "
                                      f"{meta['provenance']['params'].get('series')})")
        elif stale:
            extra["stale"] = (f"the mirror's copy ends {stale['last_period']}, {stale['age_days']} days ago. Do not call it "
                              "the latest figure. Fetch the series from the provider's own service (search_open_data names "
                              "a direct_download for ILO series; oecd_sdmx, imf, eurostat_sdmx or a national statistics "
                              "office for others; ons_timeseries for UK official statistics), or say in the answer how old "
                              "the data is")
        note = _month_file_note(source, params)
        if note:
            extra["note"] = note
        daily = (meta.get("provenance") or {}).get("daily_months")
        if isinstance(daily, dict) and daily.get("added"):
            extra["months_from_daily"] = [
                {"date": a["date"], "value": a["value"], "how": a["how"]} for a in daily["added"]] + [
                {"note": "these months are in the file; the RBA publishes F1.1 after each month ends, and its figure is "
                         "this business-day mean rounded to two decimals. Keep them in the series: they are rates "
                         "already in force, not forecasts."}]
            force = daily["added"][-1].get("target_in_force")
            if isinstance(force, dict):
                extra["target_in_force"] = (
                    f"{force['value']} per cent, in force since {force['since']} (F1 daily, to {force['as_of']}). A month's "
                    "value is the mean of the daily target over its business days, so a month with a change sits between "
                    "the old and new targets: call it the month's average, and give the target in force as the current "
                    "target")
        return _result(meta, mount, extra)
    return Tool("download_open_data", run, idempotent=True)


STALE_AFTER_DAYS = {"M": 150, "Q": 270, "A": 640}
MIRROR_FREQ = {"monthly": "M", "quarterly": "Q", "annual": "A"}
# RBA series a mirror still carries after the RBA stopped them, with the live series that replaced them (table, series).
# F13's Australian target cash rate ends in 2024; F1.1's FIRMMCRT is the same rate, published monthly.
RBA_SUCCESSORS = {"FOOIRATCR": ("f1.1", "FIRMMCRT")}


def _today():
    from datetime import date
    return date.today()


def _stale_mirror(dbn: dict) -> dict | None:
    """The mirror's last period and its age when it is older than a fresh release would be, else None.

    Motivation: round 20 (AUUNEMP, 2026-11-27) downloaded the DBnomics copy of an ILO monthly series that ended in December
    2023 and called it "the latest official figure"; ILOSTAT itself had October 2026. A monthly figure is normally out
    within a quarter, a quarterly one within two quarters and an annual one within about a year and a half."""
    from datetime import date
    from prophet_agent.research.text_figures import parse_period
    last = str((dbn or {}).get("last_period") or "")
    parsed = parse_period(last)
    if not parsed:
        return None
    label, start = parsed
    # The mirror names its frequency; the label is the fallback. Round 21 (AURATE): the RBA copy's last period was a day,
    # 2024-01-31, which no label rule matched, so a copy 22 months old was never flagged.
    freq = MIRROR_FREQ.get(str((dbn or {}).get("frequency") or "").lower(), "")
    if not freq:
        freq = "Q" if "-Q" in label else "M" if re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", label) else "A" if re.fullmatch(r"\d{4}", label) else ""
    if not freq:
        return None
    age = (_today() - date.fromisoformat(start)).days
    return {"last_period": last, "age_days": age, "frequency": freq} if age > STALE_AFTER_DAYS[freq] else None


def _from_ilostat(store, live: LiveMounts, params: dict) -> dict | None:
    """The same ILO series from ILOSTAT's own SDMX service, or None when it cannot be fetched."""
    call = catalogue.ilostat_call(str(params.get("dataset", "")), str(params.get("series", "")))
    if not call:
        return None
    direct = call["args"]["params"]
    try:
        url = sources.build_url("ilostat_sdmx", direct)
        if url in live.failed:
            return None
        return download_to_dataset("ilostat_sdmx", direct, store)
    except (fetch.DownloadError, ValueError) as exc:
        live.failed[sources.build_url("ilostat_sdmx", direct)] = str(exc)[:160]
        return None


def _from_rba(store, live: LiveMounts, params: dict, stale: dict) -> dict | None:
    """The same RBA series from the RBA's own statistics table (or its live successor), or None when it cannot be fetched
    or is no newer than the mirror's copy."""
    series = str(params.get("series", "")).strip()
    table, series = RBA_SUCCESSORS.get(series, (str(params.get("dataset", "")).strip().lower(), series))
    direct = {"table": table, "series": series}
    try:
        url = sources.build_url("rba_cash_rate", direct)
    except ValueError:
        return None
    if url in live.failed:
        return None
    try:
        meta = download_to_dataset("rba_cash_rate", direct, store)
    except (fetch.DownloadError, ValueError) as exc:
        live.failed[url] = str(exc)[:160]
        return None
    last = (((meta.get("provenance") or {}).get("rba") or {}).get("series") or {}).get(series, {}).get("last_date", "")
    mirror_last = str(stale.get("last_period") or "")[:10]
    return meta if last and last[:7] > mirror_last[:7] else None


def _next_after_failure(source: str, params: dict) -> str:
    """What to call after a source answered that the requested series does not exist. Codes are looked up, not guessed."""
    if source == "fred":
        return (f"FRED has no series {params.get('id')!r}. FRED codes cannot be guessed. search_open_data and web_search "
                "(site:fred.stlouisfed.org and the topic) remain catalogue routes. FRED holds few series for countries "
                "outside the US; ilostat_sdmx (labour), world_bank (annual indicators) and dbnomics remain routes for "
                "national statistics.")
    if source == "abs_sdmx":
        flow = next((p for p in str(params.get("flow") or "").split(",") if p and p.upper() != "ABS" and not p[0].isdigit()), "<id>")
        return (f"The ABS has no data for that dataflow and key. search_open_data with dataset "
                f"'ABS/{flow}' and the words of the series lists its series, each with the exact download call.")
    if source.endswith("_sdmx"):
        return (f"{source} has no data for that dataflow and key. An SDMX key lists one code per dimension in the "
                "dataflow's order; OECD covers its members and a few partners only. search_open_data remains a catalogue "
                "route; ilostat_sdmx, world_bank and dbnomics remain routes for other countries.")
    if source == "world_bank":
        return ("the World Bank has no such country and indicator pair. search_open_data (provider WB) remains a catalogue "
                "route, for example SL.UEM.TOTL.ZS for the modelled unemployment rate.")
    return "search_open_data and open_data_sources remain available for this series."


MONTH_FILE_SOURCES = ("aemo_price_demand",)
MONTHS_FOR_DAILY = 6


def _month_file_note(source: str, params: dict) -> str:
    """For a source that serves one month per file: the months before this one to fetch for a daily forecast.

    Motivation: panel rounds 11 and 12 (NEM): the planner fetched October and November only (58 days) although the source
    title asks for six months; control_lab needs 174 points and calibration 6 windows, so both refused and the run stalled.
    The note names the months to fetch, so the next calls follow from the result rather than from the title.
    """
    month = str(params.get("month") or "")
    if source not in MONTH_FILE_SOURCES or not re.fullmatch(r"\d{6}", month):
        return ""
    y, m = int(month[:4]), int(month[4:])
    before = []
    for _ in range(MONTHS_FOR_DAILY - 1):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        before.append(f"{y}{m:02d}")
    return (f"this file holds one month (about 30 days). A daily forecast with a range needs about {MONTHS_FOR_DAILY} "
            f"months; the usual way is to fetch the months before {month} that you do not hold yet ({', '.join(reversed(before))}) with the "
            "same region. Those months can be combined in one sandbox_python cell")


def _as_table(fetched: dict) -> tuple[bytes, str]:
    """CSV or JSON bytes. A ZIP or a workbook becomes one CSV. The original content type is kept on the record."""
    media = fetch.media_type(fetched["content_type"])
    body = fetched["bytes"]
    if media in fetch.CONTAINER_TYPES or media in fetch.XLS_TYPES:
        if body[:8] == fetch.OLE_MAGIC:
            kind = "xls"
        elif media in fetch.XLS_TYPES or media.endswith("sheet"):
            kind = "xlsx"
        else:
            kind = "zip"
        try:
            body = containers.to_csv(body, kind)
        except containers.ContainerError as exc:
            raise ValueError(str(exc)) from None
        media = "text/csv"
    return body, media


def _web_format(media: str, body: bytes) -> str:
    head = body.lstrip()[:1]
    if head == b"<":
        raise ValueError("the body is HTML, not a CSV or JSON table")
    return "json" if media == "application/json" or head in (b"[", b"{") else "csv"


def _json_preview(body: bytes) -> dict:
    """The flat table a JSON body holds, or an outline of a body that is nested."""
    try:
        return preview(body, "json")
    except ValueError:
        try:
            return nested_json(body)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, TypeError, AttributeError):
            raise ValueError("the body does not parse as JSON") from None


def _web_table(body: bytes, fmt: str) -> tuple[dict, str]:
    """The preview and the format to store: json, csv, or text (whitespace columns).

    A text/plain body with no commas is one column to the CSV reader. When that happens the whitespace reader counts the
    rows, and the original bytes are what the sandbox opens."""
    if fmt == "json":
        try:
            table = _json_preview(body)
        except ValueError as exc:
            raise ValueError(f"the file is not a CSV or JSON table: {exc}") from None
        if table.get("outline"):
            return table, "json"
        if table["row_count"] < 1:
            raise ValueError("the file has no data rows")
        return table, "json"
    table = None
    try:
        table = preview(body, "csv")
    except ValueError:
        table = None
    if table is not None and len(table["columns"]) >= 2 and table["row_count"] >= 1:
        return table, "csv"
    try:
        table = preview(body, "text")
    except ValueError as exc:
        raise ValueError(f"the file is not a CSV, JSON or plain-text table: {exc}") from None
    if len(table["columns"]) < 2:
        raise ValueError("the file is not a table: a table needs at least two columns")
    if table["row_count"] < 1:
        raise ValueError("the file has no data rows")
    return table, "text"


def _web_name(url: str, name: str | None, fmt: str) -> str:
    base = name if name is not None else unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or WEB_NAME_FALLBACK
    base = clean_name(base)
    suffix = {"json": ".json", "csv": ".csv", "text": ".txt"}[fmt]
    return base if base.lower().endswith(suffix) else f"{base}{suffix}"


def _existing_web(store: DatasetStore, url: str, table_request: str | None = None) -> dict | None:
    """The newest stored copy of this address, only while it is younger than the reuse window.

    Motivation: a fixtures and results file fetched on 2026-11-27 was handed back for a mission run on 2026-12-01, so the
    league simulation saw 110 played matches where the source held 120. A copy past the window is fetched again."""
    if not store.root.is_dir():
        return None
    now = time.time()
    matches = []
    for folder in store.root.iterdir():
        try:
            meta = store.get(folder.name)
        except KeyError:
            continue
        provenance = meta.get("provenance") or {}
        if (provenance.get("source") == "web" and provenance.get("url") == url
                and provenance.get("table_request") == table_request
                and now - float(meta.get("created") or 0) <= REUSE_S):
            matches.append(meta)
    return max(matches, key=lambda meta: meta["created"]) if matches else None


TICKER_TOKEN = re.compile(r"[A-Z]{2,5}")
PREFIX_TICKER = re.compile(r"[A-Za-z]{2,5}")


def _name_ticker(name: str | None) -> str | None:
    """The first all-capitals token of 2 to 5 letters in a file name that is not a generic word: NVDA in NVDA_daily.csv."""
    for token in re.findall(r"[A-Za-z0-9]+", name or ""):
        if TICKER_TOKEN.fullmatch(token) and token.lower() not in GENERIC:
            return token
    return None


def _dotted_column_tickers(body: bytes) -> set[str]:
    """Tickers that lead a column header such as AAPL.Close. validate_table reads only bare ticker headers, so these are
    read here, with the same comment and blank-line rules."""
    try:
        lines = [line for line in table_lines(body.decode("utf-8-sig")) if line.strip()]
        header = next(csv.reader(lines[:1]), [])
    except (UnicodeDecodeError, csv.Error):
        return set()
    tickers = set()
    for cell in header:
        head, dot, _ = cell.strip().partition(".")
        if dot and PREFIX_TICKER.fullmatch(head):
            tickers.add(head.upper())
    return tickers


def name_entity_refusal(name: str | None, body: bytes, final_url: str = "") -> str | None:
    """Why the bytes contradict the ticker in the name, or None.

    Motivation vs Logic
    Motivation: a file saved as NVDA_daily.csv held Apple's columns on 2026-11-26 and the planner used it for a forecast.
    Logic: the name's ticker is checked against the file's own tickers. Column headers such as AAPL.Close are read first,
    then validate_table (commit 8eb4342) reads the entity cells, comments and address. Only a rival ticker refuses; a file
    that names no entity is not refused, as validate_table decides."""
    ticker = _name_ticker(name)
    if ticker is None:
        return None
    rivals = sorted(_dotted_column_tickers(body) - {ticker})
    if not rivals:
        verdict = validate_table({"claim_id": "download", "entity": ticker, "aliases": [ticker], "series_name": name},
                                 body, final_url=final_url)
        if verdict["status"] != "wrong_entity":
            return None
        rivals = sorted(item.upper() for item in (verdict["rivals"] or [verdict["observed_entity"]]))
    return (f"the name {name!r} names {ticker}, but the file names {', '.join(rivals)}; refused, nothing was stored")


def _guard_name(name, body: bytes, url: str) -> None:
    if isinstance(name, str) and name.strip():
        reason = name_entity_refusal(name, body, url)
        if reason:
            raise ValueError(reason)


def download_web_data_tool(ctx: OpenDataContext, live: LiveMounts) -> Tool:
    def run(args: dict, _key: str) -> dict:
        if isinstance(args, dict):
            args = dict(args)
            # Live AURATE 10e4fec9 (2026-12-25): source held the page address that url takes.
            if "url" not in args and isinstance(args.get("source"), str) and args["source"].strip():
                args["url"] = args.pop("source")
            else:
                args.pop("source", None)
        args = _arguments(args, {"url", "name", "licence_key", "table"}, {"url"})
        url = args["url"]
        if not isinstance(url, str) or not url.strip():
            raise ArgumentRejected("url must be the https address of a CSV, JSON, HTML or PDF file")
        url = url.strip()
        if urlsplit(url).scheme.lower() != "https":
            raise ValueError("url must start with https://")
        name = args.get("name")
        if name is not None and not isinstance(name, str):
            raise ArgumentRejected("name must be text")
        table = args.get("table")
        if table is not None and (isinstance(table, bool) or not isinstance(table, (int, str))):
            raise ArgumentRejected("table must be a candidate index or a locator such as table[2] or __NEXT_DATA__:$.props")
        key = args.get("licence_key") or UNVERIFIED
        if not isinstance(key, str):
            raise ValueError(f"licence_key must be text: {UNVERIFIED} or one of: {', '.join(sorted(KNOWN_LICENCE_KEYS))}")
        if key not in KNOWN_LICENCE_KEYS:
            # Panel CPI (2026-11-26) was refused twice for a FRED CSV because it named a key not in the list. The key is a
            # provenance label, so a key with no record is stored as unverified and the download goes ahead.
            key = UNVERIFIED
        store = _store(ctx)
        _room(live)
        table_request = None if table is None else str(table)
        existing = _existing_web(store, url, table_request)
        if existing is not None:
            body = store.path(existing["id"]).read_bytes()
            _guard_name(name, body, url)
            stored_as = existing["provenance"]["format"]
            meta = dict(existing, preview=_json_preview(body) if stored_as == "json" else preview(body, stored_as))
        else:
            if url in live.failed:
                raise ValueError(f"this address already failed in this mission ({live.failed[url]}), so it is not fetched "
                                 "again. A data file link that web_fetch listed for the page remains a route")
            try:
                fetched = fetch.download(url)      # refuses private addresses, redirects to them, and types or sizes it does not accept
            except fetch.DownloadError as exc:
                if PERMANENT_FAILURE.search(str(exc)):
                    live.failed[url] = str(exc)[:160]
                raise
            media = fetch.media_type(fetched["content_type"])
            if media in fetch.HTML_TYPES or media in fetch.PDF_TYPES:
                # A page or a PDF lands its best table (or the one named by table), with the other candidates listed on the
                # result. The name guard applies to the landed CSV exactly as it does to any other download.
                land = pdf_landing.land_pdf if media in fetch.PDF_TYPES else html_landing.land_html
                meta, _ = land(fetched, store=store, name=_web_name(url, None, "csv"), url=url,
                               licence_key=key, table=table)
                reason = (name_entity_refusal(name, store.path(meta["id"]).read_bytes(), url)
                          if isinstance(name, str) and name.strip() else None)
                if reason:
                    raise ValueError(reason.replace("nothing was stored", "the table was not mounted"))
            else:
                body, media = _as_table(fetched)
                fmt = _web_format(media, body)
                table_info, fmt = _web_table(body, fmt)
                _guard_name(name, body, url)
                provenance = {"source": "web", "format": fmt, "url": url, "final_url": fetched["final_url"],
                              "content_type": fetched["content_type"], "retrieved_at": fetched["retrieved_at"],
                              "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body), "licence_key": key,
                              "series_bound": False, "table_request": None}
                # The caller's name is not the series. The address supplies the working file name.
                meta = dict(store.add(_web_name(url, None, fmt), body, provenance=provenance), preview=table_info)
        mount = _mount(ctx, live, meta)
        provenance = meta["provenance"]
        extra = {"source": "web", "url": provenance["url"], "final_url": provenance["final_url"],
                 "licence_key": provenance["licence_key"], "series_bound": False}
        if provenance.get("html") or provenance.get("pdf"):
            extra["extraction"] = provenance["extraction"]
            extra["other_tables"] = provenance["extraction"]["other_tables"]
        if isinstance(name, str) and name.strip():
            extra["caller_name_ignored"] = True
        return _result(meta, mount, extra)
    return Tool("download_web_data", run, idempotent=True)


def extract_text_figures_tool(ctx: OpenDataContext, live: LiveMounts, fetch_fn: Callable | None = None,
                              client: Any = None) -> Tool:
    """Dated figures stated in a page's sentences, verified against the page and stored as a CSV with provenance."""
    def run(args: dict, _key: str) -> dict:
        from prophet_agent.research import archive, text_figures
        args = _arguments(args, {"url", "measure", "entity"}, {"url", "measure"})
        url = args["url"]
        if not isinstance(url, str) or urlsplit(url.strip()).scheme.lower() != "https":
            raise ArgumentRejected("url must be the https address of the page that states the figures")
        url = url.strip()
        entity = args.get("entity") if isinstance(args.get("entity"), str) else None
        if fetch_fn is None:
            from prophet_agent.research.fetch import fetch_page as fetch_one
        else:
            fetch_one = fetch_fn
        page = fetch_one(url)
        archived = None
        if not page.ok and str(page.note or "").startswith("interstitial"):
            snap = archive.snapshot(url)
            if snap:
                copy = fetch_one(snap["url"])
                if copy.ok:
                    page, archived = copy, snap
        if not page.ok:
            raise ValueError(f"the page could not be read ({str(page.note)[:160]}); choose another page or source")
        try:
            found = text_figures.extract(page.text, args["measure"], entity=entity, client=client)
        except text_figures.TextFigureError as exc:
            raise ValueError(str(exc)) from None
        rejected = [{k: r.get(k) for k in ("period", "value", "quote", "reason")} for r in found["rejected"][:12]]
        if not found["rows"]:
            return {"rows": 0, "rejected": rejected, "sentences_read": found["sentences_read"],
                    "note": "no figure on this page could be verified against its sentences; nothing was stored"}
        store = _store(ctx)
        _room(live)
        body = text_figures.to_csv(found["rows"])
        provenance = {"source": "web", "format": "csv", "url": url, "final_url": page.final_url,
                      "content_type": "text/csv", "retrieved_at": page.fetched_at,
                      "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body), "licence_key": UNVERIFIED,
                      "series_bound": False, "table_request": None,
                      "extraction": {"method": "text_figures", "measure": args["measure"], "model": found["model"],
                                     "sentences_read": found["sentences_read"], "rows": len(found["rows"]),
                                     "rejected": len(found["rejected"]), "page_sha256": page.sha256,
                                     **({"archived_snapshot": archived["url"], "snapshot_date": archived["date"]}
                                        if archived else {})}}
        meta = dict(store.add(_web_name(url, None, "csv").replace(".csv", "_figures.csv"), body, provenance=provenance),
                    preview=preview(body, "csv"))
        mount = _mount(ctx, live, meta)
        extra = {"source": "web_text", "url": url, "rejected": rejected, "sentences_read": found["sentences_read"],
                 "note": "each row is a figure the page states, with its quote; rows the page contradicts are left out"}
        if archived:
            extra["archived"] = {"snapshot": archived["url"], "snapshot_date": archived["date"]}
        return _result(meta, mount, extra)
    return Tool("extract_text_figures", run, idempotent=True)


EXTRACT_TEXT_FIGURES_SPEC = {
    "name": "extract_text_figures",
    "title": "Figures from page text",
    "activity": "Extracting figures from text",
    "description": "Turn figures a page states in its sentences (a press release, a statistical report, a news article) "
                   "into a dated CSV in in/: one row per period with value, unit, entity and the exact quote. A model "
                   "proposes the rows and code keeps only those whose quote is in the page word for word, whose number is in "
                   "the quote and whose period is one dated period; rows that contradict each other are left out and "
                   "listed. Use it when the figures exist only as text; never retype numbers from a passage into a cell. "
                   "The file's address is its source.",
    "args": {"url": "https address of the page that states the figures",
             "measure": "what is measured, for example 'unemployment rate'",
             "entity": "optional country, region or group the figures are for"},
}


LIST_SOURCES_SPEC = {
    "name": "open_data_sources",
    "title": "Open data sources",
    "activity": "Listing open data sources",
    "description": "List the open-data sources that can be downloaded without a key, with the parameters each one takes. "
                   "Read-only.",
    "args": {"none": "takes no arguments; send an empty object"},
}

SEARCH_OPEN_DATA_SPEC = {
    "name": "search_open_data",
    "title": "Open data catalogue search",
    "activity": "Searching open data catalogues",
    "description": "Find an official series when its source or codes are not known: searches the catalogues of 80+ "
                   "providers (IMF, ILO, OECD, Eurostat, World Bank, central banks, national statistics offices). With a "
                   "query alone it lists matching datasets; with dataset (PROVIDER/DATASET from that list) it lists the "
                   "series inside, each with its frequency and the exact download_open_data call. Use it before guessing "
                   "any series code, and to learn which frequencies are published. Read-only.",
    "args": {"query": "the measure and the place, for example 'Viet Nam unemployment rate' (use the country's UN name)",
             "dataset": "optional PROVIDER/DATASET from a previous search, for example ILO/UNE_DEAP_SEX_AGE_RT",
             "provider": "optional provider code, such as RBA, WB, IMF or OECD, to search one publisher's datasets. ABS "
                         "searches the Australian Bureau of Statistics' own catalogue (states, cities, housing, prices, "
                         "population, trade), which is fuller and newer than the mirror's",
             "limit": "optional number of results, 1 to 25; default 10"},
}

DOWNLOAD_OPEN_DATA_SPEC = {
    "name": "download_open_data",
    "title": "Open data download",
    "activity": "Downloading open data",
    "description": "Download one source from open_data_sources into the mission's files. The result gives the dataset "
                   "id, the first rows and sandbox_file, the path sandbox_python reads it at (in/<name>) from its next call "
                   "on. The same source and parameters return the stored copy without downloading again.",
    "args": {"source": "a source key from open_data_sources",
             "params": "object of that source's parameters, named as open_data_sources lists them"},
}

DOWNLOAD_WEB_DATA_SPEC = {
    "name": "download_web_data",
    "title": "Web data download",
    "activity": "Downloading a web file",
    "description": "Download one CSV, JSON, plain-text table, ZIP, workbook, HTML page or PDF from an https address into the "
                   "mission's files. An HTML page lands its best data table (from its markup or its embedded JSON, such as "
                   "__NEXT_DATA__) as CSV, with provenance; a PDF lands its best table (ruled tables first, then aligned "
                   "text columns) as CSV, with its page. The result lists the other tables by index, header and row "
                   "count, and table picks another (a whole number, or a locator such as page3.table1 for a PDF). A page or "
                   "PDF with no data table is refused. web_fetch and extract_page_tables can read that page. The stored name comes "
                   "from the address. A name you pass is ignored, and series_bound stays false until bind_series accepts "
                   "the file. The full file is mounted at sandbox_file (in/<name>) for sandbox_python. Use this, not "
                   "web_fetch, when the URL is the data file or a page or PDF with a table. Its licence_key is unverified "
                   "unless a known key is given.",
    "args": {"url": "https address of a CSV, JSON, plain-text, ZIP, workbook, HTML or PDF file",
             "name": "optional; ignored. The stored name comes from the address",
             "licence_key": f"optional known key ({', '.join(sorted(KNOWN_LICENCE_KEYS))}); leave out when unknown",
             "table": "optional, for an HTML page or PDF: the index of a candidate (a whole number) or its locator, such as "
                      "table[2], __NEXT_DATA__:$.props.pageProps.standings or page3.table1; leave out for the best table"},
}


MARKET_PRICES_SPEC = {
    "name": "download_market_prices",
    "title": "Daily market prices",
    "activity": "Downloading daily prices",
    "description": "Download daily open, high, low, close and volume for one stock, ETF, index, futures contract or currency "
                   "pair between two dates. The endpoints are tried in order (Yahoo, Nasdaq, Stooq, FRED for US indices, Coin Metrics for crypto, "
                   "European Central Bank rates for currency pairs). The first table whose symbol matches the request "
                   "is stored in the mission's files. The result names the endpoint that answered and each endpoint that "
                   "failed, with its reason. The file is mounted at sandbox_file (in/<name>) for sandbox_python. Pages and "
                   "bot checks are not passed. A name for another ticker is refused.",
    "args": {"symbol": "ticker such as NVDA, SPY, ^GSPC, GC=F (gold futures), AUDUSD=X (a currency pair) or BTC-USD (crypto)",
             "start": "first day, YYYY-MM-DD",
             "end": "last day, YYYY-MM-DD",
             "name": "optional file name; refused when it names another ticker. Left out, the file is SYMBOL_daily.csv"},
}


def _market_file(name, symbol: str) -> str:
    if isinstance(name, str) and name.strip():
        base = clean_name(name)
    else:
        base = f"{re.sub(r'[^A-Za-z0-9]', '', symbol)}_daily.csv"
    return base if base.lower().endswith(".csv") else f"{base}.csv"


def _market_refusal(symbol: str, failed: list[dict]) -> str:
    reasons = "; ".join(f"{item['source']}: {item['reason']}" for item in failed) or "no endpoint was tried"
    # Missions GOLD and BTC (2026-12-22): DFII10 and T10YIE, which are FRED codes, and VIX without its index sign were asked for here.
    return (f"no keyless endpoint returned a matching table for {symbol} ({reasons}); nothing was stored. An index is written with "
            "its sign or suffix (^VIX, ^GSPC, ^TNX, DX-Y.NYB). An economic series such as a yield, a rate or a spread is not a market "
            "symbol: use download_open_data with source fred and its code as id")


def _existing_market(store: DatasetStore, symbol: str, start: str, end: str) -> dict | None:
    if not store.root.is_dir():
        return None
    matches = []
    for folder in store.root.iterdir():
        try:
            meta = store.get(folder.name)
        except KeyError:
            continue
        provenance = meta.get("provenance") or {}
        if (provenance.get("source") == "market" and provenance.get("symbol") == symbol
                and provenance.get("start") == start and provenance.get("end") == end):
            matches.append(meta)
    return max(matches, key=lambda meta: meta["created"]) if matches else None


def download_market_prices_tool(ctx: OpenDataContext, live: LiveMounts) -> Tool:
    """Daily prices for one symbol through market.fetch_daily_prices, stored with the endpoint that answered. The name is
    checked against the symbol before anything is stored, so a file cannot carry another ticker's name."""
    def run(args: dict, _key: str) -> dict:
        if isinstance(args, dict):
            args = dict(args)
            # Live SPX 57eb17a1 (2026-12-28): start_date and end_date name the same range as start and end.
            if "start" not in args and "start_date" in args:
                args["start"] = args.pop("start_date")
            else:
                args.pop("start_date", None)
            if "end" not in args and "end_date" in args:
                args["end"] = args.pop("end_date")
            else:
                args.pop("end_date", None)
        args = _arguments(args, {"symbol", "start", "end", "name"}, {"symbol", "start", "end"})
        symbol = market.normalise_symbol(args["symbol"])
        first, last = market.parse_range(args["start"], args["end"])
        start, end = first.isoformat(), last.isoformat()
        name = args.get("name")
        if name is not None and not isinstance(name, str):
            raise ArgumentRejected("name must be text")
        store = _store(ctx)
        _room(live)
        existing = _existing_market(store, symbol, start, end)
        if existing is not None:
            meta = existing
            body = store.path(existing["id"]).read_bytes()
            endpoint = existing["provenance"]["endpoint"]
        else:
            got = market.fetch_daily_prices(symbol, start, end)
            if not got["ok"]:
                raise ValueError(_market_refusal(symbol, got["failed"]))
            body, endpoint = got["csv"], got["endpoint"]
            meta = None
            provenance = {"source": "market", "endpoint_source": got["source"], "endpoint": endpoint, "symbol": symbol,
                          "start": start, "end": end, "retrieved_at": got["retrieved_at"],
                          "returned_symbol": got["returned_symbol"], "entity_check": got["entity_check"],
                          "currency": got["currency"], "exchange": got["exchange"], "failed": got["failed"],
                          "row_count": got["row_count"], "first_date": got["first_date"],
                          "last_date": got["last_date"], "format": "csv",
                          "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
                          "series_bound": False}
        # The symbol is what was downloaded, so a name with another ticker in it is not used: the file gets its own symbol's
        # name. The whole call used to be refused, and "BTC-USD_daily.csv" counted as another ticker for BTC-USD (2026-12-22).
        renamed = None
        claimed = _name_ticker(name)
        if claimed is not None and claimed not in re.findall(r"[A-Z0-9]+", symbol) and claimed != re.sub(r"[^A-Z0-9]", "", symbol):
            renamed, name = name, None
        if meta is None:
            meta = store.add(_market_file(name, symbol), body, provenance=provenance)
        provenance = meta["provenance"]
        meta = dict(meta, preview=preview(body, "csv"))
        mount = _mount(ctx, live, meta)
        extra = {"source": "market", "symbol": symbol, "endpoint": provenance["endpoint"],
                 "endpoint_source": provenance["endpoint_source"], "entity_check": provenance["entity_check"],
                 "currency": provenance["currency"], "exchange": provenance["exchange"], "series_bound": False,
                 "provenance": provenance,
                 **({"name_note": f"{renamed!r} names another ticker, so the file is stored under {symbol}"} if renamed else {})}
        return _result(meta, mount, extra)
    return Tool("download_market_prices", run, idempotent=True)


def open_data_tools(datasets: dict[str, Path] | None, context: OpenDataContext | None) -> dict[str, tuple[Tool, dict]]:
    """The open-data tools as (tool, spec) pairs for default_tools. open_data_sources is always offered. The downloads
    and the live-mount sandbox are offered only with a mission context; the sandbox then reads the downloads of this run."""
    live = LiveMounts(datasets)
    pairs: dict[str, tuple[Tool, dict]] = {"open_data_sources": (list_sources_tool(), LIST_SOURCES_SPEC),
                                           "search_open_data": (search_open_data_tool(), SEARCH_OPEN_DATA_SPEC)}
    if context is not None:
        pairs["sandbox_python"] = (live_sandbox_tool(live), SANDBOX_PYTHON_SPEC)
        pairs["download_open_data"] = (download_open_data_tool(context, live), DOWNLOAD_OPEN_DATA_SPEC)
        pairs["extract_text_figures"] = (extract_text_figures_tool(context, live), EXTRACT_TEXT_FIGURES_SPEC)
        pairs["download_web_data"] = (download_web_data_tool(context, live), DOWNLOAD_WEB_DATA_SPEC)
        pairs["download_market_prices"] = (download_market_prices_tool(context, live), MARKET_PRICES_SPEC)
        from prophet_agent.tools.source_table_tools import source_table_tools
        pairs.update(source_table_tools(context, live))
    return pairs
