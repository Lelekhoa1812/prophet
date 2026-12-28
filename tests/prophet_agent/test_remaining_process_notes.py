"""Remaining stall, repeat, harness and official-series notes name facts. They do not order the next move."""
from prophet_agent.runtime import goal
from prophet_agent.tools.official_series_tool import observe as official_observe


def test_the_sub_agent_stall_note_does_not_order_against_a_repeat_or_a_new_site():
    note = goal.SUB_STALL_NOTE
    assert "Do not send any of them again" not in note
    assert "Take the open items" not in note
    assert "or finish" not in note
    assert "finish" in note.lower()
    assert "dead ends" in note.lower() or "repeating" in note.lower()


def test_the_repeat_error_note_names_the_repeated_failure_without_ordering_a_rewrite():
    bad = lambda n: {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {
        "ok": False, "run_id": "a" * 32,
        "stderr_tail": f"Traceback\nFileNotFoundError: no file 'in/carried/out/series.json' line {n}"}}
    three = goal._repeat_error_note([bad(1), bad(2), bad(3)])
    assert "same error" in three
    assert "Do not rewrite" not in three
    assert "change only the failing line" not in three
    five = goal._repeat_error_note([bad(i) for i in range(5)])
    assert "analyst sub-agent" in five
    assert "instead of trying a sixth time" not in five


def test_the_harness_table_claim_brief_does_not_order_the_extract_sequence():
    tools = {"extract_page_tables": object(), "state_table_claim": object()}
    history = [{"kind": "tool", "tool": "download_web_data", "error": "html_page",
                "args": {"url": "https://example.com/table"}}]
    plan = goal._harness_plan("Read the published table", history, tools)
    assert plan and plan.get("action") == "delegate"
    task = plan.get("task") or ""
    constraints = plan.get("constraints") or ""
    text = (task + " " + constraints).lower()
    assert "call extract_page_tables" not in text
    assert "state the table claim" not in text
    assert "download" in text


def test_official_series_observe_does_not_order_the_next_forecast_tools():
    monthly = official_observe({
        "series": "sp500_monthly_long", "label": "S&P 500", "source": "shiller",
        "first": "1871-01", "last": "2026-11", "points": 1800,
        "values": [{"period": "2026-11", "value": 1.0}],
        "splice": None, "measure": "price", "provenance": {}, "figure_label": "synthetic",
    })
    nxt = str(monthly.get("next") or "")
    assert "use this source for backtest_series" not in nxt
    quarterly = official_observe({
        "series": "vn_unemployment_quarterly", "label": "VN unemployment", "source": "gso",
        "grain": "quarterly", "first": "2018-Q1", "last": "2026-Q3", "points": 35,
        "values": [{"period": "2026-Q3", "value": 2.2, "source": "https://example.com"}],
        "gaps": [], "measure": "rate", "provenance": {}, "figure_label": "retrieved",
    })
    qnext = str(quarterly.get("next") or "")
    assert "backtest and forecast source" not in qnext
