"""A search for Australian unemployment names the ABS Labour Force series before any catalogue match."""


def test_australian_unemployment_search_names_the_abs_labour_force_series_first():
    from prophet_agent.opendata import catalogue

    for q in ("Australian unemployment rate", "unemployment rate in Australia", "Australia labour force"):
        hint = next(h for h in catalogue.direct_sources(q) if h["source"] == "abs_sdmx")
        assert hint["call"]["args"]["params"] == {"flow": "ABS,LF,1.0.0", "key": "M13.3.1599.20.AUS.M"}
    assert not [h for h in catalogue.direct_sources("Viet Nam unemployment rate") if h["source"] == "abs_sdmx"]
    assert not [h for h in catalogue.direct_sources("Australian gold exports") if h["source"] == "abs_sdmx"]
