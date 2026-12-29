from prophet_agent.artifacts.report_content import _series_stamp


def test_a_table_from_a_measured_series_names_that_series_not_a_bare_measured():
    line = _series_stamp("UK CPI, ONS", "backtest_series")
    assert line == "Source: measured, computed by this run (backtest_series) from UK CPI, ONS."


def test_a_table_from_a_synthetic_series_is_labelled_synthetic_replay():
    line = _series_stamp("synthetic twin, seed 7", "forecast_report")
    assert line.startswith("Source: synthetic replay (synthetic twin, seed 7)")
    assert "measured" not in line


def test_a_series_with_no_recorded_source_says_so():
    line = _series_stamp("source not recorded", "scenario_forecast")
    assert "source is not recorded" in line
