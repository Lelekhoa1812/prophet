"""Forecast watches: states from the stored range, one notice per change of state, durable storage, removal, and mission deletion.

Figures are synthetic and written to temporary folders only. The source run is a fake, so nothing is read from disk or fetched.
"""
import json

import numpy as np

from prophet_agent.forecast.tracking import history_digest
from prophet_agent.runtime import forecast_watch as fw

HISTORY = [1.0, 2.0, 3.0]          # the first three values of every fake source run below


def _res(h=4, dates=True):
    out = {"point": [5.0] * h, "quantiles": {"0.1": [4.0] * h, "0.5": [5.0] * h, "0.9": [6.0] * h}}
    if dates:
        out["future_dates"] = [f"2027-0{i + 1}-01" for i in range(h)]
    out["history_length"] = len(HISTORY)
    out["history_sha256"] = history_digest(HISTORY)
    return out


def _resolver(values):
    return lambda args: [("series", np.asarray(values, dtype=float))]


ARGS = {"source": {"run_id": "r1", "file": "series.json"}}


def test_a_forecast_with_no_actuals_yet_is_waiting_with_the_next_expected_date():
    out = fw.evaluate(_res(), ARGS, _resolver([1.0, 2.0, 3.0]))
    assert out["state"] == "waiting" and out["next_date"] == "2027-01-01" and out["arrived"] == 0


def test_actuals_inside_the_range_are_inside():
    out = fw.evaluate(_res(), ARGS, _resolver([1.0, 2.0, 3.0, 5.2, 5.4]))
    assert out["state"] == "inside" and out["arrived"] == 2 and out["outside"] == []
    assert out["next_date"] == "2027-03-01"


def test_an_actual_outside_the_range_names_the_step_and_by_how_much():
    out = fw.evaluate(_res(), ARGS, _resolver([1.0, 2.0, 3.0, 5.0, 7.5]))
    assert out["state"] == "outside"
    assert out["outside"] == [{"step": 2, "date": "2027-02-01", "value": 7.5, "side": "above", "by": 1.5}]
    assert "step 2 (2027-02-01)" in out["message"] and "1.5 above" in out["message"]


def test_a_forecast_that_cannot_be_checked_says_why():
    typed = fw.evaluate(_res(), {"values": [1.0]}, _resolver([1.0]))
    assert typed["state"] == "unavailable" and "typed in" in typed["message"]
    lumpy = fw.evaluate({**_res(), "median_point": [1.0]}, ARGS, _resolver([1.0]))
    assert lumpy["state"] == "unavailable" and "lumpy" in lumpy["message"]


def test_a_source_that_cannot_be_read_is_unavailable_not_raised():
    def broken(args):
        raise ValueError("the run has no output file")
    out = fw.evaluate(_res(), ARGS, broken)
    assert out["state"] == "unavailable" and "could not be read" in out["message"]


def test_a_source_whose_history_changed_is_unavailable_with_the_reason():
    res = {**_res(), "history_sha256": "0" * 64}
    out = fw.evaluate(res, ARGS, _resolver([1.0, 2.0, 3.0, 5.0]))
    assert out["state"] == "unavailable" and "changed" in out["message"]


def test_adding_twice_is_harmless_and_removing_works(tmp_path):
    path = tmp_path / "w.json"
    a = fw.add("m1", 2, path=path, now=1_700_000_000)
    b = fw.add("m1", 2, path=path, now=1_700_000_500)
    assert a["id"] == b["id"] and b["added_at"] == a["added_at"]
    assert len(fw.list_watches(path)) == 1
    assert fw.remove(a["id"], path=path) is True
    assert fw.list_watches(path) == []
    assert fw.remove(a["id"], path=path) is False


def test_a_deleted_mission_removes_its_watches(tmp_path):
    path = tmp_path / "w.json"
    fw.add("m1", 1, path=path)
    fw.add("m1", 2, path=path)
    fw.add("m2", 1, path=path)
    assert fw.forget_mission("m1", path=path) == 2
    assert [w["mission_id"] for w in fw.list_watches(path)] == ["m2"]


def test_a_notice_is_written_once_per_change_of_state_not_on_every_check(tmp_path):
    path = tmp_path / "w.json"
    fw.add("m1", 2, path=path)
    entries = {"m1": {"result": _res(), "args": ARGS}}

    def check(values, now):
        return fw.check_all(entry_for=lambda m, s: entries.get(m), mission_exists=lambda m: True,
                            resolve=_resolver(values), now=now, path=path)[0]

    first = check([1.0, 2.0, 3.0], 1_700_000_000)              # waiting: a notice (the first state)
    assert first["state"] == "waiting" and first["notice"]["state"] == "waiting"
    notice_at = first["notice"]["at"]
    again = check([1.0, 2.0, 3.0], 1_700_086_400)               # a day later, still waiting: no new notice
    assert again["notice"]["at"] == notice_at and again["checked_at"] != first["checked_at"]
    inside = check([1.0, 2.0, 3.0, 5.0], 1_700_172_800)         # a new step arrives inside: a notice
    assert inside["state"] == "inside" and inside["notice"]["state"] == "inside"
    outside = check([1.0, 2.0, 3.0, 5.0, 9.0], 1_700_259_200)   # then one outside: a notice
    assert outside["state"] == "outside" and outside["notice"]["state"] == "outside"


def test_check_all_removes_a_watch_whose_mission_is_gone(tmp_path):
    path = tmp_path / "w.json"
    fw.add("gone", 1, path=path)
    out = fw.check_all(entry_for=lambda m, s: None, mission_exists=lambda m: False, resolve=_resolver([1.0]),
                       now=1.0, path=path)
    assert out == [] and fw.list_watches(path) == []


def test_a_step_with_no_stored_forecast_is_unavailable(tmp_path):
    path = tmp_path / "w.json"
    fw.add("m1", 9, path=path)
    out = fw.check_all(entry_for=lambda m, s: None, mission_exists=lambda m: True, resolve=_resolver([1.0]), now=1.0, path=path)
    assert out[0]["state"] == "unavailable" and "no stored forecast" in out[0]["message"]


def test_the_watch_file_is_json_with_a_watches_list(tmp_path):
    path = tmp_path / "w.json"
    fw.add("m1", 3, path=path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert list(doc) == ["watches"] and doc["watches"][0]["step"] == 3


ROW = {"target": "T", "made_on": "2026-10-10", "frequency": "quarterly", "source": {"kind": "open_data"},
       "last_observed": {"period": "2026-Q2", "date": "2026-06-30", "value": 3.0},
       "rows": [{"date": "2026-09-30", "point": 3.1, "q10": 2.9, "q90": 3.3}, {"date": "2026-12-31", "point": 3.2, "q10": 2.8, "q90": 3.6}]}


def test_a_watch_sees_a_figure_published_after_the_forecast_was_saved():
    from prophet_agent.runtime import forecast_watch as fw
    from prophet_agent.runtime import scorecard as sc
    q3, q4 = sc.period_of("2026-09-30", "quarterly"), sc.period_of("2026-12-31", "quarterly")
    row = {**ROW, "last_observed": {**ROW["last_observed"], "period": sc.period_of("2026-06-30", "quarterly")}}
    assert fw.evaluate_record(row, {sc.period_of("2026-06-30", "quarterly"): 9.0})["state"] == "waiting"
    assert fw.evaluate_record(row, {q3: 3.2})["state"] == "inside"
    out = fw.evaluate_record(row, {q3: 3.2, q4: 4.0})
    assert out["state"] == "outside" and "4" in out["message"] and "above" in out["message"] and "1 of the 2" in out["message"]


def test_a_quarter_that_had_ended_but_was_not_published_is_scored():
    from prophet_agent.runtime import scorecard as sc
    q = lambda d: sc.period_of(d, "quarterly")
    row = {**ROW, "key": "k", "last_observed": {**ROW["last_observed"], "period": q("2026-06-30")}}
    got = sc.score_records([row], {"T": {q("2026-09-30"): 3.2}})["targets"]["T"]
    assert got["steps_scored"] == 1 and got["excluded_published"] == 0 and got["steps_pending"] == 1


def test_a_researchers_trial_forecast_is_not_offered_beside_the_delivered_one():
    from prophet_agent.api.stored_forecasts import own_forecasts
    assert list(own_forecasts({25: {"a": 1}, 1101923: {"a": 2}})) == [25]
    assert list(own_forecasts({1101923: {"a": 2}})) == [1101923]


def test_a_run_that_is_gone_is_said_without_the_planners_instructions():
    from prophet_agent.forecast.tracking import unread_words
    assert unread_words(ValueError("no run 7332c0eb exists. A run id is the run_id a sandbox_python result returned")) == "its data is no longer stored"
    assert "non-finite" in unread_words(ValueError("series has a non-finite value"))
