"""Panel round 20261207-022637 (AURATE, mission 62444e22): the answer said the level shifts were "kept as genuine policy moves" with no
research source id or test, and the mission ended partial with blocked_by_check beside a stall. The finished-answer and gap-answer
paths take such a cause out; the stalled path stopped after one composer rewrite. It now makes the same fixes."""
import pytest

from prophet_agent.runtime import grounding
from prophet_agent.runtime.goal import goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

CAUSE = "The scan flagged two level shifts (2008-10 and 2022-05); both were kept as genuine policy moves."
CLEAN = "The scan flagged two level shifts (2008-10 and 2022-05); both were kept (cause not established)."


class Brain:
    def __init__(self, plans, evals, writes):
        self.plans, self.evals, self.writes = list(plans), list(evals), list(writes)

    def decide(self, messages, schema, name):
        return (self.plans if name == "plan" else self.evals).pop(0)

    def write(self, messages):
        return self.writes.pop(0)


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "goal.sqlite")
    yield s
    s.close()


@pytest.mark.usefixtures("old_stop_gate")
def test_a_stalled_answer_is_not_reworded_by_code_for_an_uncited_cause(store):
    """Whether a cause is supported is the judge's to weigh, from a note (owner decision, 2026-12-22). Code used to rewrite the
    sentence by pattern."""
    plans = [{"action": "call_tool", "tool": "a", "args": {}, "rationale": "gather"}] * 3
    evals = [{"verdict": "not_met", "reason": "stuck", "answer": CAUSE}]
    brain = Brain(plans, evals, writes=[CAUSE, CAUSE])      # the composer's rewrite keeps the cause
    program = goal_program("rate", {"a": Tool("a", lambda args, key: {"north": 42}, idempotent=True)}, brain)
    mid = store.create_mission("forecast", {})
    out = Runtime(store, owner="r1").run(mid, program)["result"]
    assert out["status"] == "partial" and "repeating" in out["reason"]
    assert "genuine policy moves" in out["answer"] and "cause not established" not in out["answer"]
    assert not out.get("contract_failures"), out.get("reason")


def test_the_phrase_the_round_stored_is_one_the_fix_removes():
    assert grounding.uncited_causes(CAUSE) and grounding.drop_uncited_causes(CAUSE) == CLEAN
