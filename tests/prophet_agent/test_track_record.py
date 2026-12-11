"""The live track record: delivered forecasts are written once and scored against observations. Figures are synthetic."""
from prophet_agent.runtime import track_record


def _history():
    rows = [{"date": "2027-01-01", "median": 10.0, "q10": 9.0, "q90": 11.0}, {"date": "2027-02-01", "median": 11.0, "q10": 10.0, "q90": 12.0}]
    return [{"kind": "tool", "tool": "scenario_forecast", "result": {"table": rows, "pack": "c" * 32}, "args": {}}]


def test_a_delivered_forecast_is_recorded_once_and_scored(tmp_path, monkeypatch):
    monkeypatch.setattr("prophet_agent.tools.fundamentals_tool._pack_input",
                        lambda rid: {"future_dates": ["2027-01-01", "2027-02-01"], "point": [9.5, 10.5], "q10": [8, 9], "q90": [11, 12]})
    path = tmp_path / "f.jsonl"
    row = track_record.record(_history(), "GOLD", "2026-12-01", path)
    assert row and len(row["rows"]) == 2 and row["base_rows"][0]["point"] == 9.5
    assert track_record.record(_history(), "GOLD", "2026-12-01", path) is None
    out = track_record.score({"GOLD": {"2027-01": 10.4, "2027-02": 13.0}}, path)
    b = out["GOLD"]["1-3"]
    assert b["n"] == 2 and b["coverage"] == 0.5 and abs(b["mae"] - 1.2) < 1e-9
    assert b["base_mae"] is not None and b["interval_score"] > 0
    assert track_record.score({}, path) == {}


def test_a_step_for_a_month_already_out_when_the_forecast_was_made_is_not_scored(tmp_path):
    """Gap analysis 2026-12-11: AUUNEMP forecasts made on 30 November held March to October steps (the pack's data ended in
    February); they were scored as forecasts. Synthetic figures."""
    import json
    path = tmp_path / "f.jsonl"
    rows = [{"date": d, "point": 4.0, "q10": 3.8, "q90": 4.2} for d in ("2026-09-30", "2026-10-31", "2026-11-30", "2026-12-31")]
    path.write_text(json.dumps({"key": "k", "target": "AUUNEMP", "made_on": "2026-11-30", "rows": rows, "base_rows": None}) + "\n")
    out = track_record.score({"AUUNEMP": {"2026-09": 4.1, "2026-10": 4.3, "2026-11": 4.0, "2026-12": 4.1}}, path)["AUUNEMP"]
    assert out["excluded_published"] == 2 and out["0"]["n"] == 1 and out["1-3"]["n"] == 1


def test_the_newest_forecast_made_before_a_month_counts_for_it_not_a_later_one(tmp_path):
    import json
    path = tmp_path / "f.jsonl"
    row = lambda made, point: {"key": made, "target": "GOLD", "made_on": made, "base_rows": None,
                               "rows": [{"date": "2026-11-30", "point": point, "q10": point - 100, "q90": point + 100}]}
    path.write_text(json.dumps(row("2026-11-30", 4000.0)) + "\n" + json.dumps(row("2026-12-05", 4100.0)) + "\n")
    out = track_record.score({"GOLD": {"2026-11": 4050.0}}, path)["GOLD"]
    assert out["0"]["n"] == 1 and out["0"]["mae"] == 50.0 and "excluded_published" not in out


def test_the_summary_counts_recorded_forecasts_and_carries_the_latest_scores(tmp_path):
    import json
    path, scores = tmp_path / "f.jsonl", tmp_path / "s.json"
    path.write_text(json.dumps({"key": "a", "target": "GOLD", "made_on": "2026-11-30", "rows": [], "base_rows": None}) + "\n"
                    + json.dumps({"key": "b", "target": "GOLD", "made_on": "2026-12-01", "rows": [], "base_rows": None}) + "\n")
    assert track_record.summary(scores, path)["scored"] is False
    scores.write_text(json.dumps({"scores": {"GOLD": {"0": {"n": 1}}}, "observed_to": {"GOLD": "2026-11"},
                                  "unscored_sources": {}, "scored_at": "2026-12-11T07:00:00+00:00"}))
    s = track_record.summary(scores, path)
    assert s["recorded"] == {"GOLD": 2} and s["recorded_since"] == "2026-11-30" and s["scores"]["GOLD"]["0"]["n"] == 1
