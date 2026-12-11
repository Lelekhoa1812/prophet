"""Repairs from panel round 20261211-100140 (AURATE)."""
from __future__ import annotations

from prophet_agent.runtime import driver_quality as dq
from prophet_agent.sandbox import prophet_lib as pl


def test_a_figure_beside_another_measure_is_not_the_cash_rate():
    """AURATE: a trimmed-mean inflation row named the cash rate only as the effect, and was refused against the decision."""
    row = "| Economic | Trimmed-mean inflation (y/y) | 3.5% (RBA SMP Nov 2026) | Higher inflation -> higher cash rate |"
    assert dq._topic_figures(row, "cash rate") == []
    assert dq._topic_figures("The cash rate target was raised in November 2026 to 4.60%.", "cash rate") == [4.6]
    assert dq._topic_figures("The 4.60% cash rate set in November 2026.", "cash rate") == [4.6]
    # A percentage between the name and the figure belongs to something else.
    assert dq._topic_figures("The cash rate rose 0.25% after CPI of 3.5% in November 2026", "cash rate") == [0.25]


def test_the_profile_names_the_newest_dated_row(tmp_path):
    """AURATE: last_rows began at July (4.35) and the answer gave 4.35 as November's value, which was 4.83."""
    f = tmp_path / "rba_cash_rate.csv"
    f.write_text("date,FIRMMCRT\n2026-07-31,4.35\n2026-08-31,4.35\n2026-09-30,4.36\n2026-10-31,4.60\n2026-11-30,4.83\n")
    latest = pl.profile(f)["latest"]
    assert latest["date"] == "2026-11-30" and latest["values"] == {"FIRMMCRT": 4.83}
    # A long table (a grouping column) has no single newest value, so none is named.
    g = tmp_path / "long.csv"
    g.write_text("date,region,value\n2026-10-31,A,1\n2026-10-31,B,2\n2026-11-30,A,3\n2026-11-30,B,4\n")
    assert "latest" not in pl.profile(g)


def test_a_prefixed_unit_scales_both_ends_of_a_range():
    """GOLD: the page printed "475,000 to 525,000 ounces"; the answer's "475-525 koz" left 525 unverified."""
    from prophet_agent.runtime import grounding
    page = {"kind": "tool", "tool": "web_fetch", "args": {},
            "result": {"text": "Gold production: Targeting 475,000 to 525,000 ounces in 2027."}}
    answer = "| Mine production guidance | 475\\u2013525 koz (Lundin Gold, 2027) | Supply growth |"
    assert grounding.unverified(answer.encode().decode("unicode_escape"), [page], "forecast gold") == []
    assert grounding.unverified("Guidance of 475-560 koz.", [page], "forecast gold") == ["560k"], "a wrong end still fails"
    assert grounding._prefixed_units("1.2 Moz and 120 kt and 300 kb/d") == "1.2m oz and 120k t and 300k b/d"
