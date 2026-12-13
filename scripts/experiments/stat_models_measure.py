"""Do Holt-Winters and ARIMA earn weight in the combination? Rules alone against rules plus the two, on real public series.

Measured 2026-12-13 for the owner's "ETS + ARIMA, measured first". The same ensemble settings forecast_report uses (the
latest origins one period apart; a policy rate's spread over its history); no TimesFM and no outside candidates, as in the
2026-11-30 rule-variant measurement, so only the two new members change. Prints the weighted interval score of the combination
relative to the rule set (negative is better), the coverage of the 80 % band, and the weight each new model took.

    PYTHONPATH=src .venv/bin/python scripts/experiments/stat_models_measure.py [out.json]
"""
from __future__ import annotations

import json
import sys

import numpy as np

from prophet_agent.forecast import candidates as cd
from prophet_agent.forecast import ensemble as en

MAX_ORIGINS = 120
SERIES = [          # (label, FRED id or RBA series, domain, season, log)
    ("US unemployment (UNRATE)", "UNRATE", "labour_market", None, False),
    ("US unemployment, not seasonally adjusted (UNRATENSA)", "UNRATENSA", "labour_market", 12, False),
    ("US consumer prices (CPIAUCSL)", "CPIAUCSL", "inflation", None, True),
    ("Copper price (PCOPPUSDM)", "PCOPPUSDM", "commodity", None, True),
    ("US housing starts (HOUST)", "HOUST", "activity", 12, False),
    ("RBA cash rate (F1.1 FIRMMCRT)", "FIRMMCRT", "policy_rate", None, False),
    ("US federal funds rate (FEDFUNDS)", "FEDFUNDS", "policy_rate", None, False),
    ("US 3-month Treasury bill (TB3MS)", "TB3MS", "policy_rate", None, False),
]
HORIZONS = (12, 24)


def fetch(url: str) -> bytes:
    from prophet_agent.opendata import market
    return market._get(url, timeout_s=120.0, resolver=None)[0]


def load(sid: str) -> list[float]:
    if sid == "FIRMMCRT":
        d = cd.parse_rba(fetch(cd.RBA_CSV.format(table="f1.1")))["FIRMMCRT"]
    else:
        d = cd.parse_fred(fetch(cd.FRED_CSV.format(id=sid)), sid)
    return [float(v) for v in d.vals]


def combo(y, h, domain, season, log, with_stat):
    n = len(y)
    mean_rev = domain in cd.MEAN_REVERTING
    cands = cd.rule_candidates(np.asarray(y), log=log, season=season, mean_reverting=mean_rev,
                               drift=domain not in cd.NO_DRIFT_DOMAINS)
    if with_stat:
        cands += cd.stat_candidates(np.asarray(y), log=log, season=season)
    min_train = max(24, min(60, n // 3))
    room = max(1, n - h - min_train)
    step = max(1, -(-room // MAX_ORIGINS)) if domain == "policy_rate" else 1
    return en.run(y, h, cands, n_origins=min(MAX_ORIGINS, room), step=step, min_train=min_train, relative=log,
                  regime_widen=not mean_rev)


def main(out: str | None) -> None:
    rows = []
    only = sys.argv[2] if len(sys.argv) > 2 else ""          # optional: run the series whose id is in this comma-separated list
    for label, sid, domain, season, log in SERIES:
        if only and sid not in only.split(","):
            continue
        try:
            y = load(sid)
        except Exception as exc:                       # noqa: BLE001
            print(f"{label}: could not be read ({str(exc)[:80]})")
            continue
        for h in HORIZONS:
            try:
                base = combo(y, h, domain, season, log, False)
                more = combo(y, h, domain, season, log, True)
            except Exception as exc:                   # noqa: BLE001
                print(f"{label} h={h}: {str(exc)[:100]}")
                continue
            b, m = base["combination"], more["combination"]
            row = {"series": label, "n": len(y), "horizon": h, "origins": len(more["origins"]),
                   "wis_rules": b["wis"], "wis_with_stat": m["wis"], "change_pct": 100 * (m["wis"] / b["wis"] - 1),
                   "coverage_rules": base["band"]["coverage_scored"], "coverage_with_stat": more["band"]["coverage_scored"],
                   "weights": {w["name"]: w["weight"] for w in more["weights"] if w["name"] in ("holt_winters", "arima")}}
            rows.append(row)
            print(f"{label:55s} h={h:2d} n={len(y):4d} WIS {row['change_pct']:+6.2f} %  coverage {row['coverage_rules']:.3f} -> "
                  f"{row['coverage_with_stat']:.3f}  weights {row['weights']}", flush=True)
    if out:
        with open(out, "w") as f:
            json.dump(rows, f, indent=1, default=str)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
