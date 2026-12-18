"""The live judge run (O1, evidence route): the history is cut before the verdict, the sample is balanced and seeded, and
the cap refuses an over-budget plan. Fixtures only; no model is called."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("judge_calibration", ROOT / "scripts" / "judge_calibration.py")
jc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jc)


def _steps():
    return [
        {"idx": 1, "name": "act:d0:1", "status": "done", "output": {"kind": "tool", "tool": "fetch", "result": {"ok": 1}}},
        {"idx": 2, "name": "eval:d0:1", "status": "done",
         "output": {"verdict": "not_met", "reason": "the first pass wanted more evidence"}},
        {"idx": 3, "name": "act:d0:2", "status": "done", "output": {"kind": "tool", "tool": "backtest", "result": {"mase": 5}}},
        {"idx": 4, "name": "eval:d0:2", "status": "done",
         "output": {"verdict": "met", "reason": "the final verdict under calibration"}},
    ]


def test_the_history_stops_before_the_last_verdict_and_leaves_out_evaluator_steps():
    hist = jc.history_before_verdict(_steps())
    assert [h["tool"] for h in hist] == ["fetch", "backtest"]
    assert all("verdict" not in h for h in hist)


def test_the_last_verdict_reason_is_not_in_the_judge_input():
    case = {"id": "x/Y", "goal": "forecast the rate", "done_when": ["a range"], "answer": "The rate is 4.1%.",
            "judge": {"verdict": "met", "reason": ""}}
    user = jc.evidence_messages(case, _steps())[1]["content"]
    assert "the final verdict under calibration" not in user
    assert "The rate is 4.1%." in user and "Written answer to judge:" in user


def test_the_sample_is_balanced_seeded_and_ten_cases():
    labels = {f"r/{i}": {"label": "met" if i % 2 else "not_met"} for i in range(30)}
    cases = {k: {} for k in labels}
    first = jc.evidence_sample(labels, cases)
    assert first == jc.evidence_sample(labels, cases)
    assert len(first) == jc.EVIDENCE_CASES
    assert sum(labels[k]["label"] == "met" for k in first) == 5


def test_a_label_that_runs_short_is_filled_from_the_rest():
    labels = {f"r/{i}": {"label": "not_met"} for i in range(12)}
    labels["r/met"] = {"label": "met"}
    picked = jc.evidence_sample(labels, {k: {} for k in labels})
    assert len(picked) == jc.EVIDENCE_CASES
    assert "r/met" in picked


def test_an_over_budget_evidence_plan_is_refused_before_any_call(monkeypatch, tmp_path):
    monkeypatch.setattr(jc, "EVIDENCE_TOKEN_CAP", 1)
    monkeypatch.setattr(jc, "evidence_plan", lambda labels_path: {
        "ids": ["a/b"], "cases": {}, "messages": {}, "model": jc.LIVE_MODEL, "calls": 1, "estimated_input_tokens": 5})
    with pytest.raises(SystemExit, match="over the approved cap"):
        jc.run_live(out=tmp_path, route="evidence")
    assert not any(tmp_path.iterdir())


def test_the_all_cases_route_refuses_a_plan_over_its_approved_cap(monkeypatch, tmp_path):
    assert jc.EVIDENCE_ALL_CASES == 60 and jc.EVIDENCE_ALL_TOKEN_CAP == 4_000_000
    monkeypatch.setattr(jc, "evidence_all_plan", lambda labels_path: {
        "ids": ["a/b"], "cases": {}, "messages": {}, "model": jc.LIVE_MODEL, "calls": 61, "estimated_input_tokens": 1})
    with pytest.raises(SystemExit, match="over the approved cap"):
        jc.run_live(out=tmp_path, route="evidence_all")
    assert not any(tmp_path.iterdir())
