"""Recording any mission's delivered forecast, with its source when it can be fetched again, or the reason when it cannot.

Figures are synthetic and written to temporary folders only.
"""
import json

from prophet_agent.runtime import track_record

KEY = "world_bank_pink_sheet"          # a real source key in the project's source table, with the column parameter
PARAMS = {"column": "Gold"}


def _table():
    return [{"date": "2027-01-01", "median": 10.0, "q10": 9.0, "q90": 11.0}, {"date": "2027-02-01", "median": 11.0, "q10": 10.0, "q90": 12.0}]


def _scenario(pack="c" * 32):
    return {"kind": "tool", "tool": "scenario_forecast", "result": {"table": _table(), "pack": pack}, "args": {}}


def _download(source=KEY, params=PARAMS, unit="US dollars per troy ounce", error=None):
    h = {"kind": "tool", "tool": "download_open_data", "args": {"source": source, "params": params},
         "result": {"source": source, "unit": unit}}
    if error:
        h["error"] = error
    return h


def _patch_no_base(monkeypatch):
    """No unadjusted pack is readable in these tests, so the base rows are left out."""
    def no_pack(rid):
        raise ValueError("no pack")
    monkeypatch.setattr("prophet_agent.tools.fundamentals_tool._pack_input", no_pack)


def test_a_single_open_data_download_is_a_re_fetchable_source(monkeypatch):
    _patch_no_base(monkeypatch)
    src, reason = track_record.source_of([_download()])
    assert reason is None
    assert src["kind"] == "open_data" and src["source"] == KEY and src["params"] == PARAMS
    assert src["url"].startswith("https://")


def test_no_download_is_refused_with_the_reason():
    src, reason = track_record.source_of([_scenario()])
    assert src is None and "no re-fetchable source" in reason


def test_two_downloads_are_refused_because_which_one_fed_the_forecast_is_not_recorded():
    src, reason = track_record.source_of([_download(), _download()])
    assert src is None and "2 open-data downloads" in reason


def test_a_failed_download_does_not_count_as_a_source():
    src, reason = track_record.source_of([_download(error="HTTP 503")])
    assert src is None and "no re-fetchable source" in reason


def test_a_source_key_the_project_does_not_know_is_refused_not_guessed():
    src, reason = track_record.source_of([_download(source="made_up_source")])
    assert src is None and "cannot be re-fetched" in reason


def test_a_mission_with_no_target_is_recorded_once_with_its_source_and_unit(tmp_path, monkeypatch):
    _patch_no_base(monkeypatch)
    path = tmp_path / "f.jsonl"
    hist = [_download(), _scenario()]
    row = track_record.record_mission(hist, mission_id="m1", today="2026-12-01", path=path)
    assert row and row["target"] == "MISSION:m1" and row["mission_id"] == "m1"
    assert row["source"]["source"] == KEY and row["source_reason"] is None and row["unit"] == "US dollars per troy ounce"
    assert track_record.record_mission(hist, mission_id="m1", today="2026-12-01", path=path) is None
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_a_mission_without_a_fetchable_source_is_still_recorded_with_the_reason(tmp_path, monkeypatch):
    _patch_no_base(monkeypatch)
    path = tmp_path / "f.jsonl"
    row = track_record.record_mission([_scenario()], mission_id="m2", today="2026-12-01", path=path)
    assert row["source"] is None and "no re-fetchable source" in row["source_reason"]
    assert json.loads(path.read_text(encoding="utf-8"))["target"] == "MISSION:m2"


def test_steps_already_published_when_the_forecast_was_made_are_stored(tmp_path, monkeypatch):
    _patch_no_base(monkeypatch)
    rows = [{"date": "2026-10-01", "median": 4.0, "q10": 3.8, "q90": 4.2}, {"date": "2026-12-01", "median": 5.0, "q10": 4.5, "q90": 5.5}]
    hist = [{"kind": "tool", "tool": "scenario_forecast", "result": {"table": rows, "pack": "d" * 32}, "args": {}}]
    row = track_record.record_mission(hist, mission_id="m3", today="2026-11-30", path=tmp_path / "f.jsonl")
    assert row["published_at_made"] == ["2026-10-01"]


def test_a_target_known_to_the_mission_keeps_its_label(tmp_path, monkeypatch):
    _patch_no_base(monkeypatch)
    row = track_record.record_mission([_scenario()], mission_id="m4", today="2026-12-01", target="GOLD", path=tmp_path / "f.jsonl")
    assert row["target"] == "GOLD"


def test_an_older_row_without_source_fields_still_scores(tmp_path):
    """Rows written before this change carry no source fields and stay valid for the existing score function."""
    path = tmp_path / "f.jsonl"
    rows = [{"date": "2027-01-01", "point": 10.0, "q10": 9.0, "q90": 11.0}]
    path.write_text(json.dumps({"key": "old", "target": "GOLD", "made_on": "2026-12-01", "rows": rows, "base_rows": None}) + "\n")
    out = track_record.score({"GOLD": {"2027-01": 10.5}}, path)
    assert out["GOLD"]["1-3"]["n"] == 1
