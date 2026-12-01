

def test_a_share_of_total_is_not_a_total():
    # Round 20261201-105237 (GOLD): a share of central-bank buying was read as a total the pack withheld.
    from prophet_agent.runtime import grounding
    row = ("| Central bank buying | WGC Q3 2026: 321 t net purchases (+42% YoY); Jan–Sep 675 t (+6% YoY); unreported ~63% of "
           "total | **Adopted** |")
    assert grounding.claimed_totals(row) == []
    assert grounding.claimed_totals("The total over the horizon is 4,512 units.")


def test_a_volatility_regime_change_is_not_a_level_shift_date():
    # Round 20261201-135440 (SPX): the ledger line named the volatility regime change at 2008-10 next to the level shifts.
    from prophet_agent.runtime import grounding
    line = ("- **Ledger decisions (6)**: level shifts at 1996-11, 2016-12, 2020-11, 2024-02 kept; no seasonality found; "
            "volatility regime change at 2008-10 kept; 3 outliers kept.")
    years = [y for y, _s, _d in grounding.claimed_shift_dates(line)]
    assert 2008 not in years and 1996 in years
    assert [y for y, _s, _d in grounding.claimed_shift_dates("A regime change at 2008-10 moved the level.")] == [2008]
