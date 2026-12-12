"""Panel round 20261212-140407 (GOLD): the answer listed a data gap, "India Q3 2026 jewellery demand in tonnes (only total India
demand 162 t available)", and answer_total_withheld blocked it as the gold price's total over the horizon, ending the mission
partial. A total over the horizon of a positive level series is at least its smallest forecast value, so a "total" sentence whose
figures all fall below that value states the total of something else."""
from prophet_agent.runtime import contracts

LEVEL = ("the measure is a level (a price, rate or concentration), so its total over the horizon means nothing; give the average "
         "over the horizon and each day's own values instead")


def _pack(rows=None):
    rows = rows if rows is not None else [{"step": k + 1, "point": 3828.0 + 50 * k, "q10": 3612.0 + 30 * k,
                                           "q90": 4084.0 + 90 * k} for k in range(12)]
    return {"kind": "tool", "tool": "forecast_report", "args": {},
            "result": {"headline": {"verdict": "ok", "total": None, "withheld": LEVEL}, "table": {"rows": rows}}}


def _check(text, pack):
    return [c for c in contracts.check_answer(text, [pack]) if c["name"] == "answer_total_withheld"]


def test_a_total_of_another_quantity_below_the_forecast_is_not_a_horizon_total():
    text = ("Data gaps: India Q3 2026 jewellery demand in tonnes (only total India demand 162 t available). "
            "The total is not given because the price is a level.")
    c = _check(text, _pack())
    assert c and not [x for x in c if not x["ok"] and x["severity"] == "block"], c


def test_a_horizon_total_of_the_price_still_blocks():
    c = _check("The total over the 12 months is $49,200 per troy ounce.", _pack())
    assert len(c) == 1 and not c[0]["ok"] and c[0]["severity"] == "block"


def test_a_total_at_the_forecast_scale_still_blocks():
    c = _check("Total: 4,473 by November 2027.", _pack())
    assert len(c) == 1 and not c[0]["ok"]


def test_a_series_that_can_be_negative_keeps_the_old_reading():
    rows = [{"step": 1, "point": 0.4, "q10": -0.2, "q90": 1.0}]
    c = _check("Only total India demand 162 t available.", _pack(rows))
    assert len(c) == 1 and not c[0]["ok"]


def test_a_pack_without_a_table_keeps_the_old_reading():
    c = _check("Only total India demand 162 t available.", _pack([]))
    assert len(c) == 1 and not c[0]["ok"]
