"""Centre gate (owner decision, 2026-12-07, "gate the centre"): a scenario's shift moves the forecast centre only when the driver
it names was adopted by driver_scan out of sample in the same mission. A held shift adds a zero-mean spread instead."""
import importlib

import numpy as np
import pytest

from prophet_agent.forecast import scenarios as sc
from prophet_agent.runtime import driver_quality

ft = importlib.import_module("prophet_agent.tools.fundamentals_tool")

H = 4
KNOTS = {0.1: [3.8] * H, 0.3: [3.9] * H, 0.5: [4.0] * H, 0.7: [4.1] * H, 0.9: [4.2] * H}


def _scen(**kw):
    base = {"name": "rate cut", "probability": 0.5, "shift": -0.5, "start": 1, "ramp": 1, "evidence": "web_research S1",
            "driver": "DFF"}
    base.update(kw)
    return sc.validate([base], H, None)


def test_an_unadopted_driver_does_not_move_the_centre():
    out = sc.mix(KNOTS, _scen(), seed=1)
    s = out["scenarios"][0]
    assert s["gated"] is True
    assert s["median"] == pytest.approx([4.0] * H), "the held shift adds no mean move"
    assert s["last_shift"] == 0.0 and s["stated_last_shift"] == pytest.approx(-0.5)
    assert out["weighted_last_shift"] == 0.0


def test_an_event_with_no_driver_is_held_too():
    out = sc.mix(KNOTS, _scen(driver=""), seed=1)
    assert out["scenarios"][0]["gated"] is True and out["scenarios"][0]["median"] == pytest.approx([4.0] * H)


def test_an_adopted_driver_moves_the_centre_by_the_stated_shift():
    out = sc.mix(KNOTS, _scen(), seed=1, tested={"DFF"})
    s = out["scenarios"][0]
    assert s["gated"] is False
    assert s["median"] == pytest.approx([3.5] * H)
    assert out["weighted_last_shift"] == pytest.approx(0.5 * -0.5)


def test_driver_ids_match_regardless_of_case():
    out = sc.mix(KNOTS, _scen(driver="dff"), seed=1, tested={"DFF"})
    assert out["scenarios"][0]["gated"] is False


def test_gate_off_restores_the_unconditional_shift():
    out = sc.mix(KNOTS, _scen(), seed=1, gate=False)
    assert out["scenarios"][0]["gated"] is False
    assert out["scenarios"][0]["median"] == pytest.approx([3.5] * H)


def test_a_held_shift_widens_the_range_without_moving_the_point():
    """The held shift keeps its uncertainty: the 10-90 band is wider than the base band, and the point is unchanged."""
    base = sc.mix(KNOTS, [], seed=2)
    held = sc.mix(KNOTS, _scen(probability=0.9, shift=-0.5), seed=2)
    width = lambda r: r["quantiles"]["0.9"][-1] - r["quantiles"]["0.1"][-1]
    assert width(held) > width(base) * 1.05
    assert held["point"][-1] == pytest.approx(base["point"][-1], abs=0.05)


def test_the_held_spread_is_zero_mean():
    out = sc.mix(KNOTS, _scen(probability=0.9, shift=-0.5), seed=5, n=40000)
    assert np.median(out["point"]) == pytest.approx(4.0, abs=0.05)


def test_the_tool_reads_the_harness_supplied_adoptions_and_reports_what_was_held(monkeypatch):
    import prophet_agent.artifacts.fundamentals as fundamentals

    base_pack = {"point": [4.0] * H, "q10": [3.8] * H, "q90": [4.2] * H, "q30": [3.9] * H, "q70": [4.1] * H,
                 "history": [1.0, 2.0], "dates": None, "future_dates": None, "unit": "pct", "title": "t"}

    class _Pack:
        ok, run_id, workdir, outputs = True, "b" * 32, "/tmp/unused", []

    built = {}

    def fake_chart(payload):
        built.update(payload)
        return _Pack()

    monkeypatch.setattr(ft, "_pack_input", lambda _p: base_pack)
    monkeypatch.setattr(ft, "_member_paths", lambda scen, _p, _d: scen)
    monkeypatch.setattr(fundamentals, "build_scenario_chart", fake_chart)
    args = {"pack": "a" * 32, "_tested": ["DFF"],
            "scenarios": [{"name": "cut", "probability": 0.4, "probability_source": "market", "shift": -0.5, "evidence": "web_research S1", "driver": "DFF"},
                          {"name": "vote", "probability": 0.1, "probability_source": "market", "shift": 0.3, "evidence": "web_research S2"}]}
    out = ft._scenario_forecast(args, "k")
    gate = out["centre_gate"]
    assert gate["tested_drivers"] == ["DFF"]
    assert gate["held"] == ["vote"]
    by = {s["name"]: s for s in out["scenarios"]}
    assert by["cut"]["gated"] is False and by["vote"]["gated"] is True
    assert by["vote"]["last_shift"] == 0.0 and by["vote"]["stated_last_shift"] == pytest.approx(0.3)
    assert out["base_end"]["point"] == pytest.approx(4.0)


def test_the_tool_holds_every_shift_when_the_harness_supplies_no_adoptions(monkeypatch):
    import prophet_agent.artifacts.fundamentals as fundamentals

    base_pack = {"point": [4.0] * H, "q10": [3.8] * H, "q90": [4.2] * H, "history": [1.0], "dates": None,
                 "future_dates": None, "unit": "pct", "title": "t"}

    class _Pack:
        ok, run_id, workdir, outputs = True, "b" * 32, "/tmp/unused", []

    monkeypatch.setattr(ft, "_pack_input", lambda _p: base_pack)
    monkeypatch.setattr(ft, "_member_paths", lambda scen, _p, _d: scen)
    monkeypatch.setattr(fundamentals, "build_scenario_chart", lambda payload: _Pack())
    args = {"pack": "a" * 32, "scenarios": [{"name": "cut", "probability": 0.4, "probability_source": "market", "shift": -0.5, "evidence": "web_research S1",
                                             "driver": "DFF"}]}
    out = ft._scenario_forecast(args, "k")
    assert out["centre_gate"]["tested_drivers"] == [] and out["centre_gate"]["held"] == ["cut"]
    assert out["weighted_last_shift"] == 0.0


def test_a_driver_scanned_but_not_adopted_is_not_a_tested_driver():
    rows = {"drivers": [{"id": "DFF", "family": "rates", "verdict": {"decision": "no evidence"}}]}
    history = [{"kind": "tool", "tool": "driver_scan", "args": {}, "result": rows}]
    assert driver_quality.adopted_driver_ids(history) == []


def test_adopted_driver_ids_come_from_the_newest_scan_only():
    old = {"kind": "tool", "tool": "driver_scan", "args": {}, "result": {"drivers": [
        {"id": "OLD", "family": "rates", "verdict": {"decision": "adopt"}}]}}
    new = {"kind": "tool", "tool": "driver_scan", "args": {}, "result": {"drivers": [
        {"id": "DTWEXBGS", "family": "us_dollar", "verdict": {"decision": "adopt"}},
        {"id": "DFII10", "family": "real_rates", "verdict": {"decision": "no evidence"}}]}}
    assert driver_quality.adopted_driver_ids([old, new]) == ["DTWEXBGS"]


def test_the_note_says_a_held_shift_is_held_with_its_stated_size(monkeypatch):
    import prophet_agent.artifacts.fundamentals as fundamentals

    base_pack = {"point": [4.0] * H, "q10": [3.8] * H, "q90": [4.2] * H, "history": [1.0], "dates": None,
                 "future_dates": None, "unit": "pct", "title": "t"}
    captured = {}

    class _Pack:
        ok, run_id, workdir, outputs = True, "b" * 32, "/tmp/unused", []

    monkeypatch.setattr(ft, "_pack_input", lambda _p: base_pack)
    monkeypatch.setattr(ft, "_member_paths", lambda scen, _p, _d: scen)
    monkeypatch.setattr(fundamentals, "build_scenario_chart", lambda payload: (captured.update(payload), _Pack())[1])
    args = {"pack": "a" * 32, "scenarios": [{"name": "cut", "probability": 0.4, "probability_source": "market", "shift": -0.5, "evidence": "web_research S1",
                                             "driver": "DFF"}]}
    ft._scenario_forecast(args, "k")
    assert "held, stated -0.5" in captured["note"] and "centre does not move" in captured["note"]
