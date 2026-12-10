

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


def test_a_probability_cap_after_a_semicolon_is_not_a_total_of_the_measure():
    # Round 20261210-194700 (SPX c90e03c1): the semicolon cut the probability words off the half with "25% total".
    from prophet_agent.runtime.grounding import claimed_totals
    line = ("- Judgement probabilities are priors, not measured frequencies; they are capped (base ≥50%, "
            "judgement ≤25% total, ≤10% each).")
    assert claimed_totals(line) == []
    # A real total of the level on another line is still caught.
    assert claimed_totals(line + "\nThe total over the two years is 116,000 points.")


def test_an_end_value_column_is_judged_against_the_members_path():
    # Round 20261210-221837 (GOLD dd9c7d04): drift's end 4431.0104 was stored in its path; the "End value" column was read
    # against the member's backtest scores only and held as unverified.
    from prophet_agent.runtime.grounding import entity_row_mismatches
    history = [{"kind": "tool", "tool": "forecast_report", "args": {},
                "result": {"backtest": [{"name": "drift", "mase": 4.69, "wins": 3}],
                           "members": {"drift": [3868.4547, 4114.7164, 4431.0104]}}}]
    table = "| Member | End value (USD/oz) | Basis |\n|---|---|---|\n| drift | {v} | Simple rule |"
    assert entity_row_mismatches(table.format(v="4,431"), history) == []
    assert entity_row_mismatches(table.format(v="4,510"), history) == ["4,510"]
