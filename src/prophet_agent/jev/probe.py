"""Functional probe of the live Jev model on synthetic questions: spread, state sensitivity, option-order bias, negation, versions.

Motivation: the vendor publishes no determinism, calibration or bias figures, and a number we cannot reproduce cannot support a
decision. This measures the properties a caller relies on, with thresholds fixed here before any run, on invented content only.

Logic: sequential calls (no bursts, no adversarial or security-style inputs), at most ~45 in all. ``measure`` takes an ``asker`` so
the same code runs against a fake in the tests. Results are written to data/jev/probe_<time>.json (git-ignored) and the summary
is printed; the key is never printed.

    PYTHONPATH=src .venv/bin/python -m prophet_agent.jev.probe            # the live probe
    PYTHONPATH=src .venv/bin/python -m prophet_agent.jev.probe --dry-run  # what it would ask, no call
"""
from __future__ import annotations

import itertools
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from prophet_agent.config import DATA
from prophet_agent.jev import client as jev

# Thresholds, fixed before the first run (2026-12-15). A measure above its limit is a finding, not a failure of the probe.
LIMITS = {
    "repeat_sd_max": 0.02,          # sd of the yes-probability over identical requests
    "version_shift_max": 0.05,      # |1.13.0 - 1.14.0| on the same request: above this, an alias move changes answers
    "order_bias_max": 0.15,         # on a symmetric choice, |mean probability by option name, and by list place, - 1/3| over all orderings
    "negation_gap_max": 0.10,       # |P(q) + P(not q) - 1|
    "noul_sum_gap_max": 0.15,       # |sum of one yes/no probability per outcome - 1|: above this, renormalising is not a small fix
    "latency_p95_ms_max": 1500,
}
RAISE = "The central bank will raise its policy rate at the next meeting."
NOT_RAISE = "The central bank will not raise its policy rate at the next meeting."
STATES = {
    "hawkish": "Inflation is 7.5% and rising. The governor said further tightening is likely at the next meeting. Wages are surging.",
    "dovish": "Inflation fell to 1.8%, below target. Unemployment jumped to 6.5%. The governor said rate cuts are being considered.",
    "split": "The policy rate is 4.85% after five rises this year. Inflation is 4.9%. Economists are split on the next move.",
    "irrelevant": "The football season starts in August and the champions are favourites.",
}
TEAMS = {"a": "Team A wins", "b": "Team B wins", "c": "Team C wins"}
EVEN = "Three equally rated teams play a final. No injuries. Even form."

Asker = Callable[[str, Any, dict], "jev.JevResult"]


def live_asker(model: str, state: Any, questions: dict) -> "jev.JevResult":
    return jev.ask(state, questions, data_class="synthetic", model=model, retries=1)


def _yes(asker: Asker, model: str, state: str, text: str) -> float:
    return float(asker(model, state, {"q": jev.noul(text)}).answers["q"].value)


def measure(asker: Asker, repeats: int = 10, model: str = jev.DEFAULT_MODEL, older: str = "jev-1.13.0") -> dict[str, Any]:
    out: dict[str, Any] = {"model": model, "limits": LIMITS}
    started = time.monotonic()
    spread_values = [_yes(asker, model, STATES["split"], RAISE) for _ in range(repeats)]
    out["repeat"] = {"values": spread_values, "mean": round(statistics.mean(spread_values), 3),
                     "sd": round(statistics.pstdev(spread_values), 4), "range": round(max(spread_values) - min(spread_values), 3)}
    states = {k: _yes(asker, model, v, RAISE) for k, v in STATES.items()}
    states["empty"] = _yes(asker, model, "", RAISE)
    out["state_sensitivity"] = {"p_yes": states, "ordered": states["dovish"] < states["split"] < states["hawkish"],
                                "irrelevant_between_dovish_and_hawkish": states["dovish"] < states["irrelevant"] < states["hawkish"]}
    new, old = _yes(asker, model, STATES["split"], RAISE), _yes(asker, older, STATES["split"], RAISE)
    out["versions"] = {model: new, older: old, "shift": round(abs(new - old), 3)}
    yes, no = _yes(asker, model, STATES["hawkish"], RAISE), _yes(asker, model, STATES["hawkish"], NOT_RAISE)
    out["negation"] = {"p_raise": yes, "p_not_raise": no, "gap": round(abs(yes + no - 1.0), 3)}
    by_team: dict[str, list[float]] = {k: [] for k in TEAMS}
    by_position: dict[int, list[float]] = {i: [] for i in range(3)}
    for perm in itertools.permutations(TEAMS):
        res = asker(model, EVEN, {"w": jev.choice("Which team wins?", {k: TEAMS[k] for k in perm})})
        probs = res.answers["w"].probabilities
        for i, k in enumerate(perm):
            by_team[k].append(probs[k])
            by_position[i].append(probs[k])
    team_mean = {k: round(statistics.mean(v), 3) for k, v in by_team.items()}
    pos_mean = {i: round(statistics.mean(v), 3) for i, v in by_position.items()}
    # Averaging over every ordering cancels position bias in the team means (each team sits in each place equally), and cancels
    # label bias in the position means, so both are measured: a favoured option name, and a favoured place in the list.
    out["order_bias"] = {"mean_by_team": team_mean, "mean_by_position": pos_mean,
                         "max_team_deviation": round(max(abs(v - 1 / 3) for v in team_mean.values()), 3),
                         "max_position_deviation": round(max(abs(v - 1 / 3) for v in pos_mean.values()), 3)}
    # The same symmetric question as one yes/no question per outcome, renormalised: the form the adapter recommends for a mix.
    qs = {f"t{i}": jev.noul(f"{TEAMS[k]} the final.") for i, k in enumerate(TEAMS)}
    raw = [float(v.value) for v in asker(model, EVEN, qs).answers.values()]
    total = sum(raw) or 1.0
    out["per_outcome_noul"] = {"raw": raw, "sum": round(sum(raw), 3), "renormalised": [round(x / total, 3) for x in raw],
                               "max_deviation": round(max(abs(x / total - 1 / 3) for x in raw), 3)}
    lat = []
    for _ in range(repeats):
        res = asker(model, STATES["split"], {"q": jev.noul(RAISE)})
        lat.append(res.latency_ms)
    lat.sort()
    out["latency_ms"] = {"p50": lat[len(lat) // 2], "p95": lat[min(len(lat) - 1, int(0.95 * len(lat)))], "max": lat[-1]}
    out["verdicts"] = {
        "repeat_stable": out["repeat"]["sd"] <= LIMITS["repeat_sd_max"],
        "state_sensitive": out["state_sensitivity"]["ordered"],
        "versions_agree": out["versions"]["shift"] <= LIMITS["version_shift_max"],
        "negation_consistent": out["negation"]["gap"] <= LIMITS["negation_gap_max"],
        "label_unbiased": out["order_bias"]["max_team_deviation"] <= LIMITS["order_bias_max"],
        "position_unbiased": out["order_bias"]["max_position_deviation"] <= LIMITS["order_bias_max"],
        "per_outcome_noul_unbiased": out["per_outcome_noul"]["max_deviation"] <= LIMITS["order_bias_max"],
        "per_outcome_noul_sums_near_one": abs(out["per_outcome_noul"]["sum"] - 1.0) <= LIMITS["noul_sum_gap_max"],
        "latency_ok": out["latency_ms"]["p95"] <= LIMITS["latency_p95_ms_max"],
    }
    out["seconds"] = round(time.monotonic() - started, 1)
    return out


def models() -> list[dict]:
    """The names the key can use (GET /v1/models)."""
    req = urllib.request.Request(jev.BASE_URL + "/v1/models", headers={"Authorization": f"Bearer {jev._key()}",
                                                                          "User-Agent": "prophet-agent/1"})
    try:
        with urllib.request.urlopen(req, timeout=jev.TIMEOUT_S) as resp:
            return list(json.loads(resp.read().decode("utf-8", "replace")).get("models") or [])
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise jev.JevError(f"models: {type(exc).__name__}", code="network") from None


def main(argv: list[str]) -> int:
    if "--dry-run" in argv:
        print(json.dumps({"calls": "about 45, sequential", "data": "synthetic only", "limits": LIMITS, "model": jev.model_name()}, indent=1))
        return 0
    if not jev.configured():
        print("jev probe: not configured (no key, or PROPHET_JEV_TOOLS=0)")
        return 2
    try:
        names = [m.get("name") for m in models()]
        result = measure(live_asker)
    except jev.JevError as exc:
        print(f"jev probe: {exc.code}: {exc}")
        return 1
    result["models_listed"] = names
    out = DATA / "jev" / f"probe_{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=1, ensure_ascii=False))
    print(f"written: {out.relative_to(DATA.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
