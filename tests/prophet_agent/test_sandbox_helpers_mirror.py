"""Live AURATE (round 20261201-014432): `from prophet_stats import find_season` stalled the run; find_season lives in prophet_lib."""
import pytest

from prophet_agent.sandbox import prophet_lib, prophet_stats


def test_a_prophet_lib_helper_imported_from_prophet_stats_resolves():
    import numpy as np
    found = prophet_stats.find_season
    assert callable(found) and found.__name__ == "find_season"
    wave = np.sin(2 * np.pi * np.arange(96) / 12) + 0.01 * np.arange(96)
    assert found(wave, candidates=(12,))["strongest_lag"] == 12
    assert prophet_lib.find_season(wave, candidates=(12,))["strongest_lag"] == 12


def test_a_name_in_neither_module_raises_attribute_error_naming_both():
    with pytest.raises(AttributeError, match="neither has prophet_lib"):
        prophet_stats.no_such_helper


def test_save_series_takes_a_frame_with_one_value_column_and_a_date_column(tmp_path):
    """Live AUUNEMP (round 20261201-041555): save_series(series_df) failed with "could not convert string to float: 'time'"."""
    import json

    import pandas as pd
    frame = pd.DataFrame({"time": ["2026-01", "2026-02", "2026-03", "2026-04"], "value": [4.1, 4.2, 4.0, 4.3]})
    path = tmp_path / "s.json"
    prophet_lib.save_series(frame, str(path), freq="MS", name="u")
    saved = json.loads(path.read_text())
    assert saved["series"] == [4.1, 4.2, 4.0, 4.3] and saved["dates"][0] == "2026-01-01" and saved["name"] == "u"
    with pytest.raises(ValueError, match="pass one column"):
        prophet_lib.save_series(pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]}), str(path))


def test_prepare_series_takes_a_dict_of_equal_length_columns():
    """Live SPX (round 20261201-041555): prepare_series({'dates': [...], 'values': [...]}) failed on list.astype and stalled."""
    data = {"dates": [f"2026-{m:02d}-01" for m in range(1, 9)], "values": [float(i) for i in range(1, 9)]}
    series, report = prophet_lib.prepare_series(data, value="values", time="dates", freq="MS")
    assert len(series) == 8 and float(series.iloc[-1]) == 8.0
    with pytest.raises(ValueError, match="equal length"):
        prophet_lib.prepare_series({"dates": ["2026-01-01", "2026-02-01"], "values": [1.0]}, value="values", time="dates")


def test_changepoints_reads_period_one_as_no_season():
    # Round 20261201-105237 (AURATE): period=1 ("no seasonality") raised twice and the run stalled on it.
    import numpy as np
    from prophet_agent.sandbox import prophet_stats as ps
    x = np.r_[np.zeros(40), np.ones(40) * 5] + np.random.default_rng(0).normal(0, 0.1, 80)
    with_one, _ = ps.changepoints(x, min_size=10, period=1)
    without, _ = ps.changepoints(x, min_size=10)
    assert [c["index"] for c in with_one] == [c["index"] for c in without] == [40]
