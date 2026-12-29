"""baseline_compared stays a fact check when a backtest could have been run. When the history cannot cover the
delivered horizon, the missing comparison is advice: blocking it only stalls a forecast the tools already allowed.
"""
from prophet_agent.runtime.contracts import blocking, check_evidence


def _tool(name, result=None, args=None, error=None):
    obs = {"kind": "tool", "tool": name, "args": args or {}}
    if error is not None:
        obs["error"] = error
    else:
        obs["result"] = result
    return obs


def _inspect():
    return _tool("sandbox_python", {"ok": True, "stdout": "rows", "run_id": "insp1",
                                    "outputs": ["out/ledger.json (400 bytes)"]}, {"code": "print(1)"})


def _forecast(n, horizon):
    values = [float(i) for i in range(n)]
    point = [float(n)] * horizon
    rec = {"config": {"horizon": horizon, "history_points": n}, "health": {"verdict": "ok"},
           "history_length": n, "point": point, "q10": point, "q90": point}
    return _tool("timesfm_forecast", rec, {"values": values, "horizon": horizon})


def test_a_history_too_short_to_backtest_the_horizon_makes_the_missing_comparison_advice():
    # 12 points, horizon 4: rolling_backtest needs 8 + 8 = 16 points, so no backtest can ever cover this forecast.
    history = [_inspect(), _forecast(12, 4)]
    checks = check_evidence(history)
    gate = next(c for c in checks if c["name"] == "baseline_compared")
    assert gate["ok"] is False
    assert gate["severity"] == "note"
    assert "too short" in gate["detail"]
    assert blocking(checks) == [] or all(c["name"] != "baseline_compared" for c in blocking(checks))


def test_a_history_long_enough_to_backtest_still_blocks_when_no_backtest_ran():
    history = [_inspect(), _forecast(60, 4)]
    blocked = blocking(check_evidence(history))
    assert any(c["name"] == "baseline_compared" and c["severity"] == "block" for c in blocked)


def test_a_refused_short_backtest_is_enough_to_make_the_gate_advice():
    history = [_inspect(), _forecast(60, 12),
               _tool("backtest_series", error="series of 20 points is too short to backtest a horizon of 12")]
    gate = next(c for c in check_evidence(history) if c["name"] == "baseline_compared")
    assert gate["ok"] is False and gate["severity"] == "note"


def test_a_short_panel_forecast_makes_the_missing_comparison_advice():
    # A panel of 30-point histories forecasting 12 steps: no walk-forward backtest can cover that, so the missing
    # comparison is advice, as it is for one series.
    panel = {"ok": True, "n_series": 3, "history_length": 30, "horizon": 12,
             "series": {name: {"health": {"verdict": "ok"}} for name in ("a", "b", "c")}}
    history = [_inspect(), _tool("forecast_report", panel, {"source": {"name": "panel"}})]
    gate = next(c for c in check_evidence(history) if c["name"] == "baseline_compared")
    assert gate["ok"] is False
    assert gate["severity"] == "note"
    assert "too short" in gate["detail"]


def test_a_long_panel_forecast_without_a_comparison_still_blocks():
    panel = {"ok": True, "n_series": 3, "history_length": 120, "horizon": 12,
             "series": {name: {"health": {"verdict": "ok"}} for name in ("a", "b", "c")}}
    history = [_inspect(), _tool("forecast_report", panel, {"source": {"name": "panel"}})]
    blocked = blocking(check_evidence(history))
    assert any(c["name"] == "baseline_compared" and c["severity"] == "block" for c in blocked)
