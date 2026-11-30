"""recession_probability: a measured probability that a US recession starts within a year, for scenario probabilities.

Motivation vs Logic
Motivation (Mission 11, M11-4): where no market prices a risk scenario its probability was the agent's judgement. A model with
a walk-forward record is better evidence, and the owner's rule is "model or market where one exists". Logic: a probit on the
Chicago Fed financial conditions index (FRED NFCI) fitted on recession labels public at the as-of date, scored against the
base rate (Brier skill) in two halves of 1995 to now; the 10-year minus 3-month spread is fitted and shown the same way and
is not used when it loses to the base rate, which it does on this record. The result says whether the model is usable: only
then may a scenario take this probability as probability_source 'model', citing this call.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from prophet_agent.forecast.candidates import FRED_CSV, parse_fred
from prophet_agent.forecast.fundamental_models import recession_probability
from prophet_agent.opendata import market
from prophet_agent.runtime.runner import ArgumentRejected, Tool

ALLOWED = {"as_of"}
PRIMARY = "NFCI"
SHOWN = "T10Y3M"


def _fetch(url: str) -> bytes:
    return market._get(url, timeout_s=market.DEFAULT_TIMEOUT_S, resolver=None)[0]


def _run(args: dict, _key: str, get=None) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ArgumentRejected("the arguments must be an object")
    extra = sorted(set(args) - ALLOWED)
    if extra:
        raise ArgumentRejected(f"unknown arguments {extra}; allowed: {sorted(ALLOWED)}")
    try:
        as_of = date.fromisoformat(args["as_of"]) if args.get("as_of") else date.today()
    except ValueError:
        raise ArgumentRejected("as_of must be an ISO date") from None
    fetch = get or _fetch
    rec = parse_fred(fetch(FRED_CSV.format(id="USREC")), "USREC")
    models, errors = {}, {}
    for sid in (PRIMARY, SHOWN):
        try:
            models[sid] = recession_probability(parse_fred(fetch(FRED_CSV.format(id=sid)), sid), rec, as_of, series=sid)
        except ValueError as exc:
            errors[sid] = str(exc)[:200]
    primary = models.get(PRIMARY)
    usable = bool(primary and primary["usable"])
    return {"as_of": as_of.isoformat(), "event": "a US recession starts within 12 months of the as-of date, or is under way",
            "probability": primary["probability"] if usable else None, "model": PRIMARY if usable else None,
            "usable": usable, "models": models, "errors": errors,
            "selection": ("indicators tried on the same record before this one was kept: the 10-year minus 3-month spread, "
                          "BAA10Y credit spread, payroll, unemployment and industrial production changes and their "
                          "combinations; only NFCI had positive skill in both halves, and the NFCI series is revised, so "
                          "its record is somewhat optimistic"),
            "how_to_use": ("when usable, a scenario for a US recession may take `probability` with probability_source 'model' "
                           "and evidence 'recession_probability step N'; when not usable, label it judgement"
                           if usable else "the model has no positive record: label the probability judgement"),
            "note": "a probability of a US recession; it is not a forecast of this series, and the scenario's impact on the "
                    "target must still be traced to a call or a model"}


def observe(result: dict) -> dict:
    out = {"as_of": result["as_of"], "event": result["event"], "probability": result["probability"],
           "usable": result["usable"], "how_to_use": result["how_to_use"]}
    for sid, m in result["models"].items():
        wf = m["walk_forward"]
        out[sid] = (f"reading {m['reading']}, probability {m['probability']}, Brier skill vs base rate "
                    f"{(wf['early'] or {}).get('brier_skill')} (1995-2009) and {(wf['late'] or {}).get('brier_skill')} (2010-)")
    if result["errors"]:
        out["errors"] = result["errors"]
    return out


def recession_probability_tool(get=None) -> Tool:
    return Tool("recession_probability", lambda a, k: _run(a, k, get), idempotent=True, title="Recession probability",
                activity="Estimating the recession probability", observe=observe)


RECESSION_PROBABILITY_SPEC = {
    "name": "recession_probability",
    "title": "Recession probability",
    "activity": "Estimating the recession probability",
    "description": "A model's probability that a US recession starts within twelve months (or is under way), from the Chicago Fed "
                   "financial conditions index, with its walk-forward Brier skill against the base rate. Use it for the "
                   "probability of a recession or credit-stress scenario instead of a judgement; cite this call as the "
                   "evidence and set probability_source 'model' only when the result says usable.",
    "args": {"as_of": "optional ISO date (default today)"},
}
