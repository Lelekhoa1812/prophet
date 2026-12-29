"""When a learned shift moved the blended centre, the block that lists the weights and member values says so.

Live, 30 December 2026 (gold, GLM): the answer listed six members and their weights as producing a year-end centre of 4,291;
those figures give about 3,977. The centre had been moved by the median past error, which only forecast.centre.location said."""
from prophet_agent.tools import report_tool


def _result(adopted: bool) -> dict:
    location = {"adopted": adopted, "shift_by_third": [0.0196, 0.0573, 0.0778], "windows": 83, "wis_change_pct": -5.71,
                "above_median_before": 0.705, "above_median_after": 0.594}
    centre = {"rule": "combination", "weights": [{"name": "drift", "weight": 0.5}, {"name": "naive", "weight": 0.5}],
              "members_final": {"drift": [102.0, 104.0], "naive": [100.0, 100.0]}, "candidates": [], "combination": {},
              "band": {}, "location": location, "shrinkage": {"relative": True}, "origins": 106, "first_origin": "2016-02-01"}
    forecast = {"point": [103.0, 110.0], "quantiles": {"0.1": [90.0, 90.0], "0.9": [120.0, 130.0]}, "centre": centre,
                "config": {}}
    return {"forecast": forecast, "run_id": "r1", "files": [], "manifest": "manifest.json"}


def test_the_weights_block_states_the_shift_that_moved_the_centre():
    block = report_tool.observe(_result(True))["combination"]
    note = block["centre_shift"]
    assert "+2.0%" in note and "+7.8%" in note
    assert "do not reproduce" in note


def test_no_shift_note_when_no_shift_was_adopted():
    assert "centre_shift" not in report_tool.observe(_result(False))["combination"]
