"""Mission 20 (owner decision 2026-12-09): judgement scenario probabilities are a prior with no scored record, so they are
capped on their share (base case at least 0.50, judgement at most 0.25 in total and 0.10 each) and on their distance from the
base (the weighted Gaussian divergence of the judgement scenarios at most 0.05 nats). A lead's call over a cap is refused with
the probabilities that fit; a call the harness writes has them lowered and stored as applied."""
import math

import pytest

from prophet_agent.forecast import scenarios as sc
from prophet_agent.tools import fundamentals_tool as ft

H = 6
KNOTS = {0.1: [90.0] * H, 0.5: [100.0] * H, 0.9: [110.0] * H}


def _s(name, p, src="judgement", shift_pct=-2.0, **kw):
    ev = "https://kalshi.com/markets/x" if src == "market" else "web_research step 4, source S2"
    return {"name": name, "probability": p, "probability_source": src, "shift_pct": shift_pct, "evidence": ev, **kw}


def _valid(rows):
    return sc.validate(rows, H, None, KNOTS[0.5])


def test_spx_round_judgement_mass_is_refused_with_the_probabilities_that_fit():
    """SPX 4f531250: model 0.117, market 0.3 and judgement 0.2 + 0.15 + 0.15 (base case 8 %)."""
    rows = [_s("us_recession", 0.117, "model", evidence="recession_probability step 12"),
            _s("fed_higher", 0.3, "market"), _s("policy_uncertainty", 0.2), _s("ai_capex", 0.15, shift_pct=3),
            _s("tariffs", 0.15)]
    rows[0]["evidence"] = "recession_probability step 12"
    with pytest.raises(ValueError, match=r"judgement probabilities are a prior.*policy_uncertainty 0\.027"):
        sc.within_caps(_valid(rows))


def test_each_judgement_scenario_is_capped_at_a_tenth_and_together_a_quarter():
    fitted = sc.fitted_probabilities(_valid([_s("a", 0.3), _s("b", 0.2), _s("c", 0.1)]))
    assert all(f <= sc.JUDGEMENT_BRANCH_CAP + 1e-9 for f in fitted)
    assert sum(fitted) <= sc.JUDGEMENT_CAP + 1e-9
    assert fitted == [0.083, 0.083, 0.083]


def test_judgement_within_its_caps_passes_unchanged():
    rows = _valid([_s("a", 0.1), _s("b", 0.08), _s("m", 0.3, "market")])
    assert sc.within_caps(rows) is rows and [r["probability"] for r in rows] == [0.1, 0.08, 0.3]


def test_priced_scenarios_above_the_floor_are_refused_with_the_complement():
    """GOLD 8df665f9: a 66.5 % ceasefire price is the most likely outcome, which the base should carry."""
    with pytest.raises(ValueError, match=r"'ceasefire' is priced at 66%.*opposite.*0\.335"):
        sc.within_caps(_valid([_s("ceasefire", 0.665, "market"), _s("clash", 0.012, "market")]))


def test_priced_scenarios_that_together_exceed_the_floor_are_told_to_keep_fewer():
    with pytest.raises(ValueError, match=r"hold at most 0\.50"):
        sc.within_caps(_valid([_s("a", 0.3, "market"), _s("b", 0.3, "market")]))


def test_a_harness_call_is_fitted_and_keeps_the_stated_probability():
    rows = sc.within_caps(_valid([_s("a", 0.3), _s("m", 0.2, "market")]), fit=True)
    assert rows[0]["probability"] == 0.1 and rows[0]["stated_probability"] == 0.3
    assert "stated_probability" not in rows[1]


def test_divergence_of_a_location_shift_is_half_its_square_in_sd_units():
    sd = 20.0 / sc._Z_WIDTH
    shift = sd                                         # one base sd
    rows = _valid([_s("a", 0.1, shift_pct=100 * shift / 100.0, shift_sd=0.0, driver="X")])
    kl = sc.divergence(KNOTS, rows, tested={"X"})
    assert kl[0] == pytest.approx(0.5, rel=1e-6)


def test_a_held_shift_counts_as_added_spread():
    sd = 20.0 / sc._Z_WIDTH
    rows = _valid([_s("a", 0.1, shift_pct=sd, shift_sd=0.0)])
    kl = sc.divergence(KNOTS, rows)                    # no adopted driver: held
    expected = -0.5 * math.log(2.0) + 1.0 - 0.5         # variance doubles, mean unchanged
    assert kl[0] == pytest.approx(expected, rel=1e-6)


def test_over_budget_judgement_is_refused_with_scaled_probabilities():
    rows = _valid([_s("crash", 0.1, shift_pct=-30)])
    with pytest.raises(ValueError, match=r"nats from the base.*budget is 0\.05.*crash 0\.0"):
        sc.within_budget(KNOTS, rows)


def test_market_and_model_scenarios_do_not_spend_the_judgement_budget():
    rows = _valid([_s("crash", 0.3, "market", shift_pct=-30)])
    out, info = sc.within_budget(KNOTS, rows)
    assert out is rows and info["divergence_nats"] == 0


def test_a_harness_call_over_budget_is_scaled_into_it():
    rows = _valid([_s("crash", 0.1, shift_pct=-30)])
    out, info = sc.within_budget(KNOTS, rows, fit=True)
    assert info["divergence_nats"] <= sc.DIVERGENCE_BUDGET + 1e-9
    assert out[0]["probability"] < 0.1 and out[0]["stated_probability"] == 0.1
    assert info["scaled_to_budget"][0]["name"] == "crash"


def _tool(monkeypatch, rows, **extra):
    import prophet_agent.artifacts.fundamentals as fundamentals

    pack = {"point": KNOTS[0.5], "q10": KNOTS[0.1], "q90": KNOTS[0.9], "history": [1.0], "dates": None,
            "future_dates": None, "unit": "idx", "title": "t"}

    class _Pack:
        ok, run_id, workdir, outputs = True, "b" * 32, "/tmp/unused", []

    monkeypatch.setattr(ft, "_pack_input", lambda _p: pack)
    monkeypatch.setattr(ft, "_member_paths", lambda scen, _p, _d: scen)
    monkeypatch.setattr(fundamentals, "build_scenario_chart", lambda payload: _Pack())
    return ft._scenario_forecast({"pack": "a" * 32, "scenarios": rows, **extra}, "k")


def test_the_tool_reports_judgement_as_a_prior_with_its_measure(monkeypatch):
    out = _tool(monkeypatch, [_s("a", 0.1, shift_pct=-2), _s("b", 0.05, shift_pct=-1), _s("m", 0.2, "market", shift_pct=4)])
    jw = out["judgement_weight"]
    assert jw["stage"] == "prior" and jw["judgement_total"] == pytest.approx(0.15)
    assert jw["base_case"] == pytest.approx(0.65) and 0 < jw["divergence_nats"] <= sc.DIVERGENCE_BUDGET
    assert "prior, not a finding" in jw["note"]
    assert "one_direction" in jw                       # both judgement shifts point down


def test_the_tool_refuses_a_lead_call_and_fits_a_harness_call(monkeypatch):
    rows = [_s("a", 0.3, shift_pct=-2)]
    with pytest.raises(ValueError, match="judgement probabilities are a prior"):
        _tool(monkeypatch, [dict(r) for r in rows])
    out = _tool(monkeypatch, [dict(r) for r in rows], _fit=True)
    assert out["judgement_weight"]["capped"] == [{"name": "a", "stated": 0.3, "applied": 0.1}]
    assert out["scenarios"][0]["probability"] == 0.1


def test_fit_scenario_args_stores_the_applied_probabilities(monkeypatch):
    pack = {"point": KNOTS[0.5], "q10": KNOTS[0.1], "q90": KNOTS[0.9], "history": [1.0], "dates": None,
            "future_dates": None}
    monkeypatch.setattr(ft, "_pack_input", lambda _p: pack)
    monkeypatch.setattr(ft, "_member_paths", lambda scen, _p, _d: scen)
    args = {"pack": "a" * 32, "scenarios": [_s("a", 0.665), _s("m", 0.117, "model")]}
    args["scenarios"][1]["evidence"] = "recession_probability step 9"
    fixed = ft.fit_scenario_args(args)
    assert [s["probability"] for s in fixed["scenarios"]] == [0.1, 0.117]
    assert ft.fit_scenario_args(fixed) == fixed       # a second pass changes nothing


def test_the_adjustment_ledger_records_the_judgement_measure(tmp_path, monkeypatch):
    from prophet_agent.runtime import overlay_record

    full = {"forecast": {"future_dates": ["2027-01", "2027-02"], "point": [1.0, 2.0]}, "pack": "p" * 32,
            "scenarios": [], "judgement_weight": {"stage": "prior", "judgement_total": 0.1, "divergence_nats": 0.01,
                                                  "budget_nats": 0.05, "base_case": 0.9}}
    monkeypatch.setattr(ft, "_pack_input", lambda _p: {"point": [1.0, 1.5]})
    row = overlay_record.record([{"kind": "tool", "tool": "scenario_forecast", "args": {}, "result": full}], "T",
                                "2026-12-09", path=tmp_path / "ledger.jsonl")
    assert row["judgement"]["stage"] == "prior" and row["judgement"]["divergence_nats"] == 0.01
