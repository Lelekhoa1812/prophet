"""Gate on spread: a repeat summary is held to the committed baseline of the measured run. The summaries below are test
fixtures, not measurements; the committed baseline is the measured one (2026-12-15, see ARCHITECTURE_REVIEW_20261215.md section 8)."""
from __future__ import annotations

from prophet_agent import variance_gate as vg
from prophet_agent.variance_gate import pass_hat_k


def _entry(*runs):
    return {"blocking_per_repeat": [list(r) if r is not None else None for r in runs]}


def _baseline():
    return {"missions": {"A": {"runs": 3, "clean_runs": 3, "blocking_union": []},
                         "B": {"runs": 3, "clean_runs": 1, "blocking_union": ["x", "y"]}}}


def test_a_summary_at_the_baseline_passes():
    summary = {"per_key": {"A": _entry([], [], []), "B": _entry(["x"], [], ["y"])}}
    assert vg.compare(_baseline(), summary) == []


def test_fewer_clean_runs_than_the_baseline_fails():
    summary = {"per_key": {"A": _entry([], ["x"], []), "B": _entry(["x"], ["y"], ["x"])}}
    out = vg.compare(_baseline(), summary)
    assert any(line.startswith("A: 2 of 3 runs clean") for line in out)
    assert any(line.startswith("B: 0 of 3 runs clean") for line in out)


def test_a_new_blocking_check_fails_even_when_the_clean_count_holds():
    summary = {"per_key": {"A": _entry([], [], []), "B": _entry(["z"], [], [])}}
    assert vg.compare(_baseline(), summary) == ["B: new blocking check(s) not seen in the baseline: z"]


def test_too_few_repeats_or_a_missing_verdict_or_a_missing_mission_fails():
    summary = {"per_key": {"A": _entry([], []), "B": _entry(["x"], None, [])}}
    out = vg.compare(_baseline(), summary)
    assert "A: 2 repeats, the baseline needs 3" in out
    assert "B: a repeat has no verdict" in out
    assert vg.compare(_baseline(), {"per_key": {}}) == ["A: not in the summary", "B: not in the summary"]


def test_a_baseline_built_from_a_summary_accepts_that_summary():
    summary = {"run": "r", "check_set": "c", "repeats": 3,
               "per_key": {"A": {**_entry([], ["x"], []), "blocking_union": ["x"]}}}
    base = vg.baseline_from(summary)
    assert base["missions"]["A"] == {"runs": 3, "clean_runs": 2, "blocking_union": ["x"]}
    assert vg.compare(base, summary) == []


def test_the_committed_baseline_covers_the_four_active_missions():
    base = vg.load_baseline()
    assert sorted(base["missions"]) == ["AURATE", "EPL", "GOLD", "SPX"]
    assert base["repeats"] == 3 and all(m["runs"] == 3 for m in base["missions"].values())
    # Re-measured on 20261218-004445 under check set 0c636797235c (owner approval, 2026-12-18); the old 20261215 baseline
    # was under check set 71ec48a223ff, so its blocking names are not comparable with the current checks.
    assert base["measured_run"] == "20261218-004445" and base["check_set"] == "0c636797235c"
    assert {k: m["clean_runs"] for k, m in base["missions"].items()} == {"AURATE": 2, "EPL": 1, "GOLD": 3, "SPX": 2}


def test_pass_hat_k_is_the_chance_that_k_runs_drawn_from_these_are_all_clean():
    assert pass_hat_k(3, 3, 3) == 1.0          # every run clean: all three drawn are clean
    assert pass_hat_k(2, 3, 3) == 0.0          # only two clean: no draw of three is all clean
    assert abs(pass_hat_k(2, 3, 2) - 1 / 3) < 1e-12   # C(2,2) / C(3,2)
    assert abs(pass_hat_k(1, 3, 1) - 1 / 3) < 1e-12   # k=1 is the plain pass rate
    assert pass_hat_k(0, 3, 1) == 0.0


def test_pass_hat_k_refuses_a_k_with_no_draw():
    assert pass_hat_k(3, 3, 4) is None
    assert pass_hat_k(3, 3, 0) is None
