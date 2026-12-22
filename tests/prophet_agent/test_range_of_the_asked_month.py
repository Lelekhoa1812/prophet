"""A repair never replaces a right figure (HOUSING, 2026-12-23): the asked month's stored range stands, and a house price is not
set beside the cash rate as a percentage."""
from prophet_agent.runtime import prediction_quality as pq

LOW, HIGH = [1285333.0, 1245794.0, 1231309.0], [1537482.0, 1626377.0, 1649212.0]
POINT = [1414082.0, 1442245.0, 1449286.0]


def _pack(point=POINT, low=LOW, high=HIGH, last=1398714.0):
    fc = {"point": point, "quantiles": {"0.1": low, "0.9": high}, "future_dates": ["2027-01-31", "2027-09-30", "2027-11-30"],
          "last_observed": {"value": last, "date": "2026-09-30"}}
    return {"kind": "tool", "tool": "forecast_report", "result": {"ok": True, "forecast": fc}, "full": {"forecast": fc}}


BENCH = {"kind": "tool", "tool": "market_benchmark", "result": {
    "ok": True, "kind": "au_cash_rate", "implied_average": {"1m": 4.715, "3m": 4.76}, "target": {"value": 4.85},
    "source_url": "https://www.rba.gov.au/x.csv", "as_of": "2026-12-21"}}


def test_the_stored_range_of_the_month_that_was_asked_for_is_accepted():
    good = "The median is $1,442,245 by September 2027, with a 10th-90th percentile range of $1,245,794 to $1,626,377."
    assert pq.check_answer_band(good, [_pack()])["ok"]


def test_the_first_steps_range_or_an_invented_one_still_blocks():
    for pair in ("$1,285,333 to $1,537,482", "$1,300,000 to $1,600,000"):
        assert not pq.check_answer_band(f"The range is {pair}.", [_pack()])["ok"]


def test_the_cash_rate_curve_is_compared_only_with_a_cash_rate_forecast():
    house = pq.market_sentence([_pack(), BENCH])
    assert "4.715% over 1 month" in house and "forecast centre" not in house and "forecast's centre" not in house
    rate = pq.market_sentence([_pack([4.8, 4.7, 4.6], [4.6, 4.4, 4.2], [5.0, 5.0, 5.1], 4.85), BENCH])
    assert "(forecast centre at month 1: 4.80%)" in rate and "better guide" in rate
