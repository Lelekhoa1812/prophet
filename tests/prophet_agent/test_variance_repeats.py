"""The variance repeat scorer must never report zero verdicts silently (run 20261218-004445 did: the shared corpus already
held r1..r3 from an earlier run, so every mission was skipped as already kept)."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("variance_repeats_under_test", ROOT / "scripts" / "variance_repeats.py")
variance_repeats = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(variance_repeats)


def test_a_corpus_that_already_holds_the_round_name_is_refused(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "r1").mkdir(parents=True)
    (corpus / "r1" / "SPX.json.gz").write_bytes(b"stale")
    run_dir = tmp_path / "r1"
    run_dir.mkdir()

    with pytest.raises(SystemExit, match="already holds r1"):
        variance_repeats.verdicts(run_dir, corpus)


def test_a_fresh_corpus_scores_an_empty_round_without_error(tmp_path):
    run_dir = tmp_path / "r1"
    run_dir.mkdir()

    assert variance_repeats.verdicts(run_dir, tmp_path / "corpus") == {}


def test_a_round_name_held_by_another_round_does_not_block_the_repeat(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "r2").mkdir(parents=True)
    (corpus / "r2" / "SPX.json.gz").write_bytes(b"stale")
    run_dir = tmp_path / "r1"
    run_dir.mkdir()

    assert variance_repeats.verdicts(run_dir, corpus) == {}


def test_rescore_refuses_a_run_root_whose_corpus_is_already_filled(tmp_path):
    run_root = tmp_path / "run"
    for i in (1, 2, 3):
        (run_root / f"r{i}").mkdir(parents=True)
    (run_root / "corpus" / "r1").mkdir(parents=True)
    (run_root / "corpus" / "r1" / "EPL.json.gz").write_bytes(b"stale")

    with pytest.raises(SystemExit, match="already holds r1"):
        variance_repeats.rescore(run_root, ["EPL"], 3)


def test_rescore_reports_no_verdicts_for_empty_rounds(tmp_path):
    run_root = tmp_path / "run"
    for i in (1, 2, 3):
        (run_root / f"r{i}").mkdir(parents=True)

    summary, scored = variance_repeats.rescore(run_root, ["EPL"], 3)

    assert [len(r) for r in scored] == [0, 0, 0]
    assert summary["rescored"] is True
    assert summary["per_key"]["EPL"]["repeats_with_verdict"] == 0
