"""Recording a mission's delivered forecast with the download its history was proved to come from, or the reason there is none.

Figures are synthetic and written to temporary folders only. The forecast's source run is faked, and no dataset is fetched.
"""
import json
import uuid

import numpy as np

from prophet_agent.opendata import sources
from prophet_agent.runtime import track_record

WB = "world_bank_pink_sheet"
WB_PARAMS = {"column": "Gold"}
RBA = "rba_cash_rate"
RBA_PARAMS = {"table": "f1.1", "series": "FIRMMCRT"}
LEVEL = [100.0 + 3.7 * i + (i % 5) * 1.3 for i in range(40)]
RUN = "run-1"


def _monthly_csv(values, name="Gold ($/troy oz)"):
    lines = [f"date,{name}"]
    y, m = 2020, 1
    for v in values:
        lines.append(f"{y:04d}-{m:02d},{v}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return "\n".join(lines) + "\n"


def _dataset(root, text, name="table.csv"):
    did = uuid.uuid4().hex
    folder = root / did
    folder.mkdir(parents=True)
    (folder / name).write_text(text, encoding="utf-8")
    (folder / "meta.json").write_text(json.dumps({"id": did, "name": name}), encoding="utf-8")
    return did


def _download(root, source, params, text, name="table.csv"):
    did = _dataset(root, text, name)
    return {"kind": "tool", "tool": "download_open_data", "args": {"source": source, "params": params},
            "result": {"source": source, "dataset_id": did, "name": name, "columns": ["date", "x"]}}


def _forecast(values=LEVEL, tool="scenario_forecast", run=RUN):
    rows = [{"date": "2024-01-01", "median": 10.0, "q10": 9.0, "q90": 11.0}, {"date": "2024-02-01", "median": 11.0, "q10": 10.0, "q90": 12.0}]
    return {"kind": "tool", "tool": tool, "args": {"source": {"run_id": run, "file": "out/series.json"}},
            "result": {"table": rows, "pack": "c" * 32}}


def _fake_history(monkeypatch, values):
    def resolve(args):
        return [("series", np.asarray(values, dtype=float))]
    monkeypatch.setattr("prophet_agent.tools.series_io.resolve_series", resolve)
    monkeypatch.setattr("prophet_agent.tools.fundamentals_tool._pack_input",
                        lambda rid: (_ for _ in ()).throw(ValueError("no pack")))


def test_the_download_that_reproduces_the_history_is_the_source(tmp_path, monkeypatch):
    _fake_history(monkeypatch, LEVEL[-12:])
    root = tmp_path / "ds"
    hist = [_forecast(), _download(root, WB, WB_PARAMS, _monthly_csv(LEVEL)),
            _download(root, RBA, RBA_PARAMS, _monthly_csv([5.0 + i for i in range(40)], name="FIRMMCRT"), name="b.csv")]
    desc, reason = track_record.source_of(hist, datasets_root=root)
    assert reason is None
    assert desc["source"] == WB and desc["column"] == "Gold ($/troy oz)" and desc["transform"] == "raw"
    assert desc["frequency"] == "monthly" and desc["url"].startswith("https://")
    assert desc["last_observed"] == {"period": "2023-04", "date": "2023-04-01", "value": LEVEL[-1]}
    assert desc["title"] == sources.get(WB).title and desc["target_name"].startswith(desc["title"])
    assert "run-1" not in desc["target_name"] and "mission" not in desc["target_name"].lower()


def test_two_different_sources_that_both_reproduce_the_history_are_ambiguous(tmp_path, monkeypatch):
    _fake_history(monkeypatch, LEVEL[-8:])
    root = tmp_path / "ds"
    hist = [_forecast(), _download(root, WB, WB_PARAMS, _monthly_csv(LEVEL)),
            _download(root, RBA, RBA_PARAMS, _monthly_csv(LEVEL, name="FIRMMCRT"), name="b.csv")]
    desc, reason = track_record.source_of(hist, datasets_root=root)
    assert desc is None and "equally" in reason


def test_a_download_that_is_not_the_history_is_not_chosen(tmp_path, monkeypatch):
    _fake_history(monkeypatch, LEVEL[-8:])
    root = tmp_path / "ds"
    other = [50.0 + 2.1 * i + (i % 3) for i in range(40)]
    desc, reason = track_record.source_of([_forecast(), _download(root, WB, WB_PARAMS, _monthly_csv(other))], datasets_root=root)
    assert desc is None and "no downloaded column reproduces" in reason


def test_a_forecast_with_no_source_run_is_refused_with_the_reason(tmp_path):
    root = tmp_path / "ds"
    no_source = {"kind": "tool", "tool": "scenario_forecast", "args": {}, "result": {"table": [], "pack": "c" * 32}}
    desc, reason = track_record.source_of([no_source, _download(root, WB, WB_PARAMS, _monthly_csv(LEVEL))], datasets_root=root)
    assert desc is None and "names no source run" in reason


def test_no_open_data_download_is_refused_with_the_reason(tmp_path, monkeypatch):
    _fake_history(monkeypatch, LEVEL[-8:])
    desc, reason = track_record.source_of([_forecast()], datasets_root=tmp_path)
    assert desc is None and "no open-data download" in reason


def test_a_failed_download_is_not_a_source(tmp_path, monkeypatch):
    _fake_history(monkeypatch, LEVEL[-8:])
    root = tmp_path / "ds"
    bad = _download(root, WB, WB_PARAMS, _monthly_csv(LEVEL))
    bad["error"] = "HTTP 503"
    desc, reason = track_record.source_of([_forecast(), bad], datasets_root=root)
    assert desc is None and "no open-data download" in reason


def test_the_same_series_in_two_missions_is_one_target(tmp_path, monkeypatch):
    _fake_history(monkeypatch, LEVEL[-12:])
    root = tmp_path / "ds"
    a, _ = track_record.source_of([_forecast(), _download(root, WB, WB_PARAMS, _monthly_csv(LEVEL))], datasets_root=root)
    b, _ = track_record.source_of([_forecast(run="run-2"), _download(root, WB, WB_PARAMS, _monthly_csv(LEVEL))], datasets_root=root)
    assert a["target"] == b["target"]


def test_a_mission_is_recorded_once_with_its_source_frequency_and_last_observed(tmp_path, monkeypatch):
    _fake_history(monkeypatch, LEVEL[-12:])
    root = tmp_path / "ds"
    path = tmp_path / "f.jsonl"
    hist = [_forecast(), _download(root, WB, WB_PARAMS, _monthly_csv(LEVEL))]
    row = track_record.record_mission(hist, mission_id="m1", today="2026-12-01", path=path, datasets_root=root)
    assert row["source"]["source"] == WB and row["source_reason"] is None
    assert row["frequency"] == "monthly" and row["last_observed"]["value"] == LEVEL[-1]
    assert row["target_name"] == row["source"]["target_name"] and row["target"] == row["source"]["target"]
    assert track_record.record_mission(hist, mission_id="m1", today="2026-12-01", path=path, datasets_root=root) is None


def test_a_mission_without_a_fetchable_source_is_still_recorded_with_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr("prophet_agent.tools.fundamentals_tool._pack_input",
                        lambda rid: (_ for _ in ()).throw(ValueError("no pack")))
    path = tmp_path / "f.jsonl"
    row = track_record.record_mission([_forecast()], mission_id="m2", today="2026-12-01", path=path)
    assert row["source"] is None and row["source_reason"]
    assert json.loads(path.read_text(encoding="utf-8"))["target"] == "MISSION:m2"


def test_steps_already_published_when_the_forecast_was_made_are_stored(tmp_path, monkeypatch):
    monkeypatch.setattr("prophet_agent.tools.fundamentals_tool._pack_input",
                        lambda rid: (_ for _ in ()).throw(ValueError("no pack")))
    rows = [{"date": "2026-10-01", "median": 4.0, "q10": 3.8, "q90": 4.2}, {"date": "2026-12-01", "median": 5.0, "q10": 4.5, "q90": 5.5}]
    hist = [{"kind": "tool", "tool": "scenario_forecast", "result": {"table": rows, "pack": "d" * 32}, "args": {}}]
    row = track_record.record_mission(hist, mission_id="m3", today="2026-11-30", path=tmp_path / "f.jsonl")
    assert row["published_at_made"] == ["2026-10-01"]


def test_an_older_row_without_source_fields_still_scores(tmp_path):
    """Rows written before this change carry no source fields and stay valid for the existing score function."""
    path = tmp_path / "f.jsonl"
    rows = [{"date": "2027-01-01", "point": 10.0, "q10": 9.0, "q90": 11.0}]
    path.write_text(json.dumps({"key": "old", "target": "GOLD", "made_on": "2026-12-01", "rows": rows, "base_rows": None}) + "\n")
    out = track_record.score({"GOLD": {"2027-01": 10.5}}, path)
    assert out["GOLD"]["1-3"]["n"] == 1
