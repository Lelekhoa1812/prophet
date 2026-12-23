"""Owner decision, 2026-12-22: only facts code can prove refuse a finish. Checks on wording, topic coverage or counts are notes
the evaluator reads and weighs.

Why: of 1,013 stored missions, 760 had a finish refused by a check after the evaluator had said met, mostly for coverage
quotas, and ten wording checks were shown to reject correct answers."""
from __future__ import annotations

from pathlib import Path

import pytest

from prophet_agent.runtime import contracts, goal as g, prediction_quality
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

RUNTIME = Path(contracts.__file__).parent
# answer_real_series left this list on 2026-12-23: the owner ruled it advice, because it blocked the honest caveat "Approximate
# figures for 2026 are preliminary". It is now in contracts.ADVISORY_CHECKS.
FACTS = ("forecast_finite", "deliverable_exists", "baseline_compared", "answer_ranges_match_pack",
         "answer_centre_matches_pack", "newest_level_used", "grain_matches_request", "answer_current_rate", "league_chances_match_sim",
         "release_figures_match_calendar", "risk_readings_match")


@pytest.mark.parametrize("name", ["health_repaired", "series_column_matches_goal", "market_stated", "answer_metric_named",
                                  "analysis_ledger", "scenario_depth", "market_probability_traced"])
def test_a_check_on_wording_coverage_or_counts_never_blocks(name):
    c = contracts._check(name, False, "missing")
    assert c["severity"] == "note" and not contracts.blocking([c])


@pytest.mark.parametrize("name", FACTS)
def test_a_check_code_can_prove_still_blocks(name):
    assert contracts.blocking([contracts._check(name, False, "wrong")]), name


def test_every_advisory_name_is_a_real_check():
    source = "".join((RUNTIME / f).read_text() for f in ("contracts.py", "prediction_quality.py", "driver_quality.py", "grounding.py"))
    start = source.index("ADVISORY_CHECKS = frozenset({")
    source = source[:start] + source[source.index("})", start):]      # the list itself does not count as a use
    unknown = {n for n in contracts.ADVISORY_CHECKS if f'"{n}"' not in source}
    assert not unknown, unknown
    assert not contracts.ADVISORY_CHECKS & set(FACTS)


def test_notes_reach_the_evaluator_as_advice_and_facts_stay_settled(monkeypatch):
    found = [contracts._check("signals_gathered", False, "no research on fiscal policy"),
             contracts._check("answer_ranges_match_pack", True, "the ranges match")]
    monkeypatch.setattr(prediction_quality, "prediction_checks", lambda *a, **k: found)
    monkeypatch.setattr(contracts, "check_answer", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "check_evidence", lambda *a, **k: [])
    settled, notes = g.judge_facts("the answer", [], "forecast gold", "2026-12-22")
    assert "answer_ranges_match_pack" in settled and "signals_gathered" not in settled
    text = g.advice_block(notes)
    assert "no research on fiscal policy" in text and "advice" in text.lower()
    assert g.advice_block([]) == ""


class Scripted:
    def __init__(self, plans, evals):
        self.plans, self.evals, self.eval_inputs = list(plans), list(evals), []

    def decide(self, messages, schema, name):
        if name == "claim_check":          # the checker (runtime/claim_check.py) has nothing to flag; its call must not use a queued reply
            return {"calculations": [], "claims": []}
        if name == "eval":
            self.eval_inputs.append(messages[-1]["content"])
        return (self.plans if name == "plan" else self.evals).pop(0)


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "advice.sqlite")
    yield s
    s.close()


def test_an_early_finish_goes_to_the_evaluator_with_the_open_items_named(store):
    goal = "forecast the daily sales for the next 30 days"
    tool = Tool("inspect_data", lambda args, key: {"ok": True, "columns": ["day", "sales"]}, idempotent=True)
    brain = Scripted([{"action": "finish", "rationale": "done"}], [{"verdict": "met", "reason": "enough", "answer": "ok"}])
    mid = store.create_mission(goal, {"max_tool_calls": 20})
    out = Runtime(store, owner="r1").run(mid, goal_program(goal, {"inspect_data": tool}, brain, GoalConfig(max_iterations=10)))
    assert not [h for h in out["result"]["evidence"] if h.get("kind") == "finish_refused"]
    assert "inspect the data" in brain.eval_inputs[0], "the evaluator is told what the checklist still shows as open"


class Writer(Scripted):
    def write(self, messages):
        return "Turnout and the preference flow decide it; the polls alone do not."


def test_an_answer_to_a_question_that_is_not_a_forecast_is_written_before_it_is_judged(store):
    """An election answer was judged on the lead's 400-character rationale and written afterwards, unread (2026-12-22)."""
    goal = "what would decide the next election"
    tool = Tool("web_search", lambda args, key: {"ok": True, "hits": [{"title": "Poll", "url": "https://x.test"}]}, idempotent=True)
    brain = Writer([{"action": "call_tool", "tool": "web_search", "args": {"query": "polls"}, "rationale": "look"},
                    {"action": "finish", "rationale": "done"}], [{"verdict": "met", "reason": "enough", "answer": ""}])
    mid = store.create_mission(goal, {"max_tool_calls": 20})
    out = Runtime(store, owner="r1").run(mid, goal_program(goal, {"web_search": tool}, brain, GoalConfig(max_iterations=10)))
    assert "Written answer to judge:\nTurnout and the preference flow" in brain.eval_inputs[0]
    assert out["result"]["status"] == "met" and out["result"]["answer"].startswith("Turnout")


def test_the_plan_is_shown_as_a_note_and_sets_no_requirement():
    from prophet_agent.runtime import research_plan
    text = research_plan.block({"question_type": "forecast", "factors": [], "complete_when": ["a monitoring dashboard"]})
    assert "nothing in it is a requirement" in text and "dashboard" not in text
    assert "complete_when" not in research_plan.SCHEMA["properties"]
    assert "accepted the answer apart from this" in g.ACCEPTED_NOTE
