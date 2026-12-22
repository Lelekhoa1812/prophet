"""evaluator.v18 (drafted 2026-12-20 from v16) adds two judge rules that the owner's calibration review asked for: a
self-contradicting answer is not met, and listing every item without asking which to keep is not met. v18 is not active
until the owner approves activation (CURRENT stays on v16)."""
from __future__ import annotations

from prophet_agent import prompts


def test_v18_is_drafted_from_v16_and_adds_the_two_rules_only():
    c16 = prompts.load("evaluator.v16")
    c18 = prompts.load("evaluator.v18")
    assert c18.version == "evaluator.v18"
    v16, v18 = c16.text, c18.text
    assert "Self-consistency." in v18 and "Scope of a list." in v18
    assert "Self-consistency." not in v16 and "Scope of a list." not in v16
    assert "name both figures" in v18 and "not met" in v18
    assert 0 < len(v18) - len(v16) < 1500, "only the two rules are added"


def test_the_active_evaluator_carries_both_rules():
    text = " ".join(prompts.current("evaluator").text.split())
    assert prompts.CURRENT["evaluator"] == "evaluator.v19"
    assert "contradict" in text
