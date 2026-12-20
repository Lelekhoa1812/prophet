"""Audit 2026-12-20, second battery (80 goals): currencies other than the big three, non-S&P indices, soft commodities, central bank
phrasing, 'property market' and a dozen places fell to the generic domain or to 'the economy'. Each row below was measured wrong."""
import pytest

from prophet_agent.research import driver_families as d


@pytest.mark.parametrize("goal,domain", [
    ("Forecast the Australian dollar against the yen", "currency"), ("Forecast Chinese yuan", "currency"),
    ("Forecast the Thai baht", "currency"), ("Forecast the Brazilian real", "currency"), ("Forecast Indian rupee against USD", "currency"),
    ("Forecast Korean won", "currency"), ("Forecast the Turkish lira", "currency"), ("Forecast the Mexican peso", "currency"),
    ("Forecast the South African rand", "currency"), ("Forecast the Swiss franc", "currency"), ("Forecast the US dollar index", "currency"),
    ("Forecast the VN-Index", "equity_index"), ("Forecast the DAX", "equity_index"), ("Forecast the Hang Seng", "equity_index"),
    ("Forecast the KOSPI", "equity_index"), ("Forecast the Nifty 50", "equity_index"), ("Forecast the Russell 2000", "equity_index"),
    ("Forecast coffee prices", "commodity"), ("Forecast cocoa prices", "commodity"), ("Forecast uranium price", "commodity"),
    ("Forecast OPEC production", "commodity"), ("Forecast Australian petrol prices", "commodity"), ("Forecast nickel", "commodity"),
    ("Forecast the Fed's next rate move", "policy_rate"), ("Forecast the Bank of England rate decision", "policy_rate"),
    ("Will the Reserve Bank cut rates", "policy_rate"), ("Forecast the Sydney property market in 2027", "housing"),
    ("Forecast the price of Apple stock", "single_stock"), ("Forecast the Amazon share price", "single_stock"),
])
def test_routed_to(goal, domain):
    assert d.detect(goal) == domain


@pytest.mark.parametrize("goal", [
    "Forecast monthly sales in dollars for our store", "Forecast the number of apple pies sold next month",
    "Forecast the meta game of chess", "Forecast warehouse stock levels for SKU 123", "Forecast how many games the team won",
    "Forecast real wages growth of our staff", "Forecast airline passenger numbers", "Forecast call centre volumes",
    "Forecast web traffic next quarter", "Forecast Australian dollar sales per store",
    "Forecast US dollar revenue of the subsidiary",
])
def test_ordinary_business_goals_are_not_taken_for_markets(goal):
    assert d.detect(goal) in ("general", "business_ops"), goal


@pytest.mark.parametrize("goal,place", [
    ("Forecast Thailand exports", "Thailand"), ("Forecast Turkey inflation", "Turkey"), ("Forecast Argentina inflation", "Argentina"),
    ("Forecast Mexico GDP", "Mexico"), ("Forecast South Africa unemployment", "South Africa"), ("Forecast Nigeria inflation", "Nigeria"),
    ("Forecast the Hang Seng", "Hong Kong"), ("Forecast Singapore GDP", "Singapore"), ("Forecast Swiss franc", "Switzerland"),
    ("Forecast electricity demand in Victoria", "Australia"), ("Forecast COVID admissions in NSW", "Australia"),
    ("Forecast Sydney rents", "Australia"), ("Forecast the Thai baht", "Thailand"), ("Forecast the Mexican peso", "Mexico"),
    ("Forecast the DAX", "Germany"), ("Forecast the KOSPI", "South Korea"),
])
def test_place(goal, place):
    assert d.place_of(goal) == place


@pytest.mark.parametrize("goal,domain,place", [
    ("Forecast AUD", "currency", "Australia"), ("Forecast the USD/VND exchange rate", "currency", "Vietnam"),
    ("Forecast EUR next quarter", "currency", "euro area"), ("Forecast the price of eggs in the US", "commodity", "United States"),
    ("Forecast the price of milk", "commodity", "the economy"), ("Forecast average weekly earnings", "inflation", "the economy"),
    ("dự báo tỷ lệ thất nghiệp Việt Nam", "labour_market", "Vietnam"), ("dự báo lạm phát Việt Nam", "inflation", "Vietnam"),
    ("dự báo lãi suất ngân hàng nhà nước", "policy_rate", "the economy"), ("dự báo tỷ giá USD/VND", "currency", "Vietnam"),
    ("dự báo giá vàng", "precious_metal", "the economy"), ("dự báo giá nhà Hà Nội", "housing", "Vietnam"),
    ("dự báo VN-Index chứng khoán", "equity_index", "Vietnam"), ("dự báo tăng trưởng GDP Việt Nam", "growth", "Vietnam"),
])
def test_more_phrasings(goal, domain, place):
    assert d.detect(goal) == domain and d.place_of(goal) == place, (d.detect(goal), d.place_of(goal))
