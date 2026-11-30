"""The driver-scan block written by code (live round 20261130-163155, GOLD). Synthetic stored scan; figures are synthetic."""
from prophet_agent.runtime import scan_table as st


def _drv(fid, fam, gain, decision="no evidence", wins=6, folds=11):
    return {"id": fid, "family": fam, "label": f"label {fid}", "points": 285, "horizon_scored": 12,
            "verdict": {"decision": decision, "mase_gain_pct": gain, "wins": wins, "folds": folds, "q_value": 0.5}}


def _scan(drivers, adopted=0, dropped=()):
    full = {"drivers": drivers, "family": {"tested": len(drivers), "adopted": adopted, "dropped_by_correction": list(dropped)},
            "not_scored": [{"id": "UNRATE", "reason": "not fetched: ReadTimeout"}]}
    return {"kind": "tool", "tool": "driver_scan", "args": {}, "result": {"adopted": []}, "full": full}


def test_block_lists_every_driver_with_its_measured_gain_and_the_correction():
    h = [_scan([_drv("A", "real_rates", -1.48), _drv("B", "us_dollar", -2.8, wins=5), _drv("C", "risk_appetite", 2.6, wins=10)])]
    out = st.table_markdown(h)
    assert out.startswith(st.HEADER) and "3 outside drivers across 3 families" in out
    assert "| real rates | label A [A] | 285 | -1.5% | 6/11 | no evidence |" in out
    assert "None improved the forecast on the corrected test" in out
    assert "Not scored: UNRATE (not fetched: ReadTimeout)" in out and "false-discovery correction spans all 3" in out


def test_adopted_driver_is_named_with_its_gain_and_dropped_ones_are_counted():
    h = [_scan([_drv("A", "real_rates", 7.2, decision="adopt"), _drv("B", "us_dollar", 1.0)], adopted=1, dropped=["B"])]
    out = st.table_markdown(h)
    assert "Adopted: label A (MASE gain +7.2%, q 0.5)" in out
    h2 = [_scan([_drv("A", "real_rates", 0.5), _drv("B", "us_dollar", 1.0)], dropped=["B"])]
    assert "1 passed the uncorrected test and were dropped by the correction" in st.table_markdown(h2)


def test_no_scan_or_no_scored_driver_gives_nothing_and_families_keep_order():
    assert st.table_markdown([]) == "" and st.families([]) == []
    assert st.table_markdown([_scan([{"id": "X", "family": "f", "label": "x"}])]) == ""
    h = [_scan([_drv("A", "b_fam", 0.1), _drv("B", "a_fam", 0.1), _drv("C", "b_fam", 0.1)])]
    assert st.families(h) == ["b_fam", "a_fam"]


def test_the_block_says_when_a_driver_was_dropped_for_not_helping_on_the_latest_windows():
    from prophet_agent.runtime import scan_table
    row = {"id": "A", "label": "Dollar", "family": "financial_conditions", "points": 120, "horizon_scored": 12,
           "verdict": {"decision": "no evidence", "mase_gain_pct": 4.0, "wins": 8, "folds": 12}}
    full = {"drivers": [row], "family": {"tested": 1, "dropped_by_held_out": ["A"]}}
    text = scan_table.table_markdown([{"kind": "tool", "tool": "driver_scan", "result": full, "full": full}])
    assert "did not help on the latest windows" in text
