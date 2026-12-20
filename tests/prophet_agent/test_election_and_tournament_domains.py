"""Audit 2026-12-20: elections and tournament sports (cricket, tennis, golf, F1, Olympics) fell to the generic domain, whose families
(demand, price and supply) do not describe them. Each has its own researched domain; a football league keeps its own."""
import pytest

from prophet_agent.research import driver_families as d


@pytest.mark.parametrize("goal,domain", [
    ("Forecast the 2028 US presidential election winner", "election"),
    ("Forecast the Australian federal election result", "election"),
    ("Will Labour win the next UK general election", "election"),
    ("Forecast the referendum outcome", "election"),
    ("Who will be the next prime minister of Japan", "election"),
    ("Forecast the Senate majority after the midterms", "election"),
    ("Forecast polling averages for the French presidential race", "election"),
    ("Forecast the Ashes cricket series", "tournament_sport"),
    ("Forecast Wimbledon winner", "tournament_sport"),
    ("Forecast the Australian Open men's final", "tournament_sport"),
    ("Forecast the 2027 Formula 1 world champion", "tournament_sport"),
    ("Forecast the Masters golf tournament", "tournament_sport"),
    ("Forecast Olympic medal tally", "tournament_sport"),
    ("Forecast the Rugby World Cup", "tournament_sport"),
    ("Forecast the IPL title", "tournament_sport"),
    ("Forecast the Tour de France", "tournament_sport"),
    # unchanged routes
    ("Forecast the Premier League relegation battle", "sports_league"), ("Forecast the AFL premiership", "sports_league"),
    ("Forecast the NBA championship", "sports_league"), ("Forecast the RBA cash rate before the election", "policy_rate"),
    ("How will the election affect the S&P 500", "equity_index"), ("Forecast the Poll of polls for gold", "precious_metal"),
    ("Forecast the meta game of chess", "general"), ("Forecast the polling station queue length", "business_ops"),
])
def test_routed_to(goal, domain):
    assert d.detect(goal) == domain, d.detect(goal)


@pytest.mark.parametrize("domain", ["election", "tournament_sport"])
def test_domain_is_complete_and_all_five_dimensions_are_researched(domain):
    spec = d.DOMAINS[domain]
    assert len(spec["families"]) >= 8 and spec["benchmarks"]
    dims = {d.dimension_of(f["key"]) for f in spec["families"]}
    assert set(d.REQUIRED_DIMENSIONS) <= dims, set(d.REQUIRED_DIMENSIONS) - dims
    p = d.plan("Forecast " + domain, domain)
    assert p["lanes"] and all(f["queries"] for f in p["families"])


def test_an_election_is_researched_through_polls_and_markets_not_a_policy_rate():
    keys = {f["key"] for f in d.DOMAINS["election"]["families"]}
    assert {"polling", "electoral_system", "incumbency_economy", "turnout_demographics", "prediction_markets"} <= keys


def test_a_tournament_is_researched_through_strength_form_and_conditions():
    keys = {f["key"] for f in d.DOMAINS["tournament_sport"]["families"]}
    assert {"competitor_strength", "recent_form", "conditions", "draw_path", "market_prices", "availability"} <= keys
    text = " ".join(q for f in d.plan("Forecast Wimbledon winner", "tournament_sport")["families"] for q in f["queries"])
    assert "expected goals" not in text.lower() and "Wimbledon" in text


@pytest.mark.parametrize("goal,place", [("Forecast the French presidential race", "France"), ("Forecast Italy election", "Italy"),
                                        ("Forecast Russia sanctions", "Russia"), ("Forecast Ukraine GDP", "Ukraine"),
                                        ("Forecast Philippines inflation", "Philippines"), ("Forecast Poland GDP", "Poland")])
def test_more_places(goal, place):
    assert d.place_of(goal) == place


def test_each_tournament_family_with_no_dimension_rule_is_a_gap_of_its_own_like_a_league():
    gaps = d.dimension_gaps("tournament_sport", [])
    assert len(gaps) == len(d.DOMAINS["tournament_sport"]["families"]) or {g[0] for g in gaps} == set(d.REQUIRED_DIMENSIONS)
