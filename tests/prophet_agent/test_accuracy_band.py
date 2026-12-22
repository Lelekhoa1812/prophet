"""The computed accuracy paragraph describes the range that is drawn, not another one (audit 2026-12-22, gold)."""
from prophet_agent.runtime import contracts


def _obs(centre=None, config=None, calibrated=True):
    def ok(tool, result, args=None):
        return {"kind": "tool", "tool": tool, "step": 1, "args": args or {}, "result": result}
    out = [ok("backtest_series", {"models": {"timesfm": {"mase": 1.26}, "drift": {"mase": 1.07}}, "best_baseline": "drift", "origins": 12,
                                  "horizon": 60, "timesfm_vs_best_baseline_pct": -17.8, "timesfm_range_coverage_80": 0.7})]
    if calibrated:
        out.append(ok("calibrate_intervals", {"heldout_coverage_raw": 0.7, "heldout_coverage_calibrated": 0.82,
                                              "recommend": "use_calibrated"}))
    fc = {"point": [1.0], "q10": [0.5], "q90": [1.5], "config": config or {}}
    if centre:
        fc["centre"] = {"rule": centre}
    return out + [ok("forecast_report", {"ok": True, "forecast": fc, "files": []}, {"centre": centre or "timesfm"})]


def test_a_check_around_another_line_is_not_claimed_for_the_range_drawn():
    text = contracts.trust_statement(_obs("drift"))
    assert "around its own line" in text and "was not measured" in text and "the calibrated range is used" not in text
    plain = contracts.trust_statement(_obs())
    assert "the range drawn is the raw one" in plain and "the calibrated range is used" not in plain


def test_the_range_drawn_is_described_by_its_own_check():
    text = contracts.trust_statement(_obs("drift", {"band_source": "calibrated", "band_coverage": 0.938, "band_windows": 4}))
    assert "around its own centre line on 4 later windows and held 94%" in text and "optimistic" in text and "82%" not in text
    kept = contracts.trust_statement(_obs("naive", {"band_source": "checked", "band_coverage": 0.79, "band_windows": 4}, False))
    assert "held 79%" in kept and "kept as it is" in kept and "optimistic" not in kept
