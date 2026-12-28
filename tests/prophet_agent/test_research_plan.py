"""The research plan replaces keyword-matched quotas (owner decision, 2026-12-22): the model names the factors, code carries them."""
from __future__ import annotations

import jsonschema
import pytest

from prophet_agent.research import driver_families as dfam
from prophet_agent.runtime import goal as g, research_plan as rp
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

GOAL = "How would a four-day school week change regional housing demand?"
PLAN = {"question_type": "consequences", "decision": "whether to pilot it", "outside_research": True,
        "factors": [{"name": "childcare cost", "lens": "social", "order": "second_order",
                     "mechanism": "a free weekday moves care costs to parents", "look_for": "pilot evaluations"}],
        "set_aside": [{"name": "mortgage rates", "why": "the same in both cases"}],
        "catalogue": "none", "place": "Australia"}
CURRENT = {**PLAN, "measured": {"what": "housing demand", "a_number": False, "where": ""}}


@pytest.fixture(autouse=True)
def _forget():
    yield
    dfam.choose("", None, "")


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "plan.sqlite")
    yield s
    s.close()


class Brain:
    def __init__(self, plan=PLAN):
        self.plan, self.asked, self.seen = plan, [], {}

    def decide(self, messages, schema, name):
        self.asked.append(name)
        self.seen.setdefault(name, []).append(messages[-1]["content"])
        if name == "research_plan":
            if isinstance(self.plan, Exception):
                raise self.plan
            return self.plan
        if name == "eval":
            return {"verdict": "met", "reason": "enough", "answer": "ok"}
        return {"action": "finish", "rationale": "done"}


def _run(store, brain, mid=None, **cfg):
    mid = mid or store.create_mission(GOAL, {"max_tool_calls": 20})
    tool = Tool("web_research", lambda args, key: {"ok": True}, idempotent=True)
    program = goal_program(GOAL, {"web_research": tool}, brain, GoalConfig(max_iterations=6, research_plan=True, **cfg))
    return mid, Runtime(store, owner="r1").run(mid, program)


def test_the_plan_is_valid_and_holds_no_quota():
    jsonschema.validate(CURRENT, rp.SCHEMA)
    assert "minimum" not in str(rp.SCHEMA).lower() and "minItems" not in str(rp.SCHEMA)


SHARE = {**PLAN, "question_type": "forecast", "measured": {"what": "Electric share of new car sales, Australia, %",
                                                              "a_number": True, "where": "monthly sales reports"}}


def test_a_number_with_a_history_is_looked_up_before_the_forces(store):
    from prophet_agent.runtime import contracts
    jsonschema.validate(SHARE, rp.SCHEMA)
    brain = Brain(SHARE)
    _run(store, brain)
    assert "Being forecast: Electric share of new car sales" in brain.seen["plan"][0]
    assert "from memory: monthly sales reports; it may have moved, ended or been replaced" in brain.seen["plan"][0]
    items = contracts.progress([], external=True, measured=rp.measured(SHARE))
    assert items[0]["item"].startswith("look up where this stands now") and items[0]["status"] == "todo"
    assert not items[0].get("next")
    assert not any(it["status"] == "todo" for it in items[1:]), "whether a full series is needed is the lead's judgement"
    back = [{"kind": "subagent", "agent_id": "a1", "status": "partial", "answer": "0.7% in 2020, 9.5% in 2024, 25.7% in November"}]
    after = contracts.progress(back, external=True, measured=rp.measured(SHARE))
    assert not any(it["status"] == "todo" for it in after), "seven searches for a monthly series, 2026-12-23"


def test_a_contest_or_a_set_of_effects_is_not_told_to_save_a_series():
    from prophet_agent.runtime import contracts
    contest = {**SHARE, "measured": {**SHARE["measured"], "a_number": False}}
    assert rp.measured(contest) == "" and rp.measured({**SHARE, "question_type": "explain"}) != "", \
        "a number with a published history is looked up for any question type (deep research, 2026-12-23)"
    assert not any(it["status"] == "todo" for it in contracts.progress([], external=True, measured=rp.measured(contest)))


def test_a_plan_stored_before_the_field_reads_as_before():
    assert rp.clean(PLAN) == PLAN and rp.measured(PLAN) == "" and "Being forecast" not in rp.block(PLAN)


def test_the_planner_and_the_evaluator_read_the_plan(store):
    brain = Brain()
    _run(store, brain)
    assert brain.asked[0] == "research_plan" and brain.asked.count("research_plan") == 1
    assert "childcare cost" in brain.seen["plan"][0] and "mortgage rates" in brain.seen["plan"][0]
    assert "childcare cost" in brain.seen["eval"][0]


def test_a_resumed_mission_reads_the_stored_plan(store):
    mid, _ = _run(store, Brain())
    again = Brain()
    _run(store, again, mid)
    assert "research_plan" not in again.asked


def test_the_plan_not_the_keywords_decides_the_catalogue(store):
    assert dfam.detect(GOAL) == "housing", "the keyword match reads this as a house price forecast"
    _run(store, Brain())
    assert dfam.detect(GOAL) == "general" and dfam.place_of(GOAL) == "Australia"
    assert dfam.detect("Forecast the gold price") == "precious_metal", "another goal is untouched"


def test_a_failed_plan_call_does_not_stop_the_mission(store):
    _, out = _run(store, Brain(RuntimeError("provider down")))
    assert out["result"]["status"] == "met"


def test_the_harness_starts_no_coverage_lanes():
    for name in ("_dimension_step", "_sizing_step"):
        assert not hasattr(g, name), name
    history = [{"kind": "tool", "tool": "inspect_data", "result": {"ok": True}, "args": {}}] * 12
    tools = {n: Tool(n, lambda a, k: {}, idempotent=True) for n in ("web_research", "driver_map", "sandbox_python")}
    step = g._harness_plan("Forecast the gold price for the next 12 months", history, tools)
    assert not (step and step.get("action") in ("delegate", "lanes")), step
