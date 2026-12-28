"""Prompts and stall notes name what is missing. They do not order the next step."""
from prophet_agent import prompts
from prophet_agent.runtime import goal


def test_the_planner_does_not_forbid_reading_a_playbook_early():
    text = prompts.current("planner").text
    assert "and not before" not in text
    assert "analyst_skill" in text
    assert "forecast_procedure" in text


def test_the_evaluator_names_what_is_missing_without_ordering_the_next_step():
    text = prompts.current("evaluator").text
    assert "next step" not in text
    assert "what is missing" in text or "what matters most" in text


def test_pivot_and_continue_notes_do_not_order_finish():
    assert "Then finish" not in goal.LEAD_PIVOT_NOTE
    assert "then finish" not in goal.SUB_CONTINUE_NOTE
    assert "finish" in goal.LEAD_PIVOT_NOTE.lower()
    assert "finish" in goal.SUB_CONTINUE_NOTE.lower()


def test_the_reader_review_note_does_not_order_finish():
    assert "Then finish" not in goal.REVIEW_NOTE
    assert "finish" in goal.REVIEW_NOTE.lower()


def test_the_planner_does_not_order_which_hypothesis_to_follow_first():
    text = prompts.current("planner").text
    assert "follow the ones that matter most first" not in text
    assert "hypotheses" in text


def test_the_planner_does_not_require_loading_a_contract_before_the_first_call():
    text = " ".join(prompts.current("planner").text.split())
    assert "before the first call" not in text
    assert "load_tools" in text


def test_the_sub_agent_pivot_does_not_order_the_next_search_or_finish():
    assert "Then either" not in goal.SUB_PIVOT_NOTE
    assert "finish now" not in goal.SUB_PIVOT_NOTE
    assert "Do not send it again" not in goal.SUB_PIVOT_NOTE
    assert "read_observation" in goal.SUB_PIVOT_NOTE
    assert "finish" in goal.SUB_PIVOT_NOTE.lower()


def test_the_compactor_records_where_work_stopped_without_ordering_a_next_step():
    text = prompts.current("compactor").text
    assert "single next step" not in text
    assert "NEXT:" in text
    assert "where the work stopped" in text


def test_the_lead_pivot_does_not_order_a_change_of_strategy():
    assert "Change strategy" not in goal.LEAD_PIVOT_NOTE
    assert "do not repeat it" not in goal.LEAD_PIVOT_NOTE
    assert "exhausted" in goal.LEAD_PIVOT_NOTE
    assert "finish" in goal.LEAD_PIVOT_NOTE.lower()


def test_failure_streak_notes_name_the_failures_without_ordering_the_next_move():
    from prophet_agent.runtime.goal import GoalConfig, _budget_note
    refused = [{"kind": "ask_user", "error": "invalid questions: options are near-duplicates"}] * 2
    qnote = _budget_note(3, GoalConfig(max_iterations=20), refused)
    assert "questions were refused" in qnote
    assert "Do not send that question again" not in qnote
    mixed = [{"kind": "tool", "error": "KeyError: 'outlier_pct'"},
             {"kind": "tool", "error": "TypeError: list indices must be integers or slices, not str"}]
    tnote = _budget_note(2, GoalConfig(max_iterations=12), mixed)
    assert "calls failed" in tnote
    assert "Do not repeat them" not in tnote
    assert "change the arguments or the approach" not in tnote
    same = [{"kind": "tool", "tool": "sandbox_python", "args": {"code": "x"},
             "result": {"ok": False, "stderr_tail": "TypeError: list indices must be integers or slices, not str"}}] * 2
    pnote = _budget_note(2, GoalConfig(max_iterations=12), same)
    assert "print(type(x))" in pnote
    assert "Stop writing the large step again" not in pnote


def test_the_last_turn_note_does_not_order_finish():
    assert "Finish with" not in goal.LAST_TURN_NOTE
    assert "last turn" in goal.LAST_TURN_NOTE
    assert "driver_map" in goal.LAST_TURN_NOTE
    assert "finish" in goal.LAST_TURN_NOTE.lower()


def test_the_last_turn_note_does_not_order_against_repeating():
    assert "Do not repeat" not in goal.LAST_TURN_NOTE
    assert "same step" in goal.LAST_TURN_NOTE


def test_the_planner_does_not_require_the_catalogue_before_a_web_search():
    text = " ".join(prompts.current("planner").text.split())
    assert "before searching the web" not in text
    assert "search_open_data" in text


def test_a_repeated_failed_fetch_names_the_fact_without_ordering_another_page(monkeypatch):
    import pytest
    from prophet_agent.research import archive
    from prophet_agent.tools import refuse_walled_hosts
    monkeypatch.setattr(archive, "snapshot", lambda url: None)
    guarded = refuse_walled_hosts(lambda args, key: {"ok": False, "note": "HTTP 503"})
    guarded({"url": "https://www.cbo.gov/y"}, "k1")
    guarded({"url": "https://www.cbo.gov/y"}, "k2")
    with pytest.raises(ValueError, match="already answered HTTP 503") as err:
        guarded({"url": "https://www.cbo.gov/y"}, "k3")
    assert "Choose another" not in str(err.value)
    assert "do not fetch it again" in str(err.value)


def test_a_blocked_site_help_names_the_gap_without_ordering_another_site_or_finish():
    from prophet_agent.runtime.goal import _dead_page_help
    alone = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.cbo.gov/publication/60870"},
             "error": "this address already answered HTTP 403 in this mission; do not fetch it again."}
    _dead_page_help(alone, [])
    assert "refuses automated reads" in alone["error"]
    assert "take the figure from" not in alone["error"]
    assert "or finish" not in alone["error"]


def test_a_missing_open_data_series_names_the_catalogue_without_ordering_another_source():
    from prophet_agent.tools.opendata_tools import _next_after_failure
    text = _next_after_failure("unknown_source", {})
    assert "search_open_data" in text
    assert "choose another source" not in text
    fred = _next_after_failure("fred", {"id": "NOTASERIES"})
    assert "has no series" in fred
    assert "find the code" not in fred
    assert "search_open_data" in fred
    abs_hint = _next_after_failure("abs_sdmx", {"flow": "LF"})
    assert "search_open_data" in abs_hint
    assert "Do not write the key yourself" not in abs_hint
    sdmx = _next_after_failure("oecd_sdmx", {})
    assert "search_open_data" in sdmx
    assert "Find the series" not in sdmx
    wb = _next_after_failure("world_bank", {})
    assert "search_open_data" in wb
    assert "Find the indicator" not in wb


def test_the_budget_note_leaves_finish_on_offer_without_ordering_it():
    from prophet_agent.runtime.goal import GoalConfig, _budget_note
    note = _budget_note(8, GoalConfig(max_iterations=10), [])
    assert "Stop exploring" not in note
    assert "Finish with" not in note
    assert "steps left" in note
    assert "finish" in note.lower()


def test_the_planner_does_not_order_a_change_of_approach_or_finish():
    text = " ".join(prompts.current("planner").text.split())
    assert "change the approach" not in text
    assert "weigh them and finish" not in text
    assert "stop exploring and finish" not in text
    assert "smallest step" in text
    assert "finish" in text.lower()


def test_the_dbnomics_source_title_does_not_order_a_code_lookup():
    from prophet_agent.opendata.sources import get
    title = get("dbnomics").title
    assert "search_open_data" in title
    assert "Find the codes" not in title


def test_the_sub_agent_continue_note_does_not_order_against_repeating_a_call():
    assert "do not repeat a call" not in goal.SUB_CONTINUE_NOTE
    assert "earlier" in goal.SUB_CONTINUE_NOTE.lower() or "steps" in goal.SUB_CONTINUE_NOTE
    assert "finish" in goal.SUB_CONTINUE_NOTE.lower()


def test_the_finish_refused_note_names_the_reason_without_ordering_a_tool_call():
    assert "Close that reason" not in goal.FINISH_REFUSED_NOTE
    assert "tool call it names" not in goal.FINISH_REFUSED_NOTE
    assert "refused" in goal.FINISH_REFUSED_NOTE
    assert "finish" in goal.FINISH_REFUSED_NOTE.lower()
