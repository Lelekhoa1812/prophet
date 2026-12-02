"""prepare_series finds the date column of a reset-index frame, or names the columns it has.

Motivation vs Logic
Motivation: live GOLD (round 20261203-014253) called prepare_series(s.reset_index(), value=..., time='date'); the frame's date
column was called "index", the call raised a bare KeyError: 'date' four times in a row, and the cell was stopped as a repeat.
Logic: when `time` is not a column, the dates in a DatetimeIndex or in the table's single datetime column are the time column;
otherwise the error lists the columns the table has.
"""
from __future__ import annotations

import pandas as pd
import pytest

from prophet_agent.sandbox import prophet_lib as pl


def _series() -> pd.Series:
    return pd.Series([float(i) for i in range(24)], index=pd.date_range("2024-01-31", periods=24, freq="ME"), name="gold")


def test_a_reset_index_frame_with_an_unnamed_date_column_is_a_table_with_dates():
    frame = _series().reset_index()                    # columns: index, gold
    prepared, report = pl.prepare_series(frame, value="gold", time="date", freq="ME", agg="last")
    assert len(prepared) == 24 and float(prepared.iloc[-1]) == 23.0


def test_a_datetime_index_is_the_time_column():
    frame = _series().to_frame()
    prepared, _ = pl.prepare_series(frame, value="gold", time="date", freq="ME", agg="last")
    assert len(prepared) == 24


def test_a_missing_column_is_named_with_the_columns_the_table_has():
    frame = pd.DataFrame({"when": ["a", "b"], "price": [1.0, 2.0]})
    with pytest.raises(ValueError, match=r"no column 'date'.*\['when', 'price'\]"):
        pl.prepare_series(frame, value="price", time="date", freq="ME")
    with pytest.raises(ValueError, match="no column 'cost'"):
        pl.prepare_series(frame, value="cost", time="when", freq="ME")
