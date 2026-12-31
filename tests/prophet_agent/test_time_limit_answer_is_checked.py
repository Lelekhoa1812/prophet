"""An answer written at the time limit, or on "answer now", is checked like a finished one (31 December 2026).

Motivation: a live run ended at the 90-minute limit. Its answer had no figure removal, claim checks or second verdict, and the
gap it stated described the draft the evaluator had read.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

GOAL = "list three facts about the RBA"
NO = {"verdict": "not_met", "reason": "the second source is not checked"}
CLEAN = "## Findings\nThe RBA sets the cash rate. It meets often. It targets inflation."


class Writer:
    def __init__(self, evals, first=CLEAN):
        self.evals, self.first, self.written, self.judged = list(evals), first, [], []

    def decide(self, messages, schema, name):
        if name == "plan":
            return {"action": "finish", "rationale": "done"}
        if name == "claim_check":
            return {"claims": [], "findings": []}
        self.judged.append(messages[-1]["content"])
        return self.evals.pop(0)

    def write(self, messages):
        self.written.append(messages[-1]["content"])
        return CLEAN if "do not appear in the evidence" in messages[-1]["content"] else self.first


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "limit.sqlite")
    yield s
    s.close()


def _run(store, brain):
    tools = {"a": Tool("a", lambda args, key: {"ok": True}, idempotent=True)}
    mid = store.create_mission(GOAL, {})
    cfg = replace(GoalConfig(max_iterations=6), finish_now=True)
    out = Runtime(store).run(mid, goal_program(GOAL, tools, brain, cfg))
    assert out["status"] != "failed", out
    return out["result"]


def test_the_text_written_at_the_limit_is_judged(store):
    brain = Writer([NO, {"verdict": "not_met", "reason": "only two facts are given"}])
    result = _run(store, brain)
    assert result["status"] == "partial" and result["reason"] == "only two facts are given", result
    assert "Written answer to judge:\n## Findings" in brain.judged[-1]


# The owner's 90-minute choice: an answer written early is partial. Passing the checks does not make it "verified".
def test_a_passing_text_is_still_partial_and_says_why(store):
    result = _run(store, Writer([NO, {"verdict": "met", "reason": "three facts"}]))
    assert result["status"] == "partial" and "passed its checks" in result["reason"], result


def test_figures_no_call_printed_are_taken_out(store):
    brain = Writer([NO, {"verdict": "met", "reason": "ok"}], first=CLEAN + " Inflation was 7.77% last quarter.")
    result = _run(store, brain)
    assert "7.77" not in result["answer"], result["answer"]


def test_a_time_budget_that_ends_during_the_checks_keeps_the_written_answer(store, monkeypatch):
    from prophet_agent.runtime import goal as g
    from prophet_agent.runtime.runner import BudgetExceeded

    def over(*args, **kwargs):
        raise BudgetExceeded("max_seconds")

    monkeypatch.setattr(g, "_checked_rewrite", over)
    result = _run(store, Writer([NO]))
    assert result["status"] == "partial" and "It targets inflation." in result["answer"], result


# Live run of 31 December (owner: note under the answer): a whole backtest was made up and the console showed no mark.
class Stubborn(Writer):
    def write(self, messages):
        self.written.append(messages[-1]["content"])
        return self.first                               # keeps the invented figures however it is told


def test_figures_no_tool_printed_are_listed_under_the_answer(store):
    brain = Stubborn([NO, {"verdict": "not_met", "reason": "unsupported"}], first=CLEAN + " The backtest MAE was 0.018.")
    result = _run(store, brain)
    assert "were not printed by any tool in this run" in result["answer"] and result["answer"].rstrip().endswith("0.018."), result


def test_an_answer_with_no_such_figures_has_no_note(store):
    result = _run(store, Writer([NO, {"verdict": "not_met", "reason": "only two facts"}]))
    assert "were not printed" not in result["answer"], result["answer"]
