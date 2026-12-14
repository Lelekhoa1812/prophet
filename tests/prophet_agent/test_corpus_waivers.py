"""Owner waivers for blocking checks: a blocking check with no waiver fails the corpus gate; a waiver never expires."""
from __future__ import annotations

import json

from prophet_agent import corpus_check as cc


def _actual(blocking: dict[str, list[str]]) -> dict[str, dict]:
    return {m: {"blocking": names} for m, names in blocking.items()}


def test_an_unwaived_blocking_check_fails_the_gate():
    lines = cc.unwaived_blocks(_actual({"20261215-000001/AURATE": ["answer_latest_value"]}), {"waivers": {}})
    assert lines == ["20261215-000001/AURATE: answer_latest_value blocks and has no waiver"]


def test_a_waiver_covers_only_its_own_mission_and_check():
    waivers = {"waivers": {"20261215-000001/AURATE": {"answer_latest_value": {"reason": "r", "by": "owner", "date": "2026-12-15"}}}}
    actual = _actual({
        "20261215-000001/AURATE": ["answer_latest_value"],        # waived
        "20261215-000001/GOLD": ["answer_latest_value"],          # same check, other mission: not waived
        "20261215-000001/AURATE_2": ["driver_transmission"],      # other check: not waived
    })
    lines = cc.unwaived_blocks(actual, waivers)
    assert len(lines) == 2
    assert any(line.startswith("20261215-000001/GOLD:") for line in lines)
    assert any(line.startswith("20261215-000001/AURATE_2:") for line in lines)


def test_no_blocking_checks_means_nothing_to_waive():
    assert cc.unwaived_blocks(_actual({"m/A": []}), {"waivers": {}}) == []


def test_waivers_round_trip_and_keep_their_provenance(tmp_path):
    path = tmp_path / "w.json"
    data = {"waivers": {"m/B": {"c": {"reason": "why", "by": "owner", "date": "2026-12-15"}},
                        "m/A": {"d": {"reason": "seed", "by": "seed", "date": "2026-12-15"}}}}
    cc.save_waivers(data, path)
    back = cc.load_waivers(path)
    assert list(back["waivers"]) == ["m/A", "m/B"]               # sorted, stable diffs
    assert back["waivers"]["m/B"]["c"]["by"] == "owner"
    assert back["waivers"]["m/A"]["d"]["by"] == "seed"


def test_every_recorded_blocking_verdict_has_a_waiver():
    # The seed invariant: nothing recorded as blocking in the expectations file is unwaived, so the gate passes today,
    # and any new blocking verdict must be waived by name before it passes.
    expectations = json.loads(cc.EXPECTATIONS.read_text(encoding="utf-8"))["missions"]
    assert cc.unwaived_blocks(expectations, cc.load_waivers(cc.WAIVERS)) == []
