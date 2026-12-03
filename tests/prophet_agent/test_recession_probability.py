"""Mission 11 (M11-4): the recession-probability model, its tool, the 'model' scenario label and its finish check.
Series here are synthetic; the figures are synthetic."""
import datetime as dt

import numpy as np
import pytest

from prophet_agent.forecast import fundamental_models as fm
from prophet_agent.forecast import scenarios as sc
from prophet_agent.forecast.candidates import Dated
from prophet_agent.runtime import prediction_quality as pq
import importlib

rpt = importlib.import_module("prophet_agent.tools.recession_probability_tool")

RECESSIONS = [(1974, 1), (1980, 3), (1981, 8), (1990, 8), (2001, 4), (2008, 1), (2020, 3)]


def _rec_rows():
    rows, d = [], dt.date(1970, 1, 1)
    while d <= dt.date(2026, 11, 1):
        on = any(dt.date(y, m, 1) <= d < dt.date(y + (m + 9) // 12, (m + 9) % 12 + 1, 1) for y, m in RECESSIONS)
        rows.append((d.isoformat(), 1.0 if on else 0.0))
        d = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return rows


def _indicator(informative: bool, seed=0):
    """Weekly series: tight (high) in the months before and during a recession when informative, noise otherwise."""
    rng = np.random.default_rng(seed)
    rows, d = [], dt.date(1970, 1, 2)
    while d <= dt.date(2026, 11, 27):
        near = any(dt.date(y, m, 1) - dt.timedelta(days=270) <= d < dt.date(y, m, 1) + dt.timedelta(days=300)
                   for y, m in RECESSIONS)
        rows.append((d.isoformat(), float((1.5 if near and informative else 0.0) + rng.normal(0, 0.6))))
        d += dt.timedelta(days=7)
    return rows


def _csv(rows, sid):
    return ("observation_date," + sid + "\n" + "\n".join(f"{a},{b}" for a, b in rows)).encode()


def test_informative_indicator_is_usable_with_positive_record_in_both_halves():
    rec, x = Dated(_rec_rows(), "USREC"), Dated(_indicator(True), "X")
    r = fm.recession_probability(x, rec, dt.date(2026, 11, 30), series="X")
    assert r["usable"] is True
    assert r["walk_forward"]["early"]["brier_skill"] > 0 and r["walk_forward"]["late"]["brier_skill"] > 0
    assert 0.02 <= r["probability"] <= 0.98


def test_noise_indicator_is_not_usable():
    rec, x = Dated(_rec_rows(), "USREC"), Dated(_indicator(False, seed=5), "X")
    r = fm.recession_probability(x, rec, dt.date(2026, 11, 30), series="X")
    assert r["usable"] is False


def test_stale_indicator_is_refused():
    rec = Dated(_rec_rows(), "USREC")
    old = Dated([r for r in _indicator(True) if r[0] < "2024-01-01"], "X")
    with pytest.raises(ValueError):
        fm.recession_probability(old, rec, dt.date(2026, 11, 30), series="X")


def test_probability_rises_with_the_indicator():
    rec = Dated(_rec_rows(), "USREC")
    low = Dated(_indicator(True)[:-1] + [("2026-11-27", -1.0)], "X")
    high = Dated(_indicator(True)[:-1] + [("2026-11-27", 2.5)], "X")
    pl = fm.recession_probability(low, rec, dt.date(2026, 11, 30), series="X")["probability"]
    ph = fm.recession_probability(high, rec, dt.date(2026, 11, 30), series="X")["probability"]
    assert ph > pl


def _tool_result(informative=True):
    bodies = {"USREC": _csv(_rec_rows(), "USREC"), "NFCI": _csv(_indicator(informative), "NFCI"),
              "T10Y3M": _csv(_indicator(False, seed=9), "T10Y3M")}
    return rpt._run({"as_of": "2026-11-30"}, "k", get=lambda url: bodies[url.split("id=")[1]])


def test_tool_returns_probability_only_when_the_primary_model_is_usable():
    ok = _tool_result(True)
    assert ok["usable"] is True and ok["model"] == "NFCI" and isinstance(ok["probability"], float)
    assert "T10Y3M" in ok["models"]
    bad = _tool_result(False)
    assert bad["usable"] is False and bad["probability"] is None and "judgement" in bad["how_to_use"]
    assert rpt.observe(ok)["usable"] is True


def test_tool_rejects_unknown_arguments_and_bad_dates():
    from prophet_agent.runtime.runner import ArgumentRejected
    for a in ({"x": 1}, {"as_of": "soon"}, []):
        with pytest.raises(ArgumentRejected):
            rpt._run(a, "k", get=lambda u: b"")


def _scen(source, p, evidence):
    return {"kind": "tool", "tool": "scenario_forecast", "result": {"ok": True},
            "args": {"scenarios": [{"name": "US recession", "probability": p, "probability_source": source,
                                    "evidence": evidence, "shift_pct": -20}]}}


def _rp(prob, usable=True):
    return {"kind": "tool", "tool": "recession_probability", "args": {}, "result": {"usable": usable, "probability": prob}}


def test_validate_accepts_model_with_evidence_and_refuses_it_without():
    base = {"name": "US recession", "probability": 0.1, "shift_pct": -20, "start": 1, "evidence": "recession_probability step 3"}
    out = sc.validate([{**base, "probability_source": "model"}], 12, None, [100.0] * 12)
    assert out[0]["probability_source"] == "model"
    with pytest.raises(ValueError):
        sc.validate([{**base, "probability_source": "model", "evidence": ""}], 12, None, [100.0] * 12)
    with pytest.raises(ValueError):
        sc.validate([{**base, "probability_source": "guess"}], 12, None, [100.0] * 12)


def test_model_probability_check_passes_only_for_a_usable_matching_call():
    ok = pq.check_model_probability([_rp(0.11), _scen("model", 0.11, "recession_probability step 1")])
    assert ok["ok"] is True
    near = pq.check_model_probability([_rp(0.11), _scen("model", 0.12, "recession_probability step 1")])
    assert near["ok"] is True
    far = pq.check_model_probability([_rp(0.11), _scen("model", 0.3, "recession_probability step 1")])
    assert far["ok"] is False and "0.11" in far["detail"]
    unusable = pq.check_model_probability([_rp(0.11, usable=False), _scen("model", 0.11, "recession_probability step 1")])
    assert unusable["ok"] is False and "not usable" in unusable["detail"]
    none = pq.check_model_probability([_scen("model", 0.11, "recession_probability step 1")])
    assert none["ok"] is False and "no recession_probability call" in none["detail"]
    uncited = pq.check_model_probability([_rp(0.11), _scen("model", 0.11, "my own reading")])
    assert uncited["ok"] is False


def test_model_check_is_silent_without_model_scenarios():
    assert pq.check_model_probability([_scen("judgement", 0.2, "x")]) is None
    assert pq.check_model_probability([]) is None


def test_model_probabilities_are_not_called_judgement():
    hist = [_rp(0.11), _scen("model", 0.11, "recession_probability step 1")]
    c = pq.check_scenarios_traced("The probability is a model output.", hist)
    assert c["ok"] is True       # no 'judgement' wording demanded of a model probability


def test_model_probability_check_accepts_the_phrase_or_the_model_name_of_the_call():
    # Round 20261203-152957 (AURATE): the evidence named the NFCI model and the probability, not the snake_case tool name.
    call = {"kind": "tool", "tool": "recession_probability", "args": {},
            "result": {"usable": True, "probability": 0.117, "model": "NFCI", "models": {"NFCI": {"probability": 0.117}}}}
    ev = "US recession probability 11.7% (NFCI) / 24.2% (T10Y3M); risk_regime step 14"
    assert pq.check_model_probability([call, _scen("model", 0.117, ev)])["ok"] is True
    assert pq.check_model_probability([call, _scen("model", 0.117, "NFCI reading of -0.41")])["ok"] is True
    # the value still binds, and a label that names nothing of the call is still refused
    assert pq.check_model_probability([call, _scen("model", 0.4, ev)])["ok"] is False
    assert pq.check_model_probability([call, _scen("model", 0.117, "my own view of the cycle")])["ok"] is False
