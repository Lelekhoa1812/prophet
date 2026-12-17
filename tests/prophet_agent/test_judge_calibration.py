"""Judge calibration (O1): case selection, the blind files and the agreement score. Fixtures only; no model is called."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("judge_calibration", ROOT / "scripts" / "judge_calibration.py")
jc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jc)


def _case(i, verdict):
    return {"id": f"run/K{i}", "goal": f"goal {i}", "done_when": ["x"], "answer": f"answer {i} with verdict word",
            "judge": {"verdict": verdict, "reason": f"secret reason {i}"}}


def _write(tmp: Path, cases):
    p = tmp / "cases.json"
    p.write_text(json.dumps({"seed": 1, "cases": cases}), encoding="utf-8")
    return p


def test_select_takes_every_not_met_case_and_a_seeded_met_sample():
    cases = [_case(i, "met") for i in range(20)] + [_case(100 + i, "not_met") for i in range(3)]
    a = jc.select(cases, 5, seed=3)
    assert [c["judge"]["verdict"] for c in a].count("not_met") == 3
    assert [c["judge"]["verdict"] for c in a].count("met") == 5
    assert [c["id"] for c in jc.select(cases, 5, seed=3)] == [c["id"] for c in a]


def test_select_skips_cases_that_already_have_labels():
    cases = [_case(1, "met"), _case(2, "not_met"), _case(3, "not_met")]
    chosen = jc.select(cases, 5, seed=1, exclude={"run/K2"})
    assert "run/K2" not in [c["id"] for c in chosen]
    assert sorted(c["id"] for c in chosen) == ["run/K1", "run/K3"]


def test_blind_files_hold_the_goal_criteria_and_answer_but_never_the_judge_verdict(tmp_path):
    chosen = [_case(1, "met"), _case(2, "not_met")]
    jc.write_blind(chosen, tmp_path)
    for f in sorted((tmp_path / "blind").glob("*.md")):
        text = f.read_text(encoding="utf-8")
        assert "secret reason" not in text
        assert "## Goal" in text and "## Completion criteria" in text and "## Delivered answer" in text
    assert jc.blind_name("run/K1") == "run__K1.md"
    assert "answer 1" in (tmp_path / "blind" / "run__K1.md").read_text(encoding="utf-8")


def test_score_counts_agreement_and_leaves_cannot_judge_out_of_the_rate(tmp_path, monkeypatch):
    monkeypatch.setattr(jc, "collect", lambda *a, **k: [_case(1, "met"), _case(2, "met"), _case(3, "not_met"), _case(4, "not_met")])
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"labels": {
        "run/K1": {"label": "met", "reason": "r"},            # agree
        "run/K2": {"label": "not_met", "reason": "r"},        # disagree
        "run/K3": {"label": "not_met", "reason": "r"},        # agree
        "run/K4": {"label": "cannot_judge", "reason": "r"},   # counted, not scored
    }}), encoding="utf-8")
    out = jc.score(labels)
    assert out["scored"] == 3 and out["agree"] == 2 and out["disagree"] == 1 and out["cannot_judge"] == 1
    assert out["agreement"] == pytest.approx(2 / 3)
    assert out["confusion"]["judge met / label not_met"] == 1


def test_score_refuses_an_invalid_label_and_lists_a_case_with_no_lead_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(jc, "collect", lambda *a, **k: [_case(1, "met"), _case(2, "not_met")])
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"labels": {"run/K1": {"label": "maybe", "reason": "r"}}}), encoding="utf-8")
    with pytest.raises(SystemExit):
        jc.score(labels)
    labels.write_text(json.dumps({"labels": {"run/K1": {"label": "met", "reason": "r"},
                                             "run/GONE": {"label": "met", "reason": "r"}}}), encoding="utf-8")
    out = jc.score(labels)
    assert out["scored"] == 1 and out["not_in_corpus_now"] == ["run/GONE"]


def test_collect_pairs_the_last_evaluator_verdict_with_the_delivered_answer(tmp_path):
    import gzip
    doc = {"run": "20261201-000000", "key": "GOLD", "mission": {
        "goal": "g", "answer": {"answer": "delivered text"},
        "steps": [{"idx": 1, "name": "contracts", "output": {"brief": {"done_when": ["d"]}}},
                  {"idx": 5, "name": "eval:d1:1", "output": {"verdict": "not_met", "reason": "early"}},
                  {"idx": 7, "name": "eval:d1.a2:3", "output": {"verdict": "not_met", "reason": "a sub-agent lane"}},
                  {"idx": 9, "name": "eval2:d1:2", "output": {"verdict": "met", "reason": "last"}}]}}
    folder = tmp_path / "20261201-000000"
    folder.mkdir()
    with gzip.open(folder / "GOLD.json.gz", "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(doc))
    cases = jc.collect(tmp_path)
    assert len(cases) == 1
    assert cases[0]["judge"] == {"verdict": "met", "reason": "last"}
    assert cases[0]["answer"] == "delivered text" and cases[0]["done_when"] == ["d"]
