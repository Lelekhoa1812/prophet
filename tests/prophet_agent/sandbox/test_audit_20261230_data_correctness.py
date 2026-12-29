"""Audit 2026-12-30: partial edge periods in prepare_series, percent and dotted-thousands flags in to_number."""
from __future__ import annotations

import pandas as pd

from prophet_agent.sandbox import prophet_lib as pl


def _daily(start, end, value="10.0"):
    dates = pd.date_range(start, end, freq="D")
    return pd.DataFrame({"d": dates.strftime("%Y-%m-%d"), "v": [value] * len(dates)})


# ---- defect 1: a partial first or last period is not summed as a full one -------------------------------------------

def test_prepare_series_leaves_out_a_partial_last_month_and_says_so():
    s, rep = pl.prepare_series(_daily("2026-01-01", "2026-02-09"), value="v", time="d", freq="MS", agg="sum")
    assert list(s.values) == [310.0]
    assert any("2026-02-01" in n and "9" in n for n in rep["notes"]), rep["notes"]


def test_prepare_series_leaves_out_a_partial_first_month_and_says_so():
    s, rep = pl.prepare_series(_daily("2026-01-20", "2026-03-31"), value="v", time="d", freq="MS", agg="sum")
    assert list(s.values) == [280.0, 310.0]
    assert any("2026-01-01" in n and "12" in n for n in rep["notes"]), rep["notes"]


def test_prepare_series_keeps_a_partial_tail_when_trim_tail_is_false():
    s, rep = pl.prepare_series(_daily("2026-01-01", "2026-02-09"), value="v", time="d", freq="MS", agg="sum",
                               trim_tail=False)
    assert list(s.values) == [310.0, 90.0]
    assert not any("left out partial" in n for n in rep["notes"]), rep["notes"]


def test_prepare_series_does_not_drop_full_months():
    s, rep = pl.prepare_series(_daily("2026-01-01", "2026-03-31"), value="v", time="d", freq="MS", agg="sum")
    assert list(s.values) == [310.0, 280.0, 310.0]
    assert not any("partial" in n for n in rep["notes"]), rep["notes"]


def test_build_series_still_keeps_a_two_period_partial_month_as_before():
    # build_series keeps its own rule (three periods minimum); this pins that its behaviour did not change.
    s = pl.build_series(_daily("2026-01-01", "2026-02-09"), "v", "d", freq="MS", agg="sum")
    assert list(s.values) == [310.0, 90.0]


# ---- defect 3: percent signs mixed with plain numbers are reported, not silently read ------------------------------

def test_to_number_reports_plain_values_beside_percent_values():
    num, info = pl.to_number(pd.Series(["5%", "6", "7%"]))
    assert list(num.values) == [0.05, 6.0, 0.07]          # the parsed values are not changed
    assert info["percent_values"] == 2
    assert info["values_without_percent_sign"] == 1


def test_to_number_does_not_flag_when_every_value_has_a_percent_sign_or_none_does():
    _, all_pct = pl.to_number(pd.Series(["5%", "7%"]))
    _, no_pct = pl.to_number(pd.Series(["5", "6"]))
    assert "values_without_percent_sign" not in all_pct
    assert "values_without_percent_sign" not in no_pct


# ---- defect 4: dotted thousands are flagged as ambiguous, the way a lone comma is ----------------------------------

def test_to_number_flags_dotted_thousands_without_changing_the_values():
    num, info = pl.to_number(pd.Series(["1.234", "2.500", "7.400"]))
    assert list(num.values) == [1.234, 2.5, 7.4]
    assert info["dot_could_be_thousands"] == 3


def test_to_number_counts_only_the_three_digit_dotted_cells():
    num, info = pl.to_number(pd.Series(["1.234", "12.5", "0.75"]))
    assert list(num.values) == [1.234, 12.5, 0.75]
    assert info["dot_could_be_thousands"] == 1


def test_to_number_does_not_flag_ordinary_decimals_or_european_numbers():
    _, plain = pl.to_number(pd.Series(["1.5", "2.25", "10.0"]))
    _, euro = pl.to_number(pd.Series(["1.234,56", "2.500,10"]))
    assert "dot_could_be_thousands" not in plain
    assert "dot_could_be_thousands" not in euro
