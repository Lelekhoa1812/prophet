"""A backtest refused for a short series names the longest horizon that still fits and asks for more history.

Handoff 2026-12-28, round6: the old refusal said only that the series was too short, so the planner retried the same
horizon. The hint is the repair the next call can actually make.
"""
import numpy as np
import pytest

from prophet_agent.forecast.rolling import MIN_HISTORY, rolling_backtest


class StubEngine:
    def forecast_batch(self, series, horizon):
        raise AssertionError("a refused short series must not call the engine")


def test_a_short_series_refusal_names_the_longest_horizon_that_fits_and_asks_for_more_history():
    x = np.arange(20, dtype=float)
    with pytest.raises(ValueError, match="too short to backtest") as err:
        rolling_backtest(x, 12, engine=StubEngine())
    text = str(err.value)
    longest = (20 - MIN_HISTORY) // 2
    assert f"longest horizon that fits is {longest}" in text
    assert "more history" in text
