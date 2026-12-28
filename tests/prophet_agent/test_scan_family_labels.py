"""Scan candidates must name the family the series actually measures.

VIX is implied volatility, not geopolitics. The US EPU index is policy uncertainty, not geopolitics. The dollar index is
the dollar, not geopolitics. A wrong family sends the view block and the research plan to the wrong dimension.
"""
from prophet_agent.opendata.driver_series import CANDIDATES

_WRONG = {
    "VIXCLS": "geopolitics",
    "USEPUINDXM": "geopolitics",
    "DTWEXBGS": "geopolitics",
}


def _rows():
    for domain, places in CANDIDATES.items():
        for place, rows in places.items():
            for row in rows:
                yield domain, place, row


def test_vix_epu_and_the_dollar_are_not_labelled_geopolitics():
    bad = [f"{domain}/{place}:{row['id']} as {row['family']}"
           for domain, place, row in _rows()
           if row["id"] in _WRONG and row["family"] == _WRONG[row["id"]]]
    assert bad == []


def test_the_us_epu_index_is_policy_uncertainty():
    families = {row["family"] for _, _, row in _rows() if row["id"] == "USEPUINDXM"}
    assert families == {"policy_uncertainty"}


def test_vix_is_volatility_or_risk_appetite():
    families = {row["family"] for _, _, row in _rows() if row["id"] == "VIXCLS"}
    assert families <= {"volatility", "risk_appetite", "sentiment"}
    assert "geopolitics" not in families
