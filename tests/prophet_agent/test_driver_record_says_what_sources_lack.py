"""Recording a driver says which figures its cited source does not print (owner, 31 December 2026). Nothing is refused.

Motivation: 29% of sized driver rows on saved runs named a figure their cited source lacks, mostly a figure some other call
printed, and the model was never told, so the table could only mark it afterwards. A fact at record time; no step is ordered.
"""
from __future__ import annotations

from prophet_agent.runtime import driver_quality as dq
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from tests.prophet_agent.test_research_plan import GOAL, Brain, store  # noqa: F401

TEXT = "FRED FEDFUNDS monthly average: 3.88 per cent in November 2026"
FETCH = {"kind": "tool", "tool": "web_research", "step": 1, "args": {}, "result": {"text": TEXT}}
EVIDENCE = "FRED FEDFUNDS monthly average"


def _args(*sizes, action="record", evidence=EVIDENCE):
    return {"action": action, "target": "cash rate", "findings": [
        {"family": f"monetary_{i}", "signal": "policy rate " + "abc"[i], "kind": "researched", "direction": "down",
         "effect": "lowers rates", "evidence": evidence, "magnitude": m} for i, m in enumerate(sizes)]}


def test_a_figure_the_cited_source_lacks_is_named_with_the_source():
    note = dq.citation_note(_args("4.33%", "3.88%"), [FETCH], GOAL)
    assert "monetary_0" in note and "4.33%" in note and EVIDENCE in note, note
    assert "monetary_1" not in note


def test_nothing_is_said_when_every_figure_is_printed_or_the_source_is_unknown():
    assert dq.citation_note(_args("3.88%"), [FETCH], GOAL) is None
    assert dq.citation_note(_args("4.33%", evidence="a briefing nobody read"), [FETCH], GOAL) is None
    assert dq.citation_note(_args("4.33%", action="plan"), [FETCH], GOAL) is None
    assert dq.citation_note({"action": "record", "findings": "not a list"}, [FETCH], GOAL) is None


def test_it_states_facts_only():
    note = dq.citation_note(_args("4.33%"), [FETCH], GOAL).lower()
    assert not any(word in note for word in ("must", "please", "now call", "you should")), note


class Recorder(Brain):
    def __init__(self):
        super().__init__()
        self.plans: list[str] = []

    def decide(self, messages, schema, name):
        if name != "plan":
            return super().decide(messages, schema, name)
        self.plans.append(" ".join(str(m.get("content") or "") for m in messages))
        if len(self.plans) == 1:
            return {"action": "call_tool", "tool": "web_research", "args": {}, "rationale": "read"}
        if len(self.plans) == 2:
            return {"action": "call_tool", "tool": "driver_map", "args": _args("4.33%"), "rationale": "record"}
        return {"action": "finish", "answer": "done", "rationale": "enough"}


def test_the_next_decision_reads_it(store):
    brain = Recorder()
    tools = {"web_research": Tool("web_research", lambda a, k: {"text": TEXT}, idempotent=True),
             "driver_map": Tool("driver_map", lambda a, k: {"coverage": {}}, idempotent=True)}
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    Runtime(store, owner="r1").run(mid, goal_program(GOAL, tools, brain, GoalConfig(max_iterations=6, research_plan=True)))
    assert len(brain.plans) >= 3 and "does not print" in brain.plans[2], brain.plans[-1][-1500:]


def test_a_long_note_keeps_its_last_sentence(monkeypatch):
    monkeypatch.setattr(dq, "_CITATION_CHARS", 310)
    note = dq.citation_note(_args(*["4.33%"] * 3), [FETCH], GOAL)
    assert len(note) <= 310 and note.endswith("replaces the earlier one.") and "more findings" in note, note
