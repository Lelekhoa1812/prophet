"""ONS open data (UK CPI, series D7G7 in dataset MM23), added 2026-12-20 after the UK inflation run found no UK CPI source.
The ONS generator returns the CSV; the timeseries /data route returns JSON, so only the generator is registered."""
import re
from pathlib import Path

import pytest

from prophet_agent.opendata import sources

ROOT = Path(__file__).resolve().parents[2]
UK_CPI = "/economy/inflationandpriceindices/timeseries/d7g7/mm23"


def test_the_ons_url_is_the_generator_csv_for_a_timeseries_path():
    url = sources.build_url("ons_timeseries", {"uri": UK_CPI})
    assert url == "https://www.ons.gov.uk/generator?format=csv&uri=" + UK_CPI, url


@pytest.mark.parametrize("bad", ["https://evil.example/x", "../etc/passwd", "/a", "/economy/x y", "economy/x"])
def test_a_uri_that_is_not_a_plain_ons_path_is_refused(bad):
    assert "ons_timeseries" in sources.SOURCES, "the ONS source must be registered"
    with pytest.raises(ValueError):
        sources.build_url("ons_timeseries", {"uri": bad})


def test_the_licence_row_exists_for_ons():
    text = (ROOT / "docs" / "prophet" / "DATASET_LICENCES.md").read_text(encoding="utf-8")
    assert re.search(r"^\| `ons` \|", text, re.M), "docs/prophet/DATASET_LICENCES.md needs an `ons` row"
    assert sources.get("ons_timeseries").licence_key == "ons"
