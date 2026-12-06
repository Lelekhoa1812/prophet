"""Panel round 20261207-022637 (SPX): save_series(values=, measure=) died on an unexpected keyword, eight times in a row."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "prophet_agent" / "sandbox"))
import prophet_lib as pl  # noqa: E402

DATES = ["2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01"]


def test_values_alias_and_measure_unit_land_in_provenance(tmp_path):
    out = tmp_path / "s.json"
    pl.save_series(values=[1.0, 2.0, 3.0, 4.0], path=str(out), dates=DATES, name="x", measure="index points", unit="pts",
                   provenance={"origin": "retrieved", "source_name": "n", "sources": []})
    data = json.loads(out.read_text())
    assert data["series"] == [1.0, 2.0, 3.0, 4.0]
    assert data["provenance"]["measure"] == "index points" and data["provenance"]["unit"] == "pts"


def test_series_and_values_together_refused(tmp_path):
    with pytest.raises(ValueError, match="same argument"):
        pl.save_series([1.0], values=[2.0], path=str(tmp_path / "s.json"))


def test_no_numbers_refused_with_a_hint(tmp_path):
    with pytest.raises(ValueError, match="needs the numbers"):
        pl.save_series(path=str(tmp_path / "s.json"))


def test_series_shape_hint_on_keyerror_series():
    from prophet_agent.tools.sandbox_tool import SERIES_SHAPE_HINT, _error_hint
    assert _error_hint({"stderr": "...\nKeyError: 'series'\n", "stdout": ""}) == SERIES_SHAPE_HINT
    assert _error_hint({"stderr": "AttributeError: 'float' object has no attribute 'get'", "stdout": "Keys: ['series']"}) == SERIES_SHAPE_HINT
    assert _error_hint({"stderr": "KeyError: 'other'", "stdout": ""}) is None
