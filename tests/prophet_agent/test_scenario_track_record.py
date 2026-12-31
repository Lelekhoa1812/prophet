"""Scenario probabilities of a delivered forecast are logged, then scored once the branch that happened is recorded.

Synthetic figures only. Every test writes under tmp_path, never under data/.
"""
import json

import pytest

from prophet_agent.runtime import track_record as tr


def _scenario_history(scenarios, base=None, dates=("2027-01-01", "2027-02-01")):
    full = {"pack": "d" * 32, "scenarios": [{"name": n, "probability": p, "gated": False} for n, p in scenarios],
            "base_case_probability": base, "forecast": {"point": [1.0, 2.0], "future_dates": list(dates)},
            "end": {"date": dates[-1], "median": 2.0, "q10": 1.5, "q90": 2.5}}
    table = [{"date": d, "median": 1.0, "q10": 0.5, "q90": 1.5} for d in dates]
    return [{"kind": "tool", "tool": "scenario_forecast", "args": {}, "result": {"table": table}, "full": full}]


def test_a_delivered_scenario_forecast_is_logged_with_its_branches_and_remainder(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    row = tr.record_scenarios(_scenario_history([("rate cut", 0.2), ("shock", 0.1)], base=0.7), "GOLD", "2026-12-01", path=path)
    assert row["target"] == "GOLD" and row["made_on"] == "2026-12-01" and row["horizon_end"] == "2027-02-01"
    assert row["scenarios"] == [{"name": "rate cut", "probability": 0.2}, {"name": "shock", "probability": 0.1}]
    assert row["base_case_probability"] == pytest.approx(0.7)
    assert row["outcome"] is None and row["resolved_on"] is None
    assert json.loads(path.read_text(encoding="utf-8").splitlines()[0])["id"] == row["id"]


def test_the_same_forecast_is_logged_once(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    h = _scenario_history([("rate cut", 0.2)], base=0.8)
    assert tr.record_scenarios(h, "GOLD", "2026-12-01", path=path) is not None
    assert tr.record_scenarios(h, "GOLD", "2026-12-01", path=path) is None
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_nothing_is_logged_without_a_scenario_forecast_or_for_an_errored_one(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    assert tr.record_scenarios([], "GOLD", "2026-12-01", path=path) is None
    errored = _scenario_history([("rate cut", 0.2)], base=0.8)
    errored[0]["error"] = "boom"
    assert tr.record_scenarios(errored, "GOLD", "2026-12-01", path=path) is None
    assert not path.exists()


def test_probabilities_above_one_in_total_are_refused(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    assert tr.record_scenarios(_scenario_history([("a", 0.7), ("b", 0.5)]), "GOLD", "2026-12-01", path=path) is None
    assert not path.exists()


def test_an_outcome_is_entered_by_id_for_one_branch(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    row = tr.record_scenarios(_scenario_history([("rate cut", 0.2), ("shock", 0.1)], base=0.7), "GOLD", "2026-12-01", path=path)
    done = tr.resolve(row["id"], "rate cut", path=path, today="2027-02-02")
    assert done["outcome"] == "rate cut" and done["resolved_on"] == "2027-02-02"
    assert tr.read_scenarios(path)[0]["outcome"] == "rate cut"


def test_the_base_case_can_be_the_outcome(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    row = tr.record_scenarios(_scenario_history([("shock", 0.1)], base=0.9), "GOLD", "2026-12-01", path=path)
    assert tr.resolve(row["id"], tr.BASE_CASE, path=path)["outcome"] == tr.BASE_CASE


def test_resolving_refuses_an_unknown_id_an_unknown_branch_and_a_second_outcome(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    row = tr.record_scenarios(_scenario_history([("shock", 0.1)], base=0.9), "GOLD", "2026-12-01", path=path)
    with pytest.raises(ValueError, match="no logged"):
        tr.resolve("nope", "shock", path=path)
    with pytest.raises(ValueError, match="not a branch"):
        tr.resolve(row["id"], "boom", path=path)
    tr.resolve(row["id"], "shock", path=path)
    with pytest.raises(ValueError, match="already"):
        tr.resolve(row["id"], tr.BASE_CASE, path=path)


def test_the_score_is_the_mean_multi_class_brier_with_the_uniform_guess_beside_it(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    a = tr.record_scenarios(_scenario_history([("up", 0.2), ("down", 0.1)], base=0.7), "GOLD", "2026-12-01", path=path)
    b = tr.record_scenarios(_scenario_history([("up", 0.3)], base=0.7, dates=("2027-03-01",)), "GOLD", "2026-12-02", path=path)
    tr.record_scenarios(_scenario_history([("up", 0.4)], base=0.6, dates=("2027-04-01",)), "GOLD", "2026-12-03", path=path)
    tr.resolve(a["id"], tr.BASE_CASE, path=path)    # Brier 0.04 + 0.01 + 0.09 = 0.14; uniform over 3 branches 2/3
    tr.resolve(b["id"], "up", path=path)            # Brier 0.49 + 0.49 = 0.98; uniform over 2 branches 1/2
    out = tr.score_scenarios(path=path)
    assert out["resolved"] == 2 and out["unresolved"] == 1
    assert out["brier"] == pytest.approx((0.14 + 0.98) / 2)
    assert out["uniform_brier"] == pytest.approx((2 / 3 + 1 / 2) / 2)


def test_the_score_with_nothing_resolved_says_so(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    assert tr.score_scenarios(path=path) == {"resolved": 0, "unresolved": 0, "brier": None, "uniform_brier": None}
    tr.record_scenarios(_scenario_history([("up", 0.2)], base=0.8), "GOLD", "2026-12-01", path=path)
    assert tr.score_scenarios(path=path) == {"resolved": 0, "unresolved": 1, "brier": None, "uniform_brier": None}


def test_record_mission_logs_the_scenarios_beside_the_track_record_file(tmp_path):
    """The one call site (goal.py) calls record_mission; the scenario log follows the same path, so tests stay out of data/."""
    path = tmp_path / "forecasts.jsonl"
    tr.record_mission(_scenario_history([("up", 0.2)], base=0.8), mission_id="m1", today="2026-12-01", target="GOLD",
                      path=path, datasets_root=tmp_path)
    logged = tr.read_scenarios(tmp_path / "scenarios.jsonl")
    assert len(logged) == 1 and logged[0]["target"] == "GOLD" and logged[0]["mission_id"] == "m1"


def test_the_cli_lists_unresolved_entries_and_resolves_one(tmp_path, capsys):
    path = tmp_path / "scenarios.jsonl"
    row = tr.record_scenarios(_scenario_history([("up", 0.2)], base=0.8), "GOLD", "2026-12-01", path=path)
    assert tr.main(["list"], path=path) == 0
    listed = capsys.readouterr().out
    assert row["id"] in listed and "GOLD" in listed and "up" in listed
    assert tr.main(["resolve", row["id"], "up"], path=path) == 0
    assert "resolved" in capsys.readouterr().out
    assert tr.main(["resolve", row["id"], "up"], path=path) == 1
    assert "already" in capsys.readouterr().err
