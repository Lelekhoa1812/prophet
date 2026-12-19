"""Aligning a source run's current series with the history a stored forecast started from.

The new values after that history are the actuals for the forecast's steps. A history that changed since the forecast was
made, a source that got shorter, or a forecast stored before the history length was recorded is refused, not guessed at."""
from __future__ import annotations

from prophet_agent.forecast.tracking import aligned_actuals, history_digest

HISTORY = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]


def _stored(h=4, history=HISTORY):
    return {"point": [5.0] * h, "history_length": len(history), "history_sha256": history_digest(history),
            "last_observed": {"value": history[-1]}}


def test_values_after_the_history_become_the_actuals_padded_to_the_horizon():
    cur = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    out = aligned_actuals(_stored(h=4), cur)
    assert out == {"trackable": True, "reason": None, "new_steps": 2, "actuals": [7.0, 8.0, None, None]}


def test_no_new_values_is_trackable_with_no_actuals_yet():
    cur = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    out = aligned_actuals(_stored(h=4), cur)
    assert out["trackable"] is True and out["new_steps"] == 0 and out["actuals"] == [None] * 4


def test_a_value_that_is_not_finite_is_an_unknown_actual():
    cur = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, float("nan")]
    out = aligned_actuals(_stored(h=4), cur)
    assert out["actuals"] == [7.0, None, None, None]


def test_a_history_revised_since_the_forecast_is_refused():
    cur = [1.0, 2.0, 3.0, 4.0, 5.0, 9.0, 7.0, 8.0]          # the value at the history's end changed
    out = aligned_actuals(_stored(h=4), cur)
    assert out["trackable"] is False and out["actuals"] is None
    assert "changed" in out["reason"]


def test_a_revision_earlier_in_the_history_is_refused_too():
    cur = [1.0, 99.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]         # only the first value changed; the last still matches
    out = aligned_actuals(_stored(h=4), cur)
    assert out["trackable"] is False and "changed" in out["reason"]


def test_a_source_shorter_than_the_history_is_refused():
    out = aligned_actuals(_stored(h=4), [1.0, 2.0, 3.0])
    assert out["trackable"] is False and "shorter" in out["reason"]


def test_a_forecast_stored_before_the_history_length_was_recorded_is_refused():
    stored = {"point": [5.0] * 4, "history_length": 6, "last_observed": {"value": 6.0}}
    out = aligned_actuals(stored, [1.0] * 8)
    assert out["trackable"] is False and "before tracking" in out["reason"]


def test_a_non_finite_value_is_not_counted_as_an_arrived_step():
    # The step after the history has no value (NaN), so it has not produced an actual. The count must match the actuals
    # the drift check can score, or the panel says "3 of 3 arrived" while the drift check says "2 of 3 have happened".
    cur = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, float("nan"), 8.0, 9.0]
    out = aligned_actuals(_stored(h=4), cur)
    assert out["actuals"] == [None, 8.0, 9.0, None]
    assert out["new_steps"] == sum(1 for v in out["actuals"] if v is not None) == 2


def test_only_non_finite_new_values_means_no_arrivals():
    cur = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, float("nan")]
    out = aligned_actuals(_stored(h=4), cur)
    assert out["new_steps"] == 0 and out["actuals"] == [None] * 4
