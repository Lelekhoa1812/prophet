"""Mission 9 (planner.v27): the routing rules for outside data are in the planner prompt.

Live, 2026-11-26: the Nvidia run had no price tool and saved a sample file under its ticker, and the EPL run kept re-parsing one
passage because the table tools were not named. The rules below name the tool for each kind of source. Text checks only: the
tools download_market_prices and extract_page_charts and web_fetch's render argument are being added on another branch, so no
test here checks that they are registered.
"""
from __future__ import annotations

from prophet_agent import prompts


def _text() -> str:
    """Everything the lead can read about its craft: the core prompt and the playbooks it loads when it needs them. Since
    planner.v45 (2026-12-22) the source, forecast and league detail lives in the playbooks, not in every step's prompt."""
    from pathlib import Path

    from prophet_agent import skills
    books = [p.read_text(encoding="utf-8") for p in sorted(Path(skills.__file__).parent.glob("*.md"))]
    return " ".join(" ".join([prompts.current("planner").text, *books]).split())


def test_the_core_prompt_is_short_and_keeps_the_honesty_rules():
    planner = prompts.current("planner")
    assert planner.version == "planner.v53"
    assert "never generate, simulate" in planner.text.lower() and "Never type a figure from memory" in " ".join(planner.text.split())
    assert len(planner.text) < 12_000 and "http" not in planner.text, "series codes and addresses belong in a playbook"


def test_every_playbook_the_core_names_exists():
    import re
    from pathlib import Path

    from prophet_agent import skills
    named = set(re.findall(r"^\s+- `([a-z_]+)`:", prompts.current("planner").text, re.M))
    have = {p.stem for p in Path(skills.__file__).parent.glob("*.md")}
    assert len(named) >= 6 and named <= have, named - have


def test_prices_statistics_tables_and_pages_each_have_a_named_route():
    text = _text()
    for fact in ("download_market_prices with symbol, start and end", "End no later than today", "extract_page_tables lists the tables",
                 "extract_page_charts reads the data embedded in a chart", "Set `render` for a page whose text needs JavaScript",
                 "Never save one entity's data under another's name", "do not try to pass a login, a paywall or a bot check",
                 "search_open_data is the usual route", "Look a code up, never guess it", "`ilostat_sdmx`"):
        assert fact in text, fact


def test_a_league_has_its_own_route():
    text = _text()
    for fact in ("simulate_season with sport `football`, or `win_loss` where there are no draws", "Never add ranges across teams",
                 "https://fixturedownload.com/download/epl-2026-GMTStandardTime.csv", "Compare the last match date with today",
                 "`history` the earlier seasons only", "table_kind league, and expected_rows"):
        assert fact in text, fact


def test_every_tool_the_playbooks_name_is_registered():
    from prophet_agent.tools import default_tools
    from prophet_agent.tools.opendata_tools import OpenDataContext
    names = set(default_tools(opendata=OpenDataContext(store=None, attach=None)))
    for tool in ("simulate_season", "find_in_page", "download_web_data", "download_market_prices", "download_open_data",
                 "extract_page_charts", "extract_text_figures", "state_table_claim", "validate_table", "backtest_series",
                 "control_lab", "calibrate_intervals", "panel_backtest", "forecast_report", "scenario_forecast", "driver_scan"):
        assert tool in names, tool


def test_the_codes_in_the_data_playbook_build_a_real_address():
    from prophet_agent.opendata import sources
    text = _text()
    assert sources.get("fred").licence_key == "fred" and "CPIAUCSL" in text
    assert "flow ABS,LF,1.0.0, key M13.3.1599.20.AUS.M" in text
    url = sources.build_url("abs_sdmx", {"flow": "ABS,LF,1.0.0", "key": "M13.3.1599.20.AUS.M"})
    assert url.endswith("/ABS,LF,1.0.0/M13.3.1599.20.AUS.M?format=csv")


def test_a_coarser_grain_is_used_and_said_never_interpolated():
    text = _text()
    assert "If the source is published at a coarser grain, forecast at that grain and say so" in text
    assert "never an invented series" in text


def test_the_composer_keeps_tested_read_and_inferred_apart():
    text = " ".join(prompts.current("composer").text.split())
    assert prompts.current("composer").version == "composer.v15"
    assert '"Tested" is only for something the analysis tested' in text
    assert "a coarser published grain" in text and "an archived source" in text


def test_direction_is_looked_for_before_a_level():
    text = _text()
    assert "mean reversion" in text and "Pass `season`" in text


def test_the_size_of_a_fan_out_follows_the_question():
    text = _text()
    assert "lanes (2 to 50 researchers at once, sharing a board)" in text
    assert "The size of the fan-out follows the question" in text
