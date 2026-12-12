"""The evaluator is given the checks that passed as settled facts (evaluator.v16; architecture review story S-eval-1).

Round 20261212-174739 (AURATE): the evaluator refused "1.71% to 7.63%" for the pack's 1.7119 and 7.6259 although the figure
check and answer_ranges_match_pack had passed on that very draft, and v15 already said rounding matches. These tests pin what
the settled block holds, that it is given only from v16, and that a failed check is never listed as settled.
"""
from __future__ import annotations

from prophet_agent import prompts
from prophet_agent.runtime import contracts, goal, prediction_quality


def test_v16_exists_and_reads_the_settled_facts():
    assert prompts.load("evaluator.v16").text.endswith("whether the person can follow it.")
    assert goal.evaluator_reads_settled("evaluator.v16")
    assert not goal.evaluator_reads_settled("evaluator.v15")


def _stub(monkeypatch, checks):
    monkeypatch.setattr(prediction_quality, "prediction_checks", lambda h, g, a: checks)
    monkeypatch.setattr(contracts, "check_answer", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "check_evidence", lambda *a, **k: [])
    monkeypatch.setattr(goal, "_code_sections", lambda h, g: [])


def test_passed_blocking_checks_and_the_figure_check_are_settled(monkeypatch):
    _stub(monkeypatch, [contracts._check("answer_ranges_match_pack", True, "every range in the answer is one the pack holds"),
                        contracts._check("deliverable_kinds", True, "all five kinds", "warn")])
    history = [{"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"last": 4.83}}]
    out = goal.settled_facts("The rate ends at 4.83%.", history, "", None)
    assert out.startswith(goal.SETTLED_HEADER)
    assert "- figures: every figure" in out
    assert "- answer_ranges_match_pack: every range in the answer is one the pack holds" in out
    assert "deliverable_kinds" not in out                      # a warn-level check settles nothing


def test_a_check_that_failed_anywhere_is_not_settled(monkeypatch):
    _stub(monkeypatch, [contracts._check("deliverable_exists", True, "a.png is in the run folder"),
                        contracts._check("deliverable_exists", False, "b.png is missing from the run folder")])
    out = goal.settled_facts("No figures here.", [], "", None)
    assert "deliverable_exists" not in out


def test_an_unsupported_figure_is_not_settled(monkeypatch):
    _stub(monkeypatch, [])
    assert goal.settled_facts("The rate ends at 9.99%.", [], "", None) == ""


def test_a_check_that_raises_settles_nothing(monkeypatch):
    _stub(monkeypatch, [])

    def boom(*a, **k):
        raise ValueError("x")

    monkeypatch.setattr(contracts, "check_answer", boom)
    assert "check_answer" not in goal.settled_facts("No figures here.", [], "", None)


def test_v16_is_current_after_the_reviewed_replay():
    # Released by the owner on 2026-12-12 after the replay over 33 kept finishes (Mission 18 log).
    assert prompts.CURRENT["evaluator"] == "evaluator.v16"
    assert goal.evaluator_reads_settled()
