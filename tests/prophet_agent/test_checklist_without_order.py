"""The checklist is evidence of what the run holds. It does not name the next step."""
from prophet_agent.runtime import contracts
from prophet_agent.runtime.goal import GoalConfig, _idle_note, _short_calls_note


def test_the_rendered_checklist_does_not_mark_a_next_item(tmp_path):
    text = contracts.render_progress(contracts.progress([], run_root=tmp_path))
    assert "[ ]" in text and "Mission checklist" in text
    assert "<- next" not in text


def test_short_calls_name_open_items_without_ordering_them():
    items = [{"item": "inspect the data", "status": "done"},
             {"item": "compare with baselines (backtest_series)", "status": "todo"},
             {"item": "build the pack (forecast_report)", "status": "todo"}]
    calls = [{"kind": "tool", "tool": "sandbox_python"}] * 17
    note = _short_calls_note(GoalConfig(tool_budget=20), calls, items)
    assert "3 left" in note
    assert "backtest_series" in note and "forecast_report" in note
    assert "in order" not in note
    assert "one call each" not in note


def test_idle_note_does_not_name_the_next_item_or_order_finish():
    items = [{"item": "compare with baselines (backtest_series)", "status": "todo", "next": True}]
    idle = _idle_note(8, items)
    assert "next open item" not in idle
    done = _idle_note(20, [{"item": "scan", "status": "done"}])
    assert "Finish now" not in done
