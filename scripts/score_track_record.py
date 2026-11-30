#!/usr/bin/env python
"""Score the live track record (data/track_record/forecasts.jsonl) against what has since been published.

Reads each target's observed series keyless (the S&P 500 monthly splice, the RBA tables for the cash rate and Australian
unemployment, the Vietnam statistics office's quarterly rate), skips a target whose source fails, and prints and saves per-target
coverage of the 10-90 range, mean absolute error of the centre (and of the unadjusted centre where a scenario changed it) and the
interval score, by months ahead. Run: PYTHONPATH=src .venv/bin/python scripts/score_track_record.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys

from prophet_agent.config import DATA
from prophet_agent.forecast import candidates as cd
from prophet_agent.opendata import market
from prophet_agent.runtime import track_record


def _get(url: str) -> bytes:
    return market._get(url, timeout_s=60, resolver=None)[0]


def _month(d) -> str:
    return dt.date.fromordinal(int(d)).isoformat()[:7]


def observed() -> tuple[dict[str, dict[str, float]], dict[str, str]]:
    obs: dict[str, dict[str, float]] = {}
    failed: dict[str, str] = {}

    def attempt(name, fn):
        try:
            obs[name] = fn()
        except Exception as exc:       # noqa: BLE001 - a source that fails leaves its target unscored, and the report says so
            failed[name] = f"{type(exc).__name__}: {str(exc)[:120]}"

    def rba(table: str, sid: str) -> dict[str, float]:
        d = cd.parse_rba(_get(cd.RBA_CSV.format(table=table)))[sid]
        return {_month(x): float(v) for x, v in zip(d.days, d.vals)}

    def spx() -> dict[str, float]:
        from prophet_agent.opendata import sp500_long
        return {r["date"][:7]: float(r["value"]) for r in sp500_long.build(_get)["series"] if not r.get("partial")}

    def vn() -> dict[str, float]:
        from prophet_agent.opendata import vn_labour
        return {r["date"][:7]: float(r["value"]) for r in vn_labour.quarterly_unemployment(_get)["series"]}

    attempt("AURATE", lambda: rba("f1.1", "FIRMMCRT"))
    attempt("AUUNEMP", lambda: rba("h5", "GLFSURSA"))
    attempt("SPX", spx)
    attempt("VNUNEMP", vn)
    return obs, failed


def main() -> int:
    obs, failed = observed()
    result = {"scores": track_record.score(obs), "unscored_sources": failed,
              "observed_to": {k: max(v) for k, v in obs.items() if v}}
    out = DATA / "track_record" / "scores.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    print(json.dumps(result, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
