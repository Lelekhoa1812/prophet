"""Does snapping a policy-rate forecast's quantiles to the 25 bp grid earn its place on a backtest? (audit B4, stage 1)

Usage: PYTHONPATH=src .venv/bin/python scripts/experiments/rate_grid_snap.py <pack input.json> [horizon]

Reads a stored forecast pack's history (data/sandbox/<run_id>/data/input.json), builds the rule candidates the pack builder
uses for an Australian policy rate, and scores the combination twice on the same origins: as it is, and with each combined
quantile moved to the grid (the lower four down, the upper four up, the median to the nearest step). It prints the interval
score (WIS), the 10-90 coverage and the end-of-horizon quantiles for both. Real staging data in; no outside call.
Measured 2026-12-09 on the AURATE pack 0c11ea7f (436 months, 67% of them on the grid), horizon 60: WIS 1.0362 to 1.0450
(0.8% worse), coverage 77.6% to 81.1%. Not adopted: the snap is not earned on this backtest.
"""
from __future__ import annotations

import json
import sys

import numpy as np

from prophet_agent.forecast import candidates as cd
from prophet_agent.forecast import ensemble as en
from prophet_agent.tools.report_tool import MAX_COMBINATION_ORIGINS

GRID = 0.25


def snapped(combine, grid: float):
    def run(qs, w, ok=None):
        q = combine(qs, w, ok).copy()
        q[:, :4] = np.floor(q[:, :4] / grid + 1e-9) * grid
        q[:, 5:] = np.ceil(q[:, 5:] / grid - 1e-9) * grid
        q[:, 4] = np.round(q[:, 4] / grid) * grid
        return q
    return run


def main(path: str, horizon: int = 60) -> None:
    d = json.load(open(path))
    y = np.asarray(d["history"], float)
    cands, _notes, rel = cd.build(y, d.get("dates") or [], domain="policy_rate", place="Australia", engine=None, fetch=None)
    n = len(y)
    min_train = max(24, min(60, n // 3))
    room = max(1, n - horizon - min_train)
    step = max(1, -(-room // MAX_COMBINATION_ORIGINS))
    original = en.combine
    try:
        for label, fn in (("as is", original), (f"grid {GRID}", snapped(original, GRID))):
            en.combine = fn
            r = en.run(y, horizon, cands, n_origins=min(MAX_COMBINATION_ORIGINS, room), step=step, min_train=min_train,
                       relative=rel)
            cb, f = r["combination"], r["forecast"]
            print(f"{label}: WIS {cb['wis']:.4f}  coverage {r['band']['coverage_scored']:.3f}  "
                  f"end p10/p50/p90 {f['p10'][-1]:.2f}/{f['median'][-1]:.2f}/{f['p90'][-1]:.2f}")
    finally:
        en.combine = original


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 60)
