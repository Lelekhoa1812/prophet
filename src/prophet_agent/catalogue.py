"""User and agent facing catalogue metadata for skills and tools.

Names remain the stable execution and mention ids. ``command`` is a short, readable
slash-command alias intended for chips; it is deliberately separate from the id.
"""
from __future__ import annotations

import re
from typing import Any, Iterable


def _command(value: str) -> str:
    words = re.findall(r"[a-z0-9]+", value.lower())
    return "_".join(words[:3]) or "item"


def one_line(text: str, limit: int = 120) -> str:
    """The first complete sentence of a description, cut at a word with an ellipsis when it is longer than ``limit``."""
    flat = " ".join(str(text or "").split())
    m = re.match(r"(.+?[a-z0-9)\]][.])(?:\s|$)", flat)       # a full stop after a word, not inside "e.g." or a number
    first = m.group(1) if m else flat
    if len(first) <= limit:
        return first
    cut = first[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "..."


def _unique(rows: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    seen: set[str] = set()
    for row in rows:
        command = row["command"]
        if not re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+){0,2}", command):
            raise ValueError(f"invalid {kind} command {command!r}")
        if command in seen:
            raise ValueError(f"duplicate {kind} command {command!r}")
        seen.add(command)
    return rows


def skill_catalogue(skills: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enrich legacy skill rows with usage grouping, short command and visibility."""
    rows = []
    for skill in skills:
        name = str(skill["name"])
        title = str(skill.get("title") or re.sub(r"[-_]+", " ", name).strip().capitalize())
        summary = str(skill.get("summary", ""))
        group_by_name = {
            "profile_data": "Profiling and preparation",
            "missing_data": "Profiling and preparation",
            "intermittent_demand": "Profiling and preparation",
            "analogue_impute": "Profiling and preparation",
            "research_playbook": "Research",
            "market_research": "Research",
            "handover": "Reporting",
        }
        rows.append({"name": name, "id": name, "title": title, "summary": summary,
                     "group": skill.get("group", group_by_name.get(name, "Modelling and validation")),
                     "usage": skill.get("usage", "playbook"),
                     "command": skill.get("command", name if re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+){0,2}", name)
                                          else _command(name)),
                     "aliases": list(skill.get("aliases") or []),
                     "visibility": skill.get("visibility", "user")})
    return _unique(rows, "skill")


# Technical helper tools are intentionally available to the agent without becoming
# an unbounded user menu. Explicit overrides keep visible labels useful and aliases compact.
_USER_TOOL_TITLES = {
    "inspect_data": ("Inspect data", "Profile a dataset and check its structure."),
    "backtest_series": ("Backtest series", "Compare forecasting methods on historical origins."),
    "timesfm_forecast": ("TimesFM forecast", "Generate a TimesFM forecast."),
    "forecast_report": ("Forecast report", "Build a forecast report and supporting artifacts."),
    "web_search": ("Search the web", "Find current information from web sources."),
    "web_fetch": ("Read a web page", "Fetch and extract a web page."),
    "search_open_data": ("Search open data", "Find official datasets and series."),
    "download_open_data": ("Download open data", "Download an official dataset."),
    "download_web_data": ("Download web data", "Download a dataset from a web source."),
    "download_market_prices": ("Download market prices", "Get historical market prices."),
    "build_drivers": ("Build drivers", "Construct calendar and external drivers."),
    "detect_anomalies": ("Detect anomalies", "Find unusual observations and shifts."),
    "reconcile_forecasts": ("Reconcile forecasts", "Reconcile forecasts across a hierarchy."),
    "panel_backtest": ("Panel backtest", "Backtest a collection of related series."),
    "official_series": ("Official series", "Fetch a known official statistical series."),
    "web_research": ("Research a topic", "Research a question across multiple sources."),
    "analyst_skill": ("Read a playbook", "Load an analyst playbook by its stable name."),
}

_TOOL_METADATA: dict[str, dict[str, str]] = {
    "inspect_data": {"command": "inspect_data", "group": "Profiling and preparation"},
    "backtest_series": {"command": "backtest", "group": "Modelling and validation"},
    "timesfm_forecast": {"command": "timesfm", "group": "Modelling and validation"},
    "forecast_report": {"command": "forecast_report", "group": "Reporting"},
    "web_search": {"command": "web_search", "group": "Research"},
    "web_fetch": {"command": "web_page", "group": "Research"},
    "search_open_data": {"command": "open_data_search", "group": "Research"},
    "download_open_data": {"command": "open_data_download", "group": "Research"},
    "download_web_data": {"command": "web_data_download", "group": "Research"},
    "download_market_prices": {"command": "market_prices", "group": "Research"},
    "build_drivers": {"command": "build_drivers", "group": "Drivers and scenarios"},
    "detect_anomalies": {"command": "anomalies", "group": "Profiling and preparation"},
    "reconcile_forecasts": {"command": "reconcile", "group": "Modelling and validation"},
    "panel_backtest": {"command": "panel_backtest", "group": "Modelling and validation"},
    "official_series": {"command": "official_series", "group": "Research"},
    "web_research": {"command": "web_research", "group": "Research"},
    "analyst_skill": {"command": "read_playbook", "group": "Modelling and validation"},
    # Mission 16: every agent-only tool has a feature group, so discovery lists groups rather than one flat "Agent tools".
    "calibrate_intervals": {"group": "Modelling and validation"},
    "control_lab": {"group": "Modelling and validation"},
    "driver_map": {"group": "Drivers and scenarios"},
    "driver_scan": {"group": "Drivers and scenarios"},
    "scenario_forecast": {"group": "Drivers and scenarios"},
    "event_calendar": {"group": "Research"},
    "extract_page_charts": {"group": "Research"},
    "find_in_page": {"group": "Research"},
    "open_data_sources": {"group": "Research"},
    "market_benchmark": {"group": "Markets and macro"},
    "prediction_markets": {"group": "Markets and macro"},
    "official_outlook": {"group": "Markets and macro"},
    "recession_probability": {"group": "Markets and macro"},
    "risk_regime": {"group": "Markets and macro"},
    "league_backtest": {"group": "Sports"},
    "simulate_season": {"group": "Sports"},
    "sandbox_python": {"group": "Computation"},
    "notes": {"group": "Memory and coordination"},
    "context_files": {"group": "Memory and coordination"},
    "read_observation": {"group": "Memory and coordination"},
    "agent_messages": {"group": "Memory and coordination"},
    "board": {"group": "Memory and coordination"},
    "load_tools": {"group": "Memory and coordination"},
    "save_table": {"group": "Data tables"},
    "validate_table": {"group": "Data tables"},
    "bind_series": {"group": "Data tables"},
    "state_table_claim": {"group": "Data tables"},
    "diagnose_source": {"group": "Data tables"},
    "extract_page_tables": {"group": "Data tables"},
    "fuse_sources": {"group": "Data tables"},
    "calibrate_overlap": {"group": "Data tables"},
    "extract_text_figures": {"group": "Research"},
}


def tool_catalogue(tools: Iterable[Any]) -> list[dict[str, Any]]:
    """Return UI metadata while retaining each tool's stable execution name."""
    rows = []
    for tool in tools:
        name = str(getattr(tool, "name", ""))
        title, summary = _USER_TOOL_TITLES.get(name, (getattr(tool, "title", "") or name.replace("_", " ").title(),
                                                        getattr(tool, "doc", "") or ""))
        meta = _TOOL_METADATA.get(name, {})
        vis = getattr(tool, "visibility", meta.get("visibility", "user" if name in _USER_TOOL_TITLES else "agent"))
        rows.append({"name": name, "id": name, "title": title,
                     "activity": getattr(tool, "activity", "") or title,
                     "description": getattr(tool, "doc", "") or summary,
                     "summary": summary or (getattr(tool, "doc", "") or "")[:240],
                     "group": getattr(tool, "group", meta.get("group", "Agent tools")),
                     "usage": getattr(tool, "usage", "tool"),
                     "command": getattr(tool, "command", meta.get("command", _command(name))), "visibility": vis})
    # Commands only need uniqueness among user-selectable options; agent-only tools
    # retain their stable names for internal use and are never shown in the menu.
    visible = [r for r in rows if r["visibility"] == "user"]
    return _unique(visible, "tool") + [r for r in rows if r["visibility"] != "user"]


def validate_catalogue(skills: Iterable[dict[str, Any]], tools: Iterable[Any]) -> None:
    """Raise if any user-visible alias is malformed or ambiguous."""
    skill_rows = skill_catalogue(skills)
    tool_rows = tool_catalogue(tools)
    visible = [row for row in (*skill_rows, *tool_rows) if row["visibility"] == "user"]
    seen: set[str] = set()
    for row in visible:
        command = row["command"]
        if command in seen:
            raise ValueError(f"duplicate catalogue command {command!r}")
        seen.add(command)
