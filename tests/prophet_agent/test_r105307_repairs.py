"""Repairs from panel round 20261209-105307 (sha 0857c57), SPX 2ab20e21.

official_series saved 1,872 months of the S&P 500 at step 1. The state card listed only sandbox outputs, so after compaction
the lead lost the run id, downloaded FRED's ten years, resampled 2,608 daily closes to 121 months in a call that then failed
on a second save, and forecast those. The finish was refused for "a pasted preview" of the FRED file."""
from prophet_agent.runtime import contracts
from prophet_agent.runtime.goal import _state_card, _tool_saved_series

OFFICIAL = {"kind": "tool", "tool": "official_series", "args": {"series": "sp500_monthly_long"},
            "result": {"series": "S&P 500 composite price", "grain": "monthly",
                       "source": {"file": "out/series_official.json", "name": "sp500_monthly_long", "run_id": "b820"},
                       "span": "1871-01-01 to 2026-12-01 (1872 months)"}}
DOWNLOAD = {"kind": "tool", "tool": "download_open_data", "args": {"source": "fred", "id": "SP500"},
            "result": {"row_count": 2608, "sandbox_file": "in/fred_2.csv"}}
RESAMPLE = {"kind": "tool", "tool": "sandbox_python",
            "args": {"code": "m = df.set_index('d').resample('ME')['SP500'].mean()\npl.save_series(m, path='out/m.json')"},
            "result": {"ok": False, "returncode": 1, "run_id": "e1de", "outputs": [{"path": "out/m.json"}]}}


def _forecast(points: int) -> dict:
    return {"kind": "tool", "tool": "timesfm_forecast", "args": {},
            "result": {"config": {"history_points": points}, "point": [1.0]}}


def test_the_state_card_lists_a_series_a_tool_saved():
    card = _state_card([OFFICIAL])
    assert "official_series sp500_monthly_long = {run_id: b820, file: out/series_official.json}" in card
    assert "1872 months" in card


def test_a_tool_that_read_a_source_does_not_list_it_as_saved():
    used = {"kind": "tool", "tool": "backtest_series", "args": {"source": {"run_id": "b820", "file": "x"}},
            "result": {"source": {"run_id": "b820", "file": "x"}}}
    assert _tool_saved_series([used]) == []


def test_a_short_forecast_beside_a_longer_official_series_names_the_official_source():
    got = contracts._series_shorter_than_file([OFFICIAL, DOWNLOAD, RESAMPLE, _forecast(121)])
    assert got is not None and got["name"] == "series_covers_download"
    text = str(got)
    assert "b820" in text and "out/series_official.json" in text and "fred_2.csv" not in text


def test_the_official_series_itself_passes():
    assert contracts._series_shorter_than_file([OFFICIAL, DOWNLOAD, _forecast(1872)]) is None


def test_an_aggregation_that_saved_before_failing_counts_as_aggregation():
    assert contracts._aggregated_in_sandbox([RESAMPLE]) is True
    assert contracts._series_shorter_than_file([DOWNLOAD, RESAMPLE, _forecast(121)]) is None


def test_a_failed_call_with_no_outputs_is_not_an_aggregation():
    bare = {**RESAMPLE, "result": {"ok": False, "returncode": 1, "run_id": "e1", "outputs": []}}
    assert contracts._aggregated_in_sandbox([bare]) is False
