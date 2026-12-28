"""After a repeated identical result, the next planner step is asked of the next model in the chain.

Handoff 2026-12-28: fallback planners at temperature 0.2 resend the same action after a stall notice. Asking the next
model is the untried repair. The chain order itself is unchanged.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from prophet_agent.runtime.goal import NimBrain


class Client:
    chain = ("first", "second", "third")

    def __init__(self):
        self.seen: list[list[str]] = []

    def complete(self, models, messages, **kwargs):
        self.seen.append(list(models))
        return SimpleNamespace(text=json.dumps({"action": "finish", "rationale": "x"}))


def test_a_normal_plan_keeps_the_chain_order():
    client = Client()
    NimBrain(client, ["first", "second", "third"]).decide([], {}, "plan")
    assert client.seen == [["first", "second", "third"]]


def test_after_a_repeat_the_next_plan_starts_at_the_next_model():
    client = Client()
    brain = NimBrain(client, ["first", "second", "third"])
    brain.after_repeat = True
    brain.decide([], {}, "plan")
    assert client.seen == [["second", "third", "first"]]


def test_a_single_model_chain_is_unchanged_after_a_repeat():
    client = Client()
    brain = NimBrain(client, ["only"])
    brain.after_repeat = True
    brain.decide([], {}, "plan")
    assert client.seen == [["only"]]
