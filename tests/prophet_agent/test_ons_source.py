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


@pytest.mark.parametrize("bad", ["L55O", "MM23", "https://api.ons.gov.uk/v1/datasets/mm23/timeseries/L55O/data",
                                 "cpih01/time-series/1/observations?geography=K02000001"])
def test_a_refusal_shows_the_form_that_is_accepted(bad):
    # Live INFL_UK run 4 (2026-12-22): the agent sent eight different guesses (a series id, a dataset id, api.ons.gov.uk
    # URLs) and each got "is not a valid ONS path" with nothing to correct it by; the source was never read in 41 minutes.
    with pytest.raises(ValueError) as exc:
        sources.build_url("ons_timeseries", {"uri": bad})
    text = str(exc.value)
    assert UK_CPI in text, text
    assert "www.ons.gov.uk" in text, text


@pytest.mark.parametrize("given", [
    "https://www.ons.gov.uk" + UK_CPI,
    "http://www.ons.gov.uk" + UK_CPI,
    "https://www.ons.gov.uk" + UK_CPI + "/data",
    "https://www.ons.gov.uk" + UK_CPI + "?referrer=search",
])
def test_a_pasted_ons_page_address_is_reduced_to_its_path(given):
    assert sources.build_url("ons_timeseries", {"uri": given}) == "https://www.ons.gov.uk/generator?format=csv&uri=" + UK_CPI


def test_only_the_ons_site_itself_is_reduced():
    for other in ("https://www.ons.gov.uk.evil.example" + UK_CPI, "https://evil.example/www.ons.gov.uk" + UK_CPI):
        with pytest.raises(ValueError):
            sources.build_url("ons_timeseries", {"uri": other})


def test_the_licence_row_exists_for_ons():
    text = (ROOT / "docs" / "prophet" / "DATASET_LICENCES.md").read_text(encoding="utf-8")
    assert re.search(r"^\| `ons` \|", text, re.M), "docs/prophet/DATASET_LICENCES.md needs an `ons` row"
    assert sources.get("ons_timeseries").licence_key == "ons"
