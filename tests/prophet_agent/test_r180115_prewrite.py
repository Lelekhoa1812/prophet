"""Round 20261211-180115 (AURATE e699818c): a pre-written answer with figures no call printed is rewritten once before it is judged.

Five pre-written answers in a row held "Energy index 112.3, Metals 118.5", which no call printed. Each pre-write started from the
same draft knowing nothing of the evaluator's refusal, so the mission stalled partial.
"""
from __future__ import annotations

from prophet_agent.runtime import goal


class _Store:
    def tool_results(self, mission_id, tool):
        return []


class _Ctx:
    lane = "worker"
    mission_id = "m1"

    def __init__(self):
        self.steps: list[str] = []
        self.store = _Store()

    def step(self, name, fn):
        self.steps.append(name)
        return fn(self)


class _Brain:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    def write(self, messages):
        self.seen.append(messages)
        return self.replies.pop(0)


HISTORY = [{"kind": "tool", "tool": "download_web_data", "args": {},
            "result": {"rows": 436, "last": {"date": "2026-11-30", "value": 3.85}}}]
GOAL = "Forecast Australia's cash rate target."


def test_an_unsupported_figure_is_rewritten_once_and_the_rewrite_is_used():
    ctx = _Ctx()
    brain = _Brain(["The cash rate stands at 3.85. Energy index 112.3, Metals 118.5.",
                    "The cash rate stands at 3.85. Commodity prices were read but not printed."])
    out = goal._prewrite(ctx, brain, "d0", 3, GOAL, HISTORY, goal.Memo(), "", "draft text", "2026-12-11")
    assert out == "The cash rate stands at 3.85. Commodity prices were read but not printed."
    assert ctx.steps == ["precompose:d0:3", "precomposefix:d0:3"]
    told = brain.seen[1][-1]["content"]
    assert "112.3" in told and "118.5" in told and "Energy index 112.3" in told   # the composer rewrites its own text


def test_a_supported_answer_is_not_rewritten():
    ctx = _Ctx()
    brain = _Brain(["The cash rate stands at 3.85."])
    out = goal._prewrite(ctx, brain, "d0", 1, GOAL, HISTORY, goal.Memo(), "", "draft text", "2026-12-11")
    assert out == "The cash rate stands at 3.85." and ctx.steps == ["precompose:d0:1"]


def test_an_empty_rewrite_keeps_the_first_answer_for_the_evaluator():
    ctx = _Ctx()
    brain = _Brain(["Energy index 112.3.", "  "])
    out = goal._prewrite(ctx, brain, "d0", 2, GOAL, HISTORY, goal.Memo(), "", "draft text", "2026-12-11")
    assert out == "Energy index 112.3."
