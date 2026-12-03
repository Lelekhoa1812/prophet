"""VN Unemployment notebook (2026-11-27): 23 sandbox cells failed. The repairs: pandas 3 offset aliases, no weekday-closure
check on a grid coarser than a day, no interpolation of a series that is mostly empty, and errors that name the next step."""
import pandas as pd
import pytest

from prophet_agent.sandbox import prophet_lib as pl
from prophet_agent.tools import sandbox_tool as st


@pytest.mark.parametrize("old, new", [("A", "YE"), ("Y", "YE"), ("A-DEC", "YE-DEC"), ("Y-DEC", "YE-DEC"), ("Q", "QE"),
                                      ("M", "ME"), ("2M", "2ME"), ("H", "h"), ("T", "min"), ("S", "s"), ("MS", "MS"),
                                      ("D", "D"), ("W-MON", "W-MON")])
def test_legacy_offset_aliases_map_to_the_ones_pandas_accepts(old, new):
    assert pl.freq_alias(old) == new
    pd.tseries.frequencies.to_offset(pl.freq_alias(old))


def _annual(years, values):
    return pd.DataFrame({"y": [str(y) for y in years], "v": [str(v) for v in values]})


def test_an_annual_series_prepares_with_a_legacy_alias_and_no_closed_day_error():
    s, _ = pl.prepare_series(_annual(range(2000, 2024), [1 + i / 10 for i in range(24)]), "v", "y", freq="A")
    assert len(s) == 24


def test_five_annual_points_over_twenty_four_years_are_not_interpolated_into_a_series():
    df = _annual([1997, 1998, 2009, 2019, 2020], [2.9, 2.3, 2.6, 2.0, 2.1])
    with pytest.raises(ValueError, match="only 5 of 24 periods"):
        pl.prepare_series(df, "v", "y", freq="YE")
    with pytest.raises(ValueError, match="search_open_data"):
        pl.build_series(df, "v", "y", freq="A", fill="interpolate")


def test_a_series_with_a_few_gaps_still_fills_them():
    years = [y for y in range(2000, 2024) if y not in (2005, 2006, 2015)]
    s, rep = pl.prepare_series(_annual(years, [1.0 + i for i in range(len(years))]), "v", "y", freq="YE")
    assert len(s) == 24 and s.notna().all()


def _result(stderr="", stdout="", ok=False):
    return {"ok": ok, "run_id": "nope", "stdout": stdout, "stderr": stderr, "outputs": [], "timed_out": False}


def test_sandbox_errors_name_the_next_correct_step():
    net = st.observe(_result("PermissionError: network access is blocked in the sandbox"))
    assert "download_web_data" in net["hint"]
    req = st.observe(_result("ModuleNotFoundError: No module named 'requests'"))
    assert "download_open_data" in req["hint"]
    freq = st.observe(_result("ValueError: Invalid frequency: A. Did you mean Y?"))
    assert "'YE'" in freq["hint"]
    missing = st.observe(_result("FileNotFoundError: [Errno 2] No such file or directory: 'in/carried/web_research.json'"))
    assert "carry=" in missing["hint"] and "download_web_data" in missing["hint"]


def test_a_cell_that_caught_the_network_refusal_is_not_read_as_a_success():
    out = st.observe(_result(stdout="Error: <urlopen error network access is blocked in the sandbox>", ok=True))
    assert out["blocked"] is True and "download_web_data" in out["hint"]


def test_disaggregation_keeps_every_published_average_and_says_it_is_derived():
    import numpy as np
    q = [2.2, 2.3, 2.25, 2.1]
    x, rep = pl.disaggregate(q, 3)
    assert x.size == 12 and np.allclose(x.reshape(4, 3).mean(axis=1), q)
    assert rep["label"].startswith("derived") and rep["max_constraint_error"] < 1e-9
    flat, _ = pl.disaggregate([5.0, 5.0, 5.0], 3)
    assert np.allclose(flat, 5.0), "a flat published series stays flat"


def test_disaggregation_of_a_flow_keeps_the_sums_and_follows_an_indicator():
    import numpy as np
    x, rep = pl.disaggregate([90.0, 120.0], 3, kind="sum", indicator=[1, 1, 1, 1, 1, 1])
    assert np.allclose(x.reshape(2, 3).sum(axis=1), [90.0, 120.0]) and "proportional" in rep["method"]
    with pytest.raises(ValueError, match="positive values"):
        pl.disaggregate([1.0, 2.0], 3, indicator=[1, 1, 1])
    with pytest.raises(ValueError, match="factor"):
        pl.disaggregate([1.0, 2.0], 1)


@pytest.mark.parametrize("cells, expected, flag", [
    (["0,123", "1,5"], [0.123, 1.5], None),            # a comma after a lone 0 is never a thousands mark
    (["12,3456"], [12.3456], None),                    # nor one before a group that is not three digits
    (["1,234", "12,5"], [1.234, 12.5], None),           # the column writes decimal commas, so 1,234 is 1.234
    (["1,234", "2,000"], [1234.0, 2000.0], "comma_could_be_decimal"),   # no evidence: thousands, and said so
    (["1,234.5", "2,000"], [1234.5, 2000.0], None),     # a comma before a point: thousands marks
    (["1,234,567"], [1234567.0], None),
])
def test_decimal_commas_are_read_by_what_the_comma_can_be(cells, expected, flag):
    """Code-generation audit (2026-11-27): '0,123' was read as 123."""
    values, info = pl.to_number(pd.Series(cells))
    assert list(values) == pytest.approx(expected)
    assert (flag in info) if flag else "comma_could_be_decimal" not in info


@pytest.mark.parametrize("cells, expected", [
    (["2026 Q3", "Q4 2026", "2027-Q1", "2027Q2", "q3 2027"],
     ["2026-07-01", "2026-10-01", "2027-01-01", "2027-04-01", "2027-07-01"]),
    (["2024M03", "2024-M12"], ["2024-03-01", "2024-12-01"]),
])
def test_quarter_labels_and_sdmx_month_codes_parse_to_the_period_start(cells, expected):
    """Code-generation audit (2026-11-27): 'Q3 2026' parsed to NaT and the row was dropped without a word."""
    dates, _ = pl.to_datetime(pd.Series(cells))
    assert [str(d.date()) for d in dates] == expected


def test_a_date_format_that_the_strings_do_not_match_gets_the_next_step():
    # Round 20261203-200750 (EPL): '%d/%m/%Y' on '21/08/2026 20:00' failed in a dozen cells and ended as a stall.
    err = ('ValueError: unconverted data remains when parsing with format "%d/%m/%Y": " 20:00". You might want to try:\n'
           "    - passing `format='mixed'`, and the format will be inferred for each element individually.")
    hint = st.observe(_result(err))["hint"]
    assert "dayfirst=True" in hint and "%H:%M" in hint
    other = st.observe(_result('ValueError: time data "x" doesn\'t match format "%Y-%m-%d", at position 0'))
    assert "dayfirst=True" in other["hint"]
    assert "hint" not in st.observe(_result("ZeroDivisionError: division by zero"))


def test_a_cell_that_prints_its_own_not_found_and_exits_names_the_next_step():
    """Gold round 20261204-010329: 'ERROR: Gold column not found in row 1' came back from 10 identical cells."""
    out = st.observe(_result(stdout="Shape: (804, 89)\n\nRow 1 (commodity names):\nERROR: Gold column not found in row 1\n", ok=False))
    assert "list(df.columns)" in out["hint"]
    assert "hint" not in st.observe(_result(stdout="Shape: (804, 89)\n", ok=False))
    assert "hint" not in st.observe(_result(stdout="ERROR: Gold column not found in row 1\n", ok=True))


def test_a_scan_of_an_empty_date_column_says_where_a_loaded_series_keeps_its_dates():
    """Gold round 20261204-082930: dates taken from a series attribute that does not exist were all None; the scan said only that no row
    had a readable time, and the same frame was rebuilt ten times until the run stalled."""
    from prophet_agent.sandbox import prophet_scan as sc
    df = pd.DataFrame({"date": [None] * 12, "value": [float(i) for i in range(12)]})
    res = sc.scan(df, time_col="date", value_col="value")
    blocker = next(f for f in res["findings"] if f["id"] == "schema.no_valid_rows")
    assert blocker["evidence"].get("time_column_empty") is True
    assert "s.index" in blocker["decision_needed"] and "pl.load_series" in blocker["decision_needed"]
    unreadable = pd.DataFrame({"date": ["not a date"] * 12, "value": [float(i) for i in range(12)]})
    other = next(f for f in sc.scan(unreadable, time_col="date", value_col="value")["findings"] if f["id"] == "schema.no_valid_rows")
    assert "s.index" not in other["decision_needed"]
