

def test_a_share_of_total_is_not_a_total():
    # Round 20261201-105237 (GOLD): a share of central-bank buying was read as a total the pack withheld.
    from prophet_agent.runtime import grounding
    row = ("| Central bank buying | WGC Q3 2026: 321 t net purchases (+42% YoY); Jan–Sep 675 t (+6% YoY); unreported ~63% of "
           "total | **Adopted** |")
    assert grounding.claimed_totals(row) == []
    assert grounding.claimed_totals("The total over the horizon is 4,512 units.")
