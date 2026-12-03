"""Round 20261203-102356 (SPX): the market_stated check failed and the code that writes the market's sentence wrote nothing, because
the stored forecast had 24 steps and no dates, and because a sub-agent had asked the options benchmark for its range around the
VIX's own level (15.5) instead of the index's. Every series here is synthetic."""
from prophet_agent.runtime import prediction_quality as pq


def _vix(level):
    return {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "vix"}, "result": {
        "kind": "vix", "as_of": "2026-12-01", "implied_vol_pct": 19.26, "long_run_median_pct": 18.0, "level": level,
        "what": "CBOE Volatility Index", "source_url": "https://example.test/vix.csv",
        "implied_range": [{"months": 12, "q10": level * 0.8, "q90": level * 1.25}, {"months": 24, "q10": level * 0.72, "q90": level * 1.38}]}}


def _undated_pack(goal="Forecast the index month by month over the next 2 years."):
    point = [7400.0 + k for k in range(24)]
    fc = {"point": point, "quantiles": {"0.1": [p * 0.9 for p in point], "0.5": point, "0.9": [p * 1.1 for p in point]},
          "last_observed": {"value": 7404.2}}
    return {"kind": "tool", "tool": "forecast_report", "args": {"goal": goal}, "result": {"ok": True}, "full": {"forecast": fc}}


def test_a_pack_without_dates_counts_its_months_from_the_grain_the_request_names():
    hist = [_vix(7404.2), _undated_pack()]
    para = pq.market_sentence(hist)
    assert "19.26" in para and "24 months ahead" in para
    assert pq.check_market_stated(pq.add_market_sentence("The forecast is 8,000.", hist), hist)["ok"] is True
    assert pq.market_sentence([_vix(7404.2), _undated_pack(goal="Forecast the index.")]) == ""    # no grain named, nothing is guessed


def test_a_benchmark_range_around_the_wrong_level_is_carried_to_the_series_level():
    para = pq.market_sentence([_vix(15.5), _undated_pack()])
    assert "5,3" in para and "10,2" in para        # 7,404.2 x 0.72 and x 1.38, not 11 and 21
