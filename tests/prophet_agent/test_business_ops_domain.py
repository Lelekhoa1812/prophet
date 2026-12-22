"""Audit 2026-12-20: demand and operations goals (sales, inventory, call volumes, traffic, passengers, electricity load) fell to the
generic domain, whose families are mostly central bank, fiscal and geopolitical. They get a domain that researches demand, calendar,
promotions, capacity, competitors, customers and the weather, and still covers all five dimensions."""
import pytest

from prophet_agent.research import driver_families as d


@pytest.mark.parametrize("goal", [
    "Forecast monthly electricity demand in Victoria", "Forecast hospital bed demand", "Forecast SaaS monthly recurring revenue",
    "Forecast warehouse inventory demand for SKU 123", "Forecast call centre volumes", "Forecast airline passenger numbers",
    "Forecast the traffic on our website next quarter", "Forecast student enrolments at a university",
    "Forecast the number of apple pies sold next month", "Forecast tourist arrivals to Vietnam", "Forecast EV sales in Australia",
    "Forecast solar installations", "Forecast US retail sales", "Forecast Apple iPhone shipments",
    "Forecast monthly sales in dollars for our store", "Forecast the demand for widgets", "Forecast footfall in our shops",
    "Forecast weekly orders for the bakery", "Forecast subscriber churn", "Forecast restaurant bookings next month",
])
def test_business_and_operations_goals_route_to_business_ops(goal):
    assert d.detect(goal) == "business_ops", d.detect(goal)


@pytest.mark.parametrize("goal", [
    "Forecast the meta game of chess", "Forecast how many games the team won", "Forecast real wages growth of our staff",
    "Forecast the S&P 500", "Forecast US retail sales of gold bullion", "Forecast the RBA cash rate",
])
def test_markets_and_non_business_goals_keep_their_route(goal):
    assert d.detect(goal) != "business_ops"


def test_the_domain_is_complete_and_leaves_out_central_bank_noise():
    spec = d.DOMAINS["business_ops"]
    keys = {f["key"] for f in spec["families"]}
    assert {"demand_drivers", "seasonality_calendar", "pricing_promotions", "capacity_supply", "competition", "customer_behaviour",
            "weather_conditions"} <= keys
    assert "monetary_policy" not in keys and "fiscal_policy" not in keys
    assert set(("economic", "political", "geopolitical", "industrial", "social")) <= {d.dimension_of(k) for k in keys}
    p = d.plan("Forecast weekly orders for the bakery", "business_ops")
    assert "lanes" not in p and "minimum" not in p and all(f["queries"] for f in p["families"])
    assert "central bank" not in " ".join(q for f in p["families"] for q in f["queries"]).lower()
