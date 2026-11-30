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
