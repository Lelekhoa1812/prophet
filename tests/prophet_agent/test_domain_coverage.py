"""Audit 2026-12-20: 14 of 29 plausible forecast goals fell into the 'general' domain (inflation, growth, bond yields, house
prices, crypto), a commodity forecast had no political family, 'social' meant only market sentiment (no households, demography or
public mood), and Germany, Canada, India and others resolved to 'the economy'."""
import pytest

from prophet_agent.research import driver_families as d


@pytest.mark.parametrize("goal,domain", [
    ("Forecast Australian CPI inflation for the next 4 quarters", "inflation"),
    ("Forecast UK inflation", "inflation"),
    ("Forecast Australian wage growth", "inflation"),
    ("Forecast Australia GDP growth 2027", "growth"),
    ("Forecast US recession probability", "growth"),
    ("Forecast US 10-year Treasury yield", "bond_yield"),
    ("Forecast Australian government bond yields", "bond_yield"),
    ("Forecast Sydney house prices", "housing"),
    ("Forecast housing starts in the United States", "housing"),
    ("Forecast Bitcoin price end of 2027", "crypto"),
    ("Forecast Ethereum", "crypto"),
    ("Forecast Tesla stock price", "single_stock"),
    ("Forecast the share price of BHP", "single_stock"),
    ("Forecast NVDA in 12 months", "single_stock"),
    ("Forecast Nvidia revenue", "single_stock"),
    ("Forecast the Commonwealth Bank share price", "single_stock"),
    # existing routes must not move
    ("Forecast the RBA cash rate", "policy_rate"),
    ("Forecast Fed funds rate", "policy_rate"),
    ("Forecast US unemployment rate", "labour_market"),
    ("Forecast Gold price", "precious_metal"),
    ("Forecast the S&P 500", "equity_index"),
    ("Forecast AUD/USD", "currency"),
    ("Forecast the Brent oil price", "commodity"),
    ("Premier League title race", "sports_league"),
    ("Forecast the meta game of chess", "general"),
])
def test_goal_is_routed_to_its_domain(goal, domain):
    assert d.detect(goal) == domain


@pytest.mark.parametrize("goal,place", [
    ("Forecast the unemployment rate of Germany", "Germany"), ("Forecast Canada inflation", "Canada"),
    ("Forecast New Zealand house prices", "New Zealand"), ("Forecast India GDP growth", "India"),
    ("Forecast South Korea exports", "South Korea"), ("Forecast Brazil inflation", "Brazil"),
    ("Forecast Indonesia GDP", "Indonesia"), ("Forecast Australia GDP", "Australia"),
])
def test_place_is_named(goal, place):
    assert d.place_of(goal) == place


def _strict_dimension(key):
    if key in d.DIMENSION:
        return d.DIMENSION[key]
    for word, dim in d._OTHER_DIMENSION:
        if word in key:
            return dim
    return None


@pytest.mark.parametrize("domain", [n for n in d.DOMAINS if n != "sports_league"])
def test_every_non_sports_domain_has_a_family_for_every_dimension(domain):
    have = {_strict_dimension(f["key"]) for f in d.DOMAINS[domain]["families"]}
    assert not [x for x in ("economic", "political", "geopolitical", "industrial", "social") if x not in have]


MACRO = ("single_stock", "policy_rate", "labour_market", "inflation", "growth", "housing", "equity_index", "currency", "general")


@pytest.mark.parametrize("domain", MACRO)
def test_macro_domains_research_society_not_only_sentiment(domain):
    keys = [f["key"] for f in d.DOMAINS[domain]["families"]]
    assert "social_conditions" in keys
    fam = next(f for f in d.DOMAINS[domain]["families"] if f["key"] == "social_conditions")
    text = (fam["what"] + " ".join(fam["data"])).lower()
    for word in ("household", "migration", "strike", "public"):
        assert word in text
    assert d.DIMENSION["social_conditions"] == "social"


@pytest.mark.parametrize("domain", ["inflation", "growth", "bond_yield", "housing", "crypto", "single_stock"])
def test_new_domain_is_complete(domain):
    spec = d.DOMAINS[domain]
    assert len(spec["families"]) >= 8 and spec["benchmarks"]
    p = d.plan("Forecast " + domain, domain)
    assert "lanes" not in p and "minimum" not in p and all(f["queries"] for f in p["families"])


@pytest.mark.parametrize("goal", [
    "Forecast Australian CPI inflation", "Forecast Australia GDP growth", "Forecast US 10-year Treasury yield",
    "Forecast Sydney house prices", "Forecast Bitcoin price"])
def test_goals_of_the_new_domains_are_read_as_levels_not_flows(goal):
    from prophet_agent.runtime import contracts
    assert contracts._level_domain(goal)


def test_positive_price_levels_are_modelled_in_logs_and_rates_are_candidates_for_mean_reversion():
    from prophet_agent.forecast import candidates as cd
    assert {"housing", "crypto", "single_stock"} <= set(cd.LEVEL_LOG_DOMAINS)
    assert {"inflation", "growth", "bond_yield"} <= set(cd.MEAN_REVERTING)
    assert "inflation" not in cd.LEVEL_LOG_DOMAINS and "bond_yield" not in cd.LEVEL_LOG_DOMAINS  # rates can be zero or negative


NEW = ["inflation", "growth", "bond_yield", "housing", "crypto", "single_stock"]


def test_new_domains_are_held_to_the_same_blocking_gates_as_the_old_ones():
    from prophet_agent.runtime import goal as g, prediction_quality as pq
    from prophet_agent.tools import report_tool  # noqa: F401  (imported to prove it still loads)
    assert set(NEW) <= set(pq.DRIVEN_DOMAINS)
    assert {"housing", "crypto", "single_stock"} <= set(pq._PRICE_DOMAINS)
    assert set(NEW) <= set(g.LEVEL_DOMAINS)


@pytest.mark.parametrize("domain", NEW)
def test_the_harness_driver_scan_has_series_for_each_gated_domain(domain):
    from prophet_agent.opendata import driver_series as ds
    old_ids = {c["id"] for dom in ("labour_market", "policy_rate", "precious_metal", "equity_index", "currency", "commodity")
               for lst in ds.CANDIDATES[dom].values() for c in lst}
    for place in (None, "Australia", "United States"):
        rows = ds.candidates(domain, place)
        assert len(rows) >= 6 and len({r["id"] for r in rows}) == len(rows)
        assert len({r["family"] for r in rows}) >= 4
        # only series already fetched live in earlier missions: no id is added unverified
        assert {r["id"] for r in rows} <= old_ids
        known = {f["key"] for f in d.DOMAINS[domain]["families"]}
        assert {r["family"] for r in rows} <= known, {r["family"] for r in rows} - known


def test_the_report_widens_the_band_in_logs_for_housing_and_crypto():
    import inspect
    from prophet_agent.tools import report_tool
    src = inspect.getsource(report_tool)
    assert '"housing"' in src and '"crypto"' in src and '"single_stock"' in src


def test_an_index_or_a_market_goal_is_not_taken_for_a_single_stock():
    for goal in ("Forecast the S&P 500", "Forecast the ASX 200", "Will the stock market fall", "Forecast the Nasdaq", "Forecast US equities"):
        assert d.detect(goal) == "equity_index", goal


def test_a_single_stock_is_researched_through_its_company_not_an_index():
    keys = {f["key"] for f in d.DOMAINS["single_stock"]["families"]}
    assert {"company_earnings", "industry_cycle", "analyst_revisions", "competition", "balance_sheet"} <= keys
    text = " ".join(q for f in d.plan("Forecast Tesla stock price", "single_stock")["families"] for q in f["queries"])
    assert "S&P 500" not in text and "Tesla" in text
