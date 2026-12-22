"""Tools the goal loop can call. Each is a runtime Tool with a stated idempotency."""
import threading
from dataclasses import replace
from pathlib import Path

from .arguments import forgiving
from .data_tools import BACKTEST_SPEC, INSPECT_DATA_SPEC, backtest_tool, inspect_data_tool, make_inspect
from .calibrate_tool import CALIBRATE_SPEC, calibrate_tool
from .chart_tools import chart_tool_pair
from .panel_tool import PANEL_BACKTEST_SPEC, panel_backtest_tool
from .reconcile_tool import RECONCILE_FORECASTS_SPEC, reconcile_forecasts_tool
from .lab_tool import LAB_TOOL_SPEC
from .lab_tool import lab_tool as make_lab_tool
from .drivers_tool import (BUILD_DRIVERS_SPEC, DETECT_ANOMALIES_SPEC, build_drivers_tool, detect_anomalies_tool)
from .notebook_tools import SAVE_TABLE_SPEC, NotebookBinding, save_table_tool
from .opendata_tools import (DOWNLOAD_OPEN_DATA_SPEC, DOWNLOAD_WEB_DATA_SPEC, LIST_SOURCES_SPEC, MARKET_PRICES_SPEC,
                             SEARCH_OPEN_DATA_SPEC, search_open_data_tool, EXTRACT_TEXT_FIGURES_SPEC,
                             extract_text_figures_tool,
                             LiveMounts, OpenDataContext, download_market_prices_tool, download_open_data_tool,
                             download_web_data_tool, list_sources_tool, live_sandbox_tool)
from .research_tools import tools as research_tool_pairs
from .jev_tools import jev_tool_pairs
from .source_table_tools import source_table_tools
from .report_tool import FORECAST_REPORT_SPEC, forecast_report_tool
from .market_benchmark_tool import MARKET_BENCHMARK_SPEC, market_benchmark_tool
from .event_calendar_tool import EVENT_CALENDAR_SPEC, event_calendar_tool
from .recession_probability_tool import RECESSION_PROBABILITY_SPEC, recession_probability_tool
from .prediction_markets_tool import PREDICTION_MARKETS_SPEC, prediction_markets_tool
from .official_outlook_tool import OFFICIAL_OUTLOOK_SPEC, official_outlook_tool
from .driver_scan_tool import DRIVER_SCAN_SPEC, driver_scan_tool
from .league_backtest_tool import LEAGUE_BACKTEST_SPEC, league_backtest_tool
from .official_series_tool import OFFICIAL_SERIES_SPEC, official_series_tool
from .risk_regime_tool import RISK_REGIME_SPEC, risk_regime_tool
from .sports_tool import SIMULATE_SEASON_SPEC, simulate_season_tool
from .fundamentals_tool import (DRIVER_MAP_SPEC, SCENARIO_FORECAST_SPEC, driver_map_tool,
                                scenario_forecast_tool)
from .sandbox_tool import SANDBOX_PYTHON_SPEC, sandbox_python_tool
from .skill_tool import ANALYST_SKILL_SPEC, skill_tool
from .timesfm_tool import QUANTILE_LEVELS, TIMESFM_TOOL_SPEC, timesfm_tool


def spec_doc(spec: dict) -> str:
    """One planner-facing block built from a tool spec, so the planner sees the exact argument names."""
    args = "; ".join(f"{name}: {desc}" for name, desc in spec["args"].items())
    return f"{spec['description']} Arguments (use these names only): {args}."


def default_tools(datasets: dict[str, Path] | None = None, binding: NotebookBinding | None = None, *,
                  opendata: OpenDataContext | None = None) -> dict:
    """The tool set for one mission. ``datasets`` maps the person's file names to paths; with none, the data tools are
    left out, so the planner is never offered something it cannot use. ``binding`` is set for a notebook turn only,
    which is the only place ``save_table`` is offered. ``opendata`` is the mission's dataset store and attach hook; it
    enables the download tools and makes the sandbox read files downloaded during the run."""
    specs = {
        "timesfm_forecast": (timesfm_tool(), TIMESFM_TOOL_SPEC),
        "backtest_series": (backtest_tool(), BACKTEST_SPEC),
        "forecast_report": (forecast_report_tool(), FORECAST_REPORT_SPEC),
        "simulate_season": (simulate_season_tool(datasets), SIMULATE_SEASON_SPEC),
        "sandbox_python": (sandbox_python_tool(datasets), SANDBOX_PYTHON_SPEC),
        "build_drivers": (build_drivers_tool(), BUILD_DRIVERS_SPEC),
        "detect_anomalies": (detect_anomalies_tool(), DETECT_ANOMALIES_SPEC),
        "analyst_skill": (skill_tool(), ANALYST_SKILL_SPEC),
        "control_lab": (make_lab_tool(), LAB_TOOL_SPEC),
        "calibrate_intervals": (calibrate_tool(), CALIBRATE_SPEC),
        "panel_backtest": (panel_backtest_tool(), PANEL_BACKTEST_SPEC),
        "reconcile_forecasts": (reconcile_forecasts_tool(), RECONCILE_FORECASTS_SPEC),
        "driver_map": (driver_map_tool(), DRIVER_MAP_SPEC),
        "scenario_forecast": (scenario_forecast_tool(), SCENARIO_FORECAST_SPEC),
        "market_benchmark": (market_benchmark_tool(), MARKET_BENCHMARK_SPEC),
        "official_outlook": (official_outlook_tool(), OFFICIAL_OUTLOOK_SPEC),
        "event_calendar": (event_calendar_tool(), EVENT_CALENDAR_SPEC),
        "recession_probability": (recession_probability_tool(), RECESSION_PROBABILITY_SPEC),
        "prediction_markets": (prediction_markets_tool(), PREDICTION_MARKETS_SPEC),
        "driver_scan": (driver_scan_tool(), DRIVER_SCAN_SPEC),
        "league_backtest": (league_backtest_tool(), LEAGUE_BACKTEST_SPEC),
        "official_series": (official_series_tool(), OFFICIAL_SERIES_SPEC),
        "risk_regime": (risk_regime_tool(), RISK_REGIME_SPEC),
    }
    for tool, spec in research_tool_pairs():
        specs[tool.name] = (tool, spec)
    for tool, spec in jev_tool_pairs():     # empty unless PROPHET_JEV_TOOLS=1 and a key is set: a default mission never sees them
        specs[tool.name] = (tool, spec)
    if binding is not None:
        specs["save_table"] = (save_table_tool(binding), SAVE_TABLE_SPEC)
    # One LiveMounts for the whole mission: the download tools, the source tables, the chart tool and the sandbox all
    # mount into it, so a chart series landed in this run is read by the next sandbox_python call.
    live = LiveMounts(datasets)
    # inspect_data is always offered and reads the live files. Live GOLD a00e870d (2026-11-28): it was offered only when the
    # mission started with files, so in part 1 the call was an unknown tool (no ledger step); part 2 was built with the files
    # downloaded since, offered the tool, and the replay asked for a step the ledger never held. The mission failed.
    specs["inspect_data"] = (replace(inspect_data_tool(datasets), fn=lambda args, key: make_inspect(live.mounts())(args, key)),
                             INSPECT_DATA_SPEC)
    if "web_fetch" in specs:
        tool, spec = specs["web_fetch"]
        specs["web_fetch"] = (replace(tool, fn=refuse_walled_hosts(tool.fn)), spec)
    specs.update(_open_data_tools(opendata, live))
    specs.update(chart_tool_pair(datasets, opendata, live))
    from prophet_agent.tools.sports_tool import _fetch as _season_fetch
    specs["simulate_season"] = (simulate_season_tool(datasets, live, _season_fetch), SIMULATE_SEASON_SPEC)   # reads downloads too
    download = specs.get("download_web_data")
    if download is not None and opendata is not None and opendata.store is not None:
        # SciRes re-run 2026-11-24 was told to call download_web_data and pasted the preview instead. Landing the file
        # inside the fetch puts the full bytes on the mission before the planner writes a cell. web_research meets the
        # same files, so it lands them too.
        for name in ("web_fetch", "web_research"):
            tool, spec = specs[name]
            specs[name] = (replace(tool, fn=_fetch_lands_the_file(tool.fn, download[0].fn)), spec)
    for name in LOOKUPS & set(specs):
        tool, spec = specs[name]
        specs[name] = (forgiving(tool, set(spec["args"])), spec)
    return {name: replace(tool, doc=spec_doc(spec), title=spec["title"], activity=spec["activity"])
            for name, (tool, spec) in specs.items()}


# Tools that look something up or fetch it; see arguments.forgiving.
LOOKUPS = {"web_search", "web_fetch", "web_research", "find_in_page", "search_open_data", "download_web_data",
           "download_market_prices", "inspect_data"}


def refuse_walled_hosts(fn):
    """A web_fetch that refuses a host which already answered this mission with a bot check or a CAPTCHA.

    Motivation: panel round 5 (NEM, 2026-11-27), a research sub-agent fetched aemo.com.au pages five times after the first
    answered with a bot check, and stalled. The host is matched exactly, so www.aemo.com.au data files stay reachable.
    """
    import re
    from urllib.parse import urlsplit

    from prophet_agent.research import archive
    # Audit 2026-12-09 (owner decision: block dead hosts): consent and login walls are a host's, like a bot check; a host
    # that timed out or did not resolve twice is dead for the mission (worldgoldcouncil.org: 19 timeouts); a 406, a 5xx and
    # a file that is not text are not fetched twice either.
    wall = re.compile(r"^interstitial (bot_check|captcha|consent_wall|login_wall)\b")
    gone = re.compile(r"^(HTTP (?:401|403|404|406|410|5\d\d)|content type \S+ is not text)\b")
    dead = re.compile(r"^fetch failed: (?:Connect|Read|Pool)?Timeout|did not resolve|no complete response")
    walled: dict[str, str] = {}
    failed: dict[str, str] = {}
    timeouts: dict[str, int] = {}
    same: dict[str, list] = {}    # address -> [sha256 of the page last returned, reads in a row that showed nothing new, its length]
    shown: dict[str, set] = {}    # address -> the passages and text positions already handed over
    errors: dict[str, int] = {}   # address -> failed answers so far
    guard = threading.Lock()      # researchers run side by side (audit D5); the counters below are read, changed and written

    def archived(args, key, address, why):
        """The Internet Archive's copy of a walled page, labelled as one, or None (VN Unemployment, 2026-11-27)."""
        if address.startswith("https://web.archive.org/"):
            return None
        snap = archive.snapshot(address)
        if not snap:
            return None
        try:
            out = fn({**args, "url": snap["url"]}, f"{key}:archive")
        except ValueError:
            return None
        note = str(out.get("note") or "") if isinstance(out, dict) else ""
        if not isinstance(out, dict) or wall.match(note) or gone.match(note):
            return None
        out["archived"] = {"original": address, "snapshot": snap["url"], "snapshot_date": snap["date"]}
        out["archive_note"] = (f"the live page answered with a {why}; this is the Internet Archive's copy from "
                               f"{snap['date']}. Figures on it are as of that date; cite the original address and the date")
        return out

    def run(args, key):
        url = args.get("url") if isinstance(args, dict) else None
        address = url.strip() if isinstance(url, str) else ""
        host = (urlsplit(address).hostname or "").lower() if address else ""
        if host and host in walled:
            copy = archived(args, key, address, walled[host])
            if copy is not None:
                return copy
            raise ValueError(f"{host} answered with a {walled[host]} earlier in this mission, and the Internet Archive has "
                             "no readable copy of this page; do not fetch it again. Choose another source, such as "
                             "search_open_data for the same figures")
        if address in failed:
            raise ValueError(f"this address already answered {failed[address]} in this mission; do not fetch it again. "
                             "Choose another page or source")
        seen = same.get(address, [None, 0, 10 ** 9]) if address else [None, 0, 10 ** 9]
        further = isinstance(args.get("start") if isinstance(args, dict) else None, int) and args["start"] not in shown.get(address, ())
        if address and not further and seen[1] >= (EMPTY_PAGE_FETCHES if seen[2] < EMPTY_PAGE_CHARS else SAME_PAGE_FETCHES):
            if seen[2] < EMPTY_PAGE_CHARS:
                raise ValueError(f"this address returned the same {seen[2]} characters {seen[1]} times in this "
                                 "mission: a page script or an empty shell, not the document. Fetching it again returns the same "
                                 "text. Get the figure another way: web_research with the figure's own words, the press release or "
                                 "an HTML page about it instead of the PDF, or search_open_data")
            raise ValueError(f"the last {same[address][1]} reads of this page brought nothing new. What was asked for is not in the parts "
                             "matching those queries: read on with start, follow one of its links, or choose another source")
        if host and timeouts.get(host, 0) >= DEAD_HOST_TIMEOUTS:
            raise ValueError(f"{host} did not answer {timeouts[host]} times in this mission; do not fetch it again. Choose "
                             "another source for the same figures (search_open_data, an official statistics table, or a "
                             "page a search returned)")
        out = fn(args, key)
        note = str(out.get("note") or "") if isinstance(out, dict) else ""
        sha = out.get("sha256") if isinstance(out, dict) and out.get("ok") else None
        if address and isinstance(sha, str):
            with guard:
                last = same.get(address)
                if last and last[0] != sha:
                    shown.pop(address, None)
                parts = {p.get("start") for p in out.get("passages") or [] if isinstance(p, dict)} | (
                    {out["start"]} if isinstance(out.get("start"), int) else set())
                fresh = parts - shown.setdefault(address, set())
                shown[address] |= parts
                chars = out.get("chars")
                same[address] = [sha, last[1] + 1 if last and last[0] == sha and not fresh else 1,
                                 chars if isinstance(chars, int) and not isinstance(chars, bool) else 10 ** 9]
        if host and dead.search(note):
            with guard:
                timeouts[host] = timeouts.get(host, 0) + 1
        if host and (m := wall.match(note)):
            walled[host] = m.group(1).replace("_", " ")
            copy = archived(args, key, address, walled[host])
            if copy is not None:
                return copy
        elif address and (m := gone.match(note)):
            with guard:
                errors[address] = errors.get(address, 0) + 1
                # A server error passes (ONS answered 502 once, 2026-12-22, and its wages page was closed for the mission).
                if not m.group(1).startswith("HTTP 5") or errors[address] > 1:
                    failed[address] = m.group(1)
        return out
    return run


# Round 20261210-093309 (AURATE 07e87af8): a researcher fetched one Internet Archive copy of the ASX rate tracker eight times, each
# returning the same 2,015 characters of introduction, and spent its budget on it. A page that has come back unchanged this many
# times in a row is not fetched again.
SAME_PAGE_FETCHES = 3
# Round 20261213-181316 (AURATE): the Fiscal lane fetched budget.gov.au/.../bp1.pdf six times, each returning the same 365
# characters ("rendered (JavaScript shell: little text, no table, script-heavy)"), was refused at the third, kept asking and was
# ended by the stall rule with no findings; five of nine lanes in that round returned nothing. A page of fewer characters than
# EMPTY_PAGE_CHARS that comes back unchanged is dead at the second fetch, and the refusal says how to get the figure.
EMPTY_PAGE_FETCHES = 2
EMPTY_PAGE_CHARS = 800

DEAD_HOST_TIMEOUTS = 2      # timeouts or failed lookups after which a host is not fetched again in the mission


def _open_data_tools(context: OpenDataContext | None, live: LiveMounts) -> dict[str, tuple]:
    """The open-data tools around one shared LiveMounts. Same pairs as opendata_tools.open_data_tools, which makes its own
    LiveMounts and so cannot share the mission's mounts with the chart tool; the parts are the same public functions."""
    pairs = {"open_data_sources": (list_sources_tool(), LIST_SOURCES_SPEC),
             "search_open_data": (search_open_data_tool(), SEARCH_OPEN_DATA_SPEC)}
    if context is None:
        return pairs
    pairs["sandbox_python"] = (live_sandbox_tool(live), SANDBOX_PYTHON_SPEC)
    pairs["download_open_data"] = (download_open_data_tool(context, live), DOWNLOAD_OPEN_DATA_SPEC)
    pairs["extract_text_figures"] = (extract_text_figures_tool(context, live), EXTRACT_TEXT_FIGURES_SPEC)
    pairs["download_web_data"] = (download_web_data_tool(context, live), DOWNLOAD_WEB_DATA_SPEC)
    pairs["download_market_prices"] = (download_market_prices_tool(context, live), MARKET_PRICES_SPEC)
    pairs.update(source_table_tools(context, live))
    return pairs


def _fetch_lands_the_file(fetch_fn, download_fn):
    """When a fetch or a research round finds a data table, store the full file and name its sandbox path."""
    pdf_refusal = "PDF not read: "

    def run(args, key):
        out = fetch_fn(args, key)
        if not isinstance(out, dict) or not isinstance(args, dict):
            return out
        # A PDF without readable text can still hold a table the lander can take. On that exact refusal, route the
        # original HTTPS address through download_web_data, whose pinned fetch and PDF table lander validate the bytes.
        # Other fetch failures stay failures and never trigger a second request.
        if out.get("ok") is False and isinstance(out.get("note"), str) and out["note"].startswith(pdf_refusal):
            url = args.get("url")
            if isinstance(url, str) and url.strip():
                try:
                    landed = download_fn({"url": url.strip()}, key)
                except Exception as exc:
                    out["download_error"] = str(exc)[:300]
                    out["note"] = f"{out['note']}; safe PDF table extraction failed: {out['download_error']}"
                else:
                    if isinstance(landed, dict):
                        for name in ("sandbox_file", "row_count", "dataset_id", "columns", "first_rows", "last_row",
                                     "extraction", "other_tables", "final_url"):
                            if name in landed:
                                out[name] = landed[name]
                        if landed.get("sandbox_file"):
                            out["ok"] = True
                            out["data_file"] = True
                            out["pdf_table"] = True
                            out["note"] = (f"PDF text was not returned; a PDF table was extracted and mounted at "
                                           f"{landed['sandbox_file']} ({landed.get('row_count')} rows). Read that file "
                                           "in sandbox_python. Use download_web_data with a table locator to choose "
                                           "another table.")
                        else:
                            out["download_error"] = "the safe PDF downloader returned no mounted table"
                    else:
                        out["download_error"] = "the safe PDF downloader returned an invalid result"
        urls = []
        if out.get("data_file") and not out.get("pdf_table") and isinstance(args.get("url"), str):
            urls.append(args["url"].strip())
        for item in out.get("data_files") or []:
            if isinstance(item, str) and item.strip():
                urls.append(item.strip())
        seen = []
        for url in urls:
            if url not in seen:
                seen.append(url)
        landed_rows = []
        for url in seen:
            try:
                landed = download_fn({"url": url}, key)
            except Exception as exc:
                landed_rows.append({"url": url, "download_error": str(exc)[:300]})
                continue
            row = {"url": url}
            for name in ("sandbox_file", "row_count", "dataset_id", "columns", "first_rows", "name", "last_row"):
                if name in landed:
                    row[name] = landed[name]
            landed_rows.append(row)
        if not landed_rows:
            return out
        if out.get("data_file") and len(landed_rows) == 1:
            row = landed_rows[0]
            out.update({k: v for k, v in row.items() if k != "url"})
            if row.get("download_error"):
                out["download_error"] = row["download_error"]
            elif row.get("sandbox_file"):
                out["note"] = ((out.get("note") or "") + f" The full file is mounted at {row['sandbox_file']} "
                               f"({row.get('row_count')} rows). Read that file in sandbox_python.").strip()
            return out
        out["landed_files"] = landed_rows
        by_url = {row["url"]: row for row in landed_rows}
        for source in out.get("sources") or []:
            row = by_url.get(source.get("url"))
            if not row:
                continue
            source.update({k: v for k, v in row.items() if k != "url"})
        return out
    return run


def tool_catalogue() -> dict:
    """Every tool with its spec, for documentation and the /api/tools listing. The listing binding has no notebook."""
    return default_tools({"example.csv": Path("example.csv")}, binding=NotebookBinding(None, "", ""),
                         opendata=OpenDataContext(store=None, attach=None))


__all__ = ["ANALYST_SKILL_SPEC", "LAB_TOOL_SPEC", "BACKTEST_SPEC", "BUILD_DRIVERS_SPEC", "DETECT_ANOMALIES_SPEC", "FORECAST_REPORT_SPEC", "INSPECT_DATA_SPEC", "NotebookBinding",
           "QUANTILE_LEVELS", "SAVE_TABLE_SPEC", "SANDBOX_PYTHON_SPEC", "TIMESFM_TOOL_SPEC", "default_tools",
           "build_drivers_tool", "detect_anomalies_tool", "forecast_report_tool", "sandbox_python_tool", "save_table_tool", "timesfm_tool", "tool_catalogue"]
