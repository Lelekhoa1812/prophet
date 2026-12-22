"""A cycle is reported only when the place in the period explains the level.

RETAIL (2026-12-23): seasonally adjusted retail turnover was said to repeat every 4 months, strength 0.74, on changes whose
correlation at 4 months is 0.12. The finish the judge had accepted was refused for a forecast that "lost the cycle". Synthetic series."""
import numpy as np

from prophet_agent.forecast.health import measured_period


def _found(noise):
    rng = np.random.default_rng(1)
    walks = (100 + np.cumsum(rng.normal(0.3, 1, 172)) + rng.normal(0, noise, 172) for _ in range(200))
    return sum(measured_period(w)[0] is not None for w in walks) / 200


def test_a_walk_with_no_cycle_is_not_given_one():
    assert _found(0.0) <= 0.08


def test_a_noisy_walk_is_not_given_one_either():
    assert _found(1.0) <= 0.08, "28 in 100 before; choose_season itself is set to 5"


def test_a_real_cycle_outside_the_usual_lags_is_still_found():
    t = np.arange(600)
    x = 50 + 10 * np.sin(2 * np.pi * t / 40) + np.random.default_rng(2).normal(0, 3, 600)
    assert measured_period(x)[0] == 40
