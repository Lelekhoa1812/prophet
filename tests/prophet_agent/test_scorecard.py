"""The forecast scorecard: every recorded step is scored once its month is published, against a no-change guess.

Figures here are synthetic and written to temporary folders only; the live record is never touched.
"""
import json
import math

from prophet_agent.runtime import scorecard


def _rec(key, target, made, rows, **extra):
    return {"key": key, "target": target, "made_on": made, "rows": rows, "base_rows": None, **extra}


def _row(date, point, lo, hi):
    return {"date": date, "point": point, "q10": lo, "q90": hi}


def test_a_step_is_scored_with_error_range_interval_and_no_change_skill():
    first = {"SYN": {"2026-10": 10.0, "2026-11": 11.0}}
    rec = _rec("a", "SYN", "2026-09-15", [_row("2026-10-01", 12.0, 9.0, 13.0), _row("2026-11-01", 14.0, 12.0, 13.5)])
    out = scorecard.score_records([rec], first)
    t = out["targets"]["SYN"]
    b = t["buckets"]["1-3"]
    assert b["steps"] == 2 and b["forecasts"] == 1 and b["target_months"] == 2
    # step 1: actual 10, centre 12 (error 2), band 9-13: inside.
    # step 2: actual 11, centre 14 (error 3), band 12-13.5: below the band (a miss).
    # No value is published before September, so there is no no-change guess here and no skill.
    assert b["coverage"] == 0.5
    assert b["no_change_mae"] is None and b["skill"] is None
    assert math.isclose(b["mae"], (2 + 3) / 2, rel_tol=1e-9)


def test_skill_is_one_minus_error_over_no_change_error_on_the_ratio_of_totals():
    first = {"SYN": {"2026-08": 10.0, "2026-10": 12.0}}
    rec = _rec("a", "SYN", "2026-09-15", [_row("2026-10-01", 11.0, 10.0, 12.0)])
    b = scorecard.score_records([rec], first)["targets"]["SYN"]["buckets"]["1-3"]
    # no change is the last value before September: August's 10, error 2. Forecast error 1. Skill 1 - 1/2 = 0.5.
    assert b["no_change_mae"] == 2.0 and b["mae"] == 1.0 and b["skill"] == 0.5


def test_a_step_for_a_month_published_when_the_forecast_was_made_is_never_scored():
    first = {"SYN": {"2026-09": 5.0, "2026-10": 6.0}}
    rec = _rec("a", "SYN", "2026-10-15", [_row("2026-09-01", 4.0, 3.0, 5.0), _row("2026-10-01", 6.5, 5.0, 8.0)])
    out = scorecard.score_records([rec], first)["targets"]["SYN"]
    assert out["excluded_published"] == 1
    assert out["buckets"]["0"]["steps"] == 1


def test_a_step_with_no_published_value_is_pending_not_scored():
    rec = _rec("a", "SYN", "2026-09-15", [_row("2026-10-01", 6.0, 5.0, 7.0)])
    out = scorecard.score_records([rec], {"SYN": {}})["targets"]["SYN"]
    assert out["steps_pending"] == 1 and out["steps_scored"] == 0 and out["buckets"] == {}


def test_distinct_target_months_are_reported_beside_the_forecast_count_and_too_few_is_said():
    first = {"SYN": {"2026-10": 6.0}}
    recs = [_rec(f"k{i}", "SYN", f"2026-09-{i + 1:02d}", [_row("2026-10-01", 6.0 + i, 5.0, 7.0)]) for i in range(5)]
    out = scorecard.score_records(recs, first, min_target_months=12)
    b = out["targets"]["SYN"]["buckets"]["1-3"]
    assert b["forecasts"] == 5 and b["steps"] == 5 and b["target_months"] == 1
    assert b["verdict"] == scorecard.TOO_FEW


def test_enough_distinct_target_months_is_scored_not_called_too_few():
    first = {"SYN": {f"2026-{m:02d}": 10.0 for m in range(1, 13)}}
    recs = [_rec(f"k{m}", "SYN", f"2025-{m:02d}-15", [_row(f"2026-{m:02d}-01", 10.5, 9.0, 12.0)]) for m in range(1, 13)]
    out = scorecard.score_records(recs, first, min_target_months=12)
    b = out["targets"]["SYN"]["buckets"]["4-12"]
    assert b["target_months"] == 12 and b["verdict"] == "scored"


def test_the_first_published_value_is_kept_and_a_later_revision_is_noted(tmp_path):
    store = tmp_path / "first.json"
    scorecard.keep_first_published({"SYN": {"2026-10": 10.0, "2026-09": None}}, store, today="2026-11-01")
    first = scorecard.keep_first_published({"SYN": {"2026-10": 10.4, "2026-11": 12.0}}, store, today="2026-12-01")
    assert first["SYN"]["2026-10"] == 10.0                       # the first published figure stays
    assert first["SYN"]["2026-11"] == 12.0
    doc = json.loads(store.read_text(encoding="utf-8"))
    assert doc["revisions"] == [{"target": "SYN", "month": "2026-10", "first_value": 10.0, "revised_value": 10.4,
                                 "seen": "2026-12-01"}]
    again = scorecard.keep_first_published({"SYN": {"2026-10": 10.4}}, store, today="2026-12-02")
    assert len(json.loads(store.read_text(encoding="utf-8"))["revisions"]) == 1   # the same revision is noted once


def test_the_no_change_guess_uses_the_last_value_before_the_forecast_month_when_none_is_stored():
    first = {"SYN": {"2026-07": 3.0, "2026-08": 4.0, "2026-09": 99.0, "2026-10": 6.0}}
    rec = _rec("a", "SYN", "2026-09-15", [_row("2026-10-01", 5.0, 4.0, 6.0)])
    b = scorecard.score_records([rec], first)["targets"]["SYN"]["buckets"]["1-3"]
    assert b["no_change_mae"] == 2.0                              # September's own 99 is not the guess; August's 4 is (|4 - 6|)


def test_a_record_with_its_own_last_observed_value_uses_it_for_the_guess():
    first = {"SYN": {"2026-10": 10.0}}
    rec = _rec("a", "SYN", "2026-09-15", [_row("2026-10-01", 10.0, 9.0, 11.0)], last_observed={"date": "2026-08-01", "value": 7.0})
    b = scorecard.score_records([rec], first)["targets"]["SYN"]["buckets"]["1-3"]
    assert b["no_change_mae"] == 3.0


def test_a_step_with_no_baseline_has_no_skill_but_is_still_scored():
    first = {"SYN": {"2026-10": 10.0}}
    rec = _rec("a", "SYN", "2026-10-01", [_row("2026-10-01", 9.0, 8.0, 11.0)])
    b = scorecard.score_records([rec], first)["targets"]["SYN"]["buckets"]["0"]
    assert b["steps"] == 1 and b["skill"] is None and b["no_change_mae"] is None


def test_run_writes_the_scorecard_and_the_legacy_scores_file_to_the_given_paths(tmp_path):
    rec_path = tmp_path / "forecasts.jsonl"
    rec_path.write_text(json.dumps(_rec("a", "SYN", "2026-09-15", [_row("2026-10-01", 12.0, 9.0, 13.0)])) + "\n")
    out_path, legacy = tmp_path / "scorecard.json", tmp_path / "scores.json"
    doc = scorecard.run({"SYN": {"2026-10": 11.0}}, {"OTHER": "HTTP 503"}, record_path=rec_path,
                        first_path=tmp_path / "first.json", out_path=out_path, legacy_path=legacy,
                        now="2026-12-23T00:00:00+00:00")
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["targets"]["SYN"]["buckets"]["1-3"]["steps"] == 1
    assert saved["unscored_sources"] == {"OTHER": "HTTP 503"} and saved["scored_at"] == "2026-12-23T00:00:00+00:00"
    assert doc["min_target_months"] == scorecard.MIN_TARGET_MONTHS
    assert json.loads(legacy.read_text(encoding="utf-8"))["observed_to"] == {"SYN": "2026-10"}


def test_records_for_a_source_the_scorer_cannot_read_are_counted_with_the_reason(tmp_path):
    rec_path = tmp_path / "forecasts.jsonl"
    rec = _rec("a", "MISSION:m1", "2026-09-15", [_row("2026-10-01", 12.0, 9.0, 13.0)], source=None,
               source_reason="no open-data download in this mission")
    rec_path.write_text(json.dumps(rec) + "\n")
    doc = scorecard.run({}, {}, record_path=rec_path, first_path=tmp_path / "f.json", out_path=tmp_path / "s.json",
                        legacy_path=tmp_path / "l.json", now="2026-12-23T00:00:00+00:00")
    assert "could not be matched" in doc["not_scorable"]["no_source"]["reason"]      # one line for them all, not one per mission
    assert doc["recorded"] == {"no_source": 1}


def test_a_quarterly_series_is_scored_by_its_own_quarter():
    first = {"QTR": {"2026-Q1": 5.0, "2026-Q2": 5.5}}
    rec = _rec("q", "QTR", "2026-02-15", [_row("2026-04-01", 6.0, 5.0, 6.5), _row("2026-01-01", 4.0, 3.0, 4.5)],
               frequency="quarterly")
    out = scorecard.score_records([rec], first)["targets"]["QTR"]
    assert out["buckets"]["1-3"]["steps"] == 1 and out["buckets"]["0"]["steps"] == 1
    assert out["buckets"]["1-3"]["target_months"] == 1          # one distinct target-quarter


def test_a_daily_series_is_scored_by_its_own_day():
    first = {"DAY": {"2026-12-11": 100.0, "2026-12-10": 99.0}}
    rec = _rec("d", "DAY", "2026-12-10", [_row("2026-12-11", 101.0, 99.0, 103.0)], frequency="daily")
    out = scorecard.score_records([rec], first)["targets"]["DAY"]
    assert out["buckets"]["1-3"]["steps"] == 1 and out["buckets"]["1-3"]["mae"] == 1.0


def test_an_annual_series_counts_years_and_its_no_change_is_the_last_year_before_the_forecast_year():
    """Made in 2025, for 2026: one year ahead. The no-change guess is 2024's value, the last year before 2025."""
    first = {"YR": {"2024": 10.0, "2025": 12.0, "2026": 14.0}}
    rec = _rec("y", "YR", "2025-06-01", [_row("2026-01-01", 13.0, 11.0, 15.0)], frequency="annual")
    b = scorecard.score_records([rec], first)["targets"]["YR"]["buckets"]["1-3"]
    assert b["steps"] == 1 and b["mae"] == 1.0 and b["no_change_mae"] == 4.0


def test_an_unscored_record_is_counted_and_forecasts_without_a_source_are_one_line(tmp_path):
    from prophet_agent.runtime import scorecard as sc
    rec = tmp_path / "forecasts.jsonl"
    rec.write_text("\n".join(json.dumps({"target": t, "made_on": "2026-12-01", "rows": []}) for t in ("GOLD", "MISSION:a", "MISSION:b")))
    got = sc.summary(tmp_path / "none.json", rec)
    assert got["scored"] is False and got["recorded"] == {"GOLD": 1, "no_source": 2} and got["names"]["GOLD"] == "Gold price"
    doc = sc.run({"GOLD": {"2026-11": 1.0}}, {}, record_path=rec, first_path=tmp_path / "f.json", out_path=tmp_path / "s.json")
    assert list(doc["not_scorable"]) == ["no_source"] and list(doc["targets"]) == ["GOLD"]
