"""Audit 2026-12-20, fourth battery: 'flu season severity' was read as a football league, tax revenue as a shop's sales, and budget
deficits, rainfall, epidemics, freight rates and horse races fell to the generic domain."""
import pytest

from prophet_agent.research import driver_families as d


@pytest.mark.parametrize("goal,domain", [
    ("Forecast flu season severity", "nature_health"), ("Forecast COVID cases", "nature_health"),
    ("Forecast the rainfall in Queensland", "nature_health"), ("Forecast global temperature anomaly 2027", "nature_health"),
    ("Forecast the number of bushfires", "nature_health"), ("Forecast El Niño strength next summer", "nature_health"),
    ("Forecast COVID hospital admissions in NSW", "nature_health"), ("Forecast dengue outbreaks in Vietnam", "nature_health"),
    ("Forecast the tax revenue of Australia", "public_finance"), ("Forecast government budget deficit", "public_finance"),
    ("Forecast national debt of Japan", "public_finance"), ("Forecast US debt-to-GDP", "public_finance"),
    ("Forecast sovereign credit rating of Italy", "public_finance"),
    ("Forecast container shipping rates", "commodity"), ("Forecast the Baltic Dry Index", "commodity"), ("Forecast freight rates", "commodity"),
    ("Forecast the Melbourne Cup", "tournament_sport"), ("Forecast the horse race result", "tournament_sport"),
    ("Forecast the Eurovision winner", "awards"),
    ("Forecast box office for the next Avengers", "business_ops"), ("Forecast cloud computing spend", "business_ops"),
    ("Forecast the AI chip market size", "business_ops"), ("Forecast delivery times", "business_ops"),
    # football seasons stay with the league domain
    ("Forecast the 2026/27 season table", "sports_league"), ("Forecast the Premier League season", "sports_league"),
    ("Forecast the regular season record of the Lakers", "sports_league"), ("Forecast EPL title winner 2026/27", "sports_league"),
])
def test_routed_to(goal, domain):
    assert d.detect(goal) == domain, d.detect(goal)


@pytest.mark.parametrize("domain", ["public_finance", "nature_health"])
def test_domain_is_complete_and_covers_all_five_dimensions(domain):
    spec = d.DOMAINS[domain]
    assert len(spec["families"]) >= 8 and spec["benchmarks"]
    assert set(("economic", "political", "geopolitical", "industrial", "social")) <= {d.dimension_of(f["key"]) for f in spec["families"]}
    p = d.plan("Forecast " + domain, domain)
    assert "lanes" not in p and "minimum" not in p and all(f["queries"] for f in p["families"])


def test_a_weather_or_epidemic_goal_is_not_researched_through_a_central_bank():
    text = " ".join(q for f in d.plan("Forecast the rainfall in Queensland", "nature_health")["families"] for q in f["queries"]).lower()
    assert "central bank" not in text and "queensland" in text


def test_public_finance_is_researched_through_receipts_spending_and_debt_costs():
    keys = {f["key"] for f in d.DOMAINS["public_finance"]["families"]}
    assert {"receipts_tax_base", "spending_commitments", "debt_service_yields", "fiscal_rules_politics"} <= keys
