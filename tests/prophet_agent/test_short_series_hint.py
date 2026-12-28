"""A backtest refused for a short series must say what would fit, so the planner can change the call instead of repeating it.

Panel round 20261228-131500 (GOLD): a 13-point monthly series, horizon 12; the same call was sent three times and the
mission stalled. The refusal named the minimum but not the longest horizon that fits or that a longer history is needed."""
import pytest

from prophet_agent.forecast.rolling import rolling_backtest


def test_refusal_names_the_longest_horizon_that_fits_and_asks_for_more_history():
    with pytest.raises(ValueError) as err:
        rolling_backtest([100.0 + i for i in range(13)], horizon=12, n_origins=3, season=1, engine=object())
    text = str(err.value)
    assert "horizon up to 2" in text
    assert "longer history" in text
