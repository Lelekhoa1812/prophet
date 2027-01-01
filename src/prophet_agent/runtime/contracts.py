"""Deterministic contract checks on the evidence a mission gathered.

Motivation vs Logic
Motivation: a model that says it is finished is a claim. A check that runs on the evidence is not. A forecast can have the
wrong number of steps, a band that does not bracket its own point, a deliverable that changed after it was listed, or no
baseline to be judged against, and the planner will still say "met". These checks catch that without a model call, so the
evaluator and the loop have something concrete to point at.
Logic: every check is a plain dict {name, ok, severity, detail}. A failing check with severity "block" stops a finish from
being accepted; "warn" is reported and does not stop it. The functions are pure: they read the observations and, for
deliverables only, the files named in them. Malformed input never raises; a check whose inputs are missing is skipped.
"""
from __future__ import annotations

import datetime as _dt

import re

import hashlib
import math
import numbers
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

from prophet_agent.forecast.timesfm import nonnegative_domain
from prophet_agent.runtime import answer_facts, grounding
from prophet_agent.runtime.questions import SYNTHETIC_GOAL, invented_data_phrase, made_up_data_phrase
from prophet_agent.source_table.diagnose import diagnose_failure

EXPECTED_KINDS = ("png", "svg", "xlsx", "docx", "pdf")
INTERVAL_SHARE = 0.9      # share of steps that must sit inside q10 <= point <= q90
SCALE_MARGIN = 3.0        # forecast may run this many history ranges beyond the history's own range
FORECAST_TOOLS = ("timesfm_forecast", "forecast_report")
INSPECTION_TOOLS = ("sandbox_python", "inspect_data")


# Motivation vs Logic
# Motivation: owner decision, 2026-12-22. Over 1,013 stored missions, checks refused a finish the evaluator had accepted in 760, mostly
# on topic quotas, and ten wording checks were shown to reject correct answers. Matching words cannot judge meaning.
# Logic: a check blocks only when stored data proves the fault (a figure, a file, a range, a horizon, a date). The names below read
# wording, topic coverage, counts or process; when one fails it becomes a note the evaluator weighs (goal.advice_block). This is
# the one place that decides it, whatever severity the check itself asks for.
ADVISORY_CHECKS = frozenset({
    "health_repaired",        # RETAIL 2026-12-23: a judgement of shape vetoed the rule that had won the backtest
    # 2026-12-23 (owner rule, this audit). The name below decides by wording, so it is advice:
    # answer_team_probability attributes a figure to a club
    # by its position in the sentence, and that attribution was misread in several rounds (Man City, Arsenal, a 70% UEFA limit).
    # answer_measures_match and answer_sports_settings_match stay blocking: each compares one labelled figure with a value a tool printed.
    "answer_team_probability",
    # The market price check pairs a price with an outcome by the words around it: it refused "15% chance of a 25 bp cut", which a
    # driver record of the same mission held, and an answer that quoted both prices of one threshold (AURATE and SPX, 2026-12-23).
    # A price no tool printed is still refused, by the figure check.
    "answer_market_price",
    "analysis_ledger", "answer_average_range", "answer_benchmark_matches", "answer_blend_described_right", "answer_causes_cited",
    "answer_centre_named_right", "answer_cycle_matches_health", "answer_flat_claim_after_tilt", "answer_level_not_summed",
    "answer_level_sentence", "answer_metric_named", "answer_scan_consistent", "answer_shift_count_matches",
    "answer_signal_search", "answer_total_range_named", "answer_total_withheld", "answer_treatment_applied", "band_vs_market",
    "band_width_sane", "calibration_stated", "centre_not_flat", "combination_stated", "controls_tested", "data_end_stated",
    "data_inspected", "data_scanned", "driver_claims_match_scan",
    "league_backtest_stated", "league_claims_match_fit", "league_signals", "market_probability_traced", "market_stated",
    "members_stated", "model_probability_traced", "prediction_charted", "risk_stated", "scan_decisions_recorded",
    "scenario_depth", "scenario_label_consistent", "scenario_sign_consistent", "scenarios_traced", "series_column_matches_goal", "signals_gathered",
})


def _check(name: str, ok: bool, detail: str, severity: str = "block") -> dict:
    if name in ADVISORY_CHECKS:
        severity = "note"
    return {"name": name, "ok": bool(ok), "severity": severity, "detail": str(detail)}


def _numbers(seq: Any) -> list[float] | None:
    """The values as floats (non-finite allowed), or None when the value is not a list of real numbers."""
    if not isinstance(seq, (list, tuple)):
        return None
    out: list[float] = []
    for v in seq:
        if isinstance(v, bool) or not isinstance(v, numbers.Real):
            return None
        try:
            out.append(float(v))
        except (OverflowError, ValueError, TypeError):
            return None
    return out


def _finite(v: Any) -> float | None:
    """A finite real number as a float, or None."""
    if isinstance(v, bool) or not isinstance(v, numbers.Real):
        return None
    try:
        f = float(v)
    except (OverflowError, ValueError, TypeError):
        return None
    return f if math.isfinite(f) else None


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


# ---------------------------------------------------------------- forecast

def check_forecast(point, q10=None, q90=None, *, horizon=None, history=None) -> list[dict]:
    """Checks on one forecast. Checks whose inputs are not given are left out, not reported as passing."""
    p = _numbers(point)
    if p is None:
        return [_check("forecast_finite", False, "the forecast is not a list of numbers")]
    checks: list[dict] = []
    if horizon is not None:
        checks.append(_check("forecast_length", len(p) == horizon,
                             f"the forecast has {len(p)} steps and the horizon is {horizon}"))
    bad = sum(1 for v in p if not math.isfinite(v))
    checks.append(_check("forecast_finite", bad == 0,
                         "every forecast value is a finite number" if bad == 0
                         else f"{bad} forecast values are missing or infinite"))
    if q10 is not None and q90 is not None and p:
        lo, hi = _numbers(q10), _numbers(q90)
        if lo is None or hi is None or len(lo) != len(p) or len(hi) != len(p):
            checks.append(_check("interval_order", False,
                                 "the interval bounds are not lists of numbers matching the forecast length", "warn"))
        else:
            inside = sum(1 for a, m, b in zip(lo, p, hi) if a <= m <= b)
            checks.append(_check("interval_order", inside / len(p) >= INTERVAL_SHARE,
                                 f"q10 <= point <= q90 holds at {inside} of {len(p)} steps; at least "
                                 f"{round(INTERVAL_SHARE * 100)} per cent are needed", "warn"))
    hist = _numbers(history) if history is not None else None
    if hist and all(math.isfinite(v) for v in hist) and p and nonnegative_domain(hist):
        # Live retail rep3 (measured): -3,606 on a Saturday, while the history held only two refund days below zero. The
        # domain is non-negative when a small share of points is below zero (forecast.timesfm.NEG_SHARE_MAX), so those
        # days no longer switch the check off. The band counts too: a negative q10 is an impossible sales value as well.
        neg = sum(1 for v in p if not v >= 0)
        band_lo = _numbers(q10) if q10 is not None else None
        band_hi = _numbers(q90) if q90 is not None else None
        band_neg = sum(1 for v in (band_lo or []) + (band_hi or []) if math.isfinite(v) and v < 0)
        ok = neg == 0 and band_neg == 0
        if ok:
            detail = "the history is essentially non-negative and the forecast and its band are never negative"
        else:
            parts = []
            if neg:
                parts.append(f"{neg} forecast steps are below zero")
            if band_neg:
                parts.append(f"{band_neg} band values are below zero")
            detail = "the history is essentially non-negative but " + " and ".join(parts)
        checks.append(_check("non_negative_when_history_is", ok, detail))
    if hist and all(math.isfinite(v) for v in hist) and p and all(math.isfinite(v) for v in p):
        lo_h, hi_h = min(hist), max(hist)
        span = hi_h - lo_h
        floor, ceil = lo_h - SCALE_MARGIN * span, hi_h + SCALE_MARGIN * span
        out = sum(1 for v in p if v < floor or v > ceil)
        checks.append(_check("plausible_scale", out == 0,
                             "the forecast stays within the history range, widened by the history's own span" if out == 0
                             else f"{out} forecast steps lie outside the history range widened by {SCALE_MARGIN:g} times "
                                  "its span", "warn"))
    return checks


# ---------------------------------------------------------------- backtest

def _flagged(result: dict) -> bool:
    return bool(result.get("flag") or result.get("flags"))


def check_backtest(result) -> list[dict]:
    """Checks on a backtest_series result: baselines present, metrics finite, TimesFM judged against the best baseline."""
    if not isinstance(result, dict):
        return [_check("has_baselines", False, "the backtest result is not a mapping of models")]
    if isinstance(result.get("series"), dict):
        # A panel backtest: the checks apply to each series that could be backtested.
        out: list[dict] = []
        for r in result["series"].values():
            if isinstance(r, dict) and "error" not in r:
                out.extend(check_backtest(r))
        return out or [_check("has_baselines", False, "no series of the panel could be backtested")]
    models = result.get("models")
    checks: list[dict] = []
    if not isinstance(models, dict) or not models:
        checks.append(_check("has_baselines", False, "the backtest names no models"))
    else:
        best = result.get("best_baseline")
        has_naive = any("naive" in str(m) for m in models)
        ok = has_naive and isinstance(best, str) and best in models
        checks.append(_check("has_baselines", ok,
                             f"a naive baseline is present and the best baseline is {best}" if ok
                             else "the backtest lacks a naive baseline or does not name the best baseline"))
        unscored = sorted(str(name) for name, m in models.items()
                          if not isinstance(m, dict) or _finite(m.get("mase")) is None)
        checks.append(_check("metrics_finite", not unscored,
                             "every model has a finite MASE" if not unscored
                             else "no finite MASE for: " + ", ".join(unscored)))
        tm = models.get("timesfm")
        tmase = _finite(tm.get("mase")) if isinstance(tm, dict) else None
        bmase = _finite(models[best].get("mase")) if isinstance(best, str) and best in models and isinstance(
            models[best], dict) else None
        if tmase is not None and bmase is not None:
            if tmase < bmase:
                checks.append(_check("beats_or_reports", True,
                                     f"TimesFM MASE {tmase:.3f} is below {best} at {bmase:.3f}"))
            elif _flagged(result):
                checks.append(_check("beats_or_reports", True,
                                     f"TimesFM MASE {tmase:.3f} does not beat {best} at {bmase:.3f}; the result is flagged"))
            else:
                checks.append(_check("model_does_not_beat_baseline", False,
                                     f"TimesFM MASE {tmase:.3f} does not beat {best} at {bmase:.3f}", "warn"))
    h = result.get("horizon")
    checks.append(_check("horizon_present", _is_int(h) and h >= 1,
                         f"the backtest horizon is {h}" if _is_int(h) and h >= 1
                         else "the backtest does not record a whole-number horizon"))
    return checks


# ---------------------------------------------------------------- deliverables

def _path_of(entry: Any) -> str | None:
    """The file path of a deliverable entry: a path string (any " (annotation)" dropped) or a {"path": ...} mapping."""
    if isinstance(entry, str):
        raw = entry.split(" (")[0].strip()
    elif isinstance(entry, dict) and isinstance(entry.get("path"), str):
        raw = entry["path"].strip()
    else:
        return None
    return raw or None


def _suffix(raw: str | None) -> str:
    return Path(raw).suffix.lower().lstrip(".") if raw else ""


def _inside(root: Path, raw: str) -> Path | None:
    """The resolved path of a deliverable if it lies under the run folder, else None."""
    p = Path(raw)
    try:
        resolved = (p if p.is_absolute() else root / p).resolve()
        resolved.relative_to(root.resolve())
    except (ValueError, OSError, RuntimeError):
        return None
    return resolved


def _sha256(path: Path) -> str | None:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def check_deliverables(files, run_dir=None) -> list[dict]:
    """Without run_dir: the list must name each expected kind (png, svg, xlsx, docx, pdf), as a warning. With run_dir:
    every listed file must exist under it, and where a sha256 is listed it must match the file on disk."""
    items = list(files) if isinstance(files, (list, tuple)) else []
    if run_dir is None:
        kinds = {_suffix(_path_of(f)) for f in items}
        missing = [k for k in EXPECTED_KINDS if k not in kinds]
        return [_check("deliverable_kinds", not missing,
                       "all five deliverable kinds are listed" if not missing
                       else "missing deliverable kinds: " + ", ".join(missing), "warn")]
    if not items:
        return [_check("deliverable_exists", False, "no deliverables are listed")]
    root = Path(run_dir)
    checks: list[dict] = []
    for entry in items:
        raw = _path_of(entry)
        if raw is None:
            checks.append(_check("deliverable_exists", False, "a deliverable entry does not name a file"))
            continue
        name = Path(raw).name
        path = _inside(root, raw)
        if path is None:
            checks.append(_check("deliverable_exists", False, f"{name} lies outside the run folder"))
            continue
        if not path.is_file():
            checks.append(_check("deliverable_exists", False, f"{name} is missing from the run folder"))
            continue
        checks.append(_check("deliverable_exists", True, f"{name} is in the run folder"))
        expected = entry.get("sha256") if isinstance(entry, dict) else None
        if isinstance(expected, str) and expected.strip():
            actual = _sha256(path)
            ok = actual is not None and actual == expected.strip().lower()
            checks.append(_check("deliverable_hash", ok,
                                 f"{name} matches its recorded sha256" if ok
                                 else f"{name} does not match its recorded sha256 (the file changed or cannot be read)"))
    return checks


# ---------------------------------------------------------------- evidence

def _ok_result(h: Any, tool: str) -> Any:
    """The result of a successful call to ``tool`` in one observation, or None."""
    if not isinstance(h, dict) or h.get("kind") != "tool" or h.get("tool") != tool:
        return None
    if h.get("error") or "result" not in h:
        return None
    res = h["result"]
    if isinstance(res, dict) and res.get("ok") is False:
        return None
    return res


def _forecast_record(h: dict) -> dict | None:
    """The forecast carried by a successful timesfm_forecast or forecast_report observation, or None."""
    res = _ok_result(h, "timesfm_forecast")
    if isinstance(res, dict):
        return res
    res = _ok_result(h, "forecast_report")
    if isinstance(res, dict) and isinstance(res.get("forecast"), dict):
        return res["forecast"]
    if isinstance(res, dict) and "n_series" in res and isinstance(res.get("series"), dict):
        # A panel pack, seen as one line per series. It is held when a series' band lost its cycle, whatever its centre line:
        # the band is TimesFM's either way (A6-03, live retail rep4: a naive centre on a flat_unexpected band was delivered).
        lost = [n for n, ln in res["series"].items() if isinstance(ln, dict) and ln.get("health") == "flat_unexpected"]
        return {"panel": True, "n_series": res["n_series"],
                "history_length": res.get("history_length"), "horizon": res.get("horizon"),
                "health": {"verdict": "flat_unexpected" if lost else "ok", "causes": [f"cycle lost: {', '.join(lost[:6])}"] if lost else []}}
    return None


def _quantile(rec: dict, level: str, key: str) -> Any:
    if key in rec:
        return rec[key]
    q = rec.get("quantiles")
    return q.get(level) if isinstance(q, dict) else None


MIN_LEDGER_STAGES = 4   # distinct analysis stages a forecast's ledger must record (proposed default, to calibrate on live runs)


def with_delegated(history) -> list:
    """The observations plus the tool calls inside each sub-agent's report, so work a sub-agent did (a ledger, a scan) counts
    for the mission. Only for checks on saved files, which say nothing about who wrote them."""
    out = []
    for h in history if isinstance(history, list) else []:
        out.append(h)
        if isinstance(h, dict) and h.get("kind") == "subagent" and isinstance(h.get("evidence"), list):
            out.extend(e for e in h["evidence"] if isinstance(e, dict) and e.get("kind") == "tool")
    return out


def _delegated_backtests(history, forecast_args: dict, digest: str | None = None) -> list[dict]:
    """The backtests a sub-agent, at any depth, ran on the series the delivered forecast read: the same saved file, or the
    same values under another name (panel round 20270101-123606, GOLD; owner, 1 January 2027).

    Panel round 20270101-101614 (SPX): the lead built the pack and a sub-agent backtested the same file; the gate read the
    lead's calls only and said the forecast was never compared. Owner, 1 January 2027: count it."""
    source = forecast_args.get("source") if isinstance(forecast_args, dict) else None
    if not (isinstance(source, dict) and source.get("run_id") and source.get("file")):
        source = None
    if source is None and not digest:
        return []

    def walk(items):
        for h in items if isinstance(items, list) else []:
            if isinstance(h, dict) and h.get("kind") == "subagent":
                yield from walk(h.get("evidence"))
            elif isinstance(res := _ok_result(h, "backtest_series"), dict) and isinstance(h.get("args"), dict) \
                    and ((source and h["args"].get("source") == source) or (digest and res.get("series_digest") == digest)):
                yield res

    return [res for h in history if isinstance(h, dict) and h.get("kind") == "subagent" for res in walk(h.get("evidence"))]


def _forecast_on_record(history) -> bool:
    """Whether any agent, the lead or a sub-agent at any depth, holds a successful forecast. A season simulation is the
    forecast of a sports mission (Round 14, EPL).

    Panel round 20270101-195714 (GOLD): only sub-agents forecast, and the gate said no forecast result was stored.
    Owner, 1 January 2027: count them."""
    return any(isinstance(h, dict) and (_forecast_record(h) or _ok_result(h, "simulate_season") is not None
                                        or (h.get("kind") == "subagent" and _forecast_on_record(h.get("evidence"))))
               for h in (history if isinstance(history, list) else []))


PACK_TOOLS = ("forecast_report", "scenario_forecast", "timesfm_forecast")


def with_pack(history) -> list:
    """The observations, with the forecast a sub-agent made standing beside its report when the lead made none of its own.

    GOLD (2026-12-23): a lane ran the forecast and reported its end as 2,666, one member's figure; the stored centre was 3,576. Every
    check of the answer against the forecast read the lead's own calls only, so none could say which was right. Left alone when several
    agents forecast, because nothing says which of theirs the answer gives."""
    rows = history if isinstance(history, list) else []

    def packs(items) -> list:
        return [h for h in items if isinstance(h, dict) and any(isinstance(_ok_result(h, t), dict) for t in PACK_TOOLS)]

    if packs(rows):
        return rows
    made = [(i, found) for i, h in enumerate(rows) if isinstance(h, dict) and h.get("kind") == "subagent"
            and (found := packs(h.get("evidence") if isinstance(h.get("evidence"), list) else []))]
    if len(made) != 1:
        return rows
    i, found = made[0]
    return [*rows[:i + 1], *found, *rows[i + 1:]]


# The ledger a cell saves: out/ledger.json, or a named variant such as out/ledger_full.json (live Beijing 3581d07d, 2026-11-23:
# seven decisions were saved as ledger_full.json, which this check did not read, so the mission reported zero stages).
LEDGER_FILE = re.compile(r"out/ledger[^/]*\.json")


def _saved_ledgers(history, run_root) -> list[list]:
    """The entries of every saved ledger in this mission (newest first). A step that saved the ledger and then failed later in
    the cell still saved it: the file is the evidence. Unreadable or unsafe paths are skipped."""
    out: list[list] = []
    for h in reversed(with_delegated(history)):
        res = h.get("result") if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == "sandbox_python" else None
        if not isinstance(res, dict) or not isinstance(res.get("run_id"), str) or "/" in res["run_id"] or ".." in res["run_id"]:
            continue
        entries: list = []
        read = False
        for path in [_output_path(o) for o in (res.get("outputs") or [])]:
            if not LEDGER_FILE.fullmatch(path):
                continue
            try:
                doc = json.loads((Path(run_root) / res["run_id"] / path).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(doc, list):
                entries.extend(doc)
                read = True
        if read:
            out.append(entries)
    return out


def ledger_stages(history, run_root) -> int | None:
    """The distinct stages (with a finding and a decision each) in the newest saved ledger of this mission. None when
    ``run_root`` is unknown, so a caller can tell "zero" from "cannot look". The newest, not the best: a later cell that saved
    an empty ps.Ledger() over the record must be seen (live WTI rep3, A4-05, measured: the file of run d908f0a5 is [])."""
    if run_root is None:
        return None
    ledgers = _saved_ledgers(history, run_root)
    if not ledgers:
        return 0
    stages = {str(e.get("stage", "")).strip().lower() for e in ledgers[0]
              if isinstance(e, dict) and str(e.get("finding", "")).strip() and str(e.get("decision", "")).strip()}
    return len(stages - {""})


def check_ledger_kept(history, run_root) -> dict | None:
    """Warns when a later saved ledger of the mission holds fewer entries than an earlier one: a record was overwritten (A4-05,
    live WTI rep3). None when no ledger was saved or ``run_root`` is unknown."""
    if run_root is None:
        return None
    ledgers = list(reversed(_saved_ledgers(history, run_root)))      # oldest first
    if not ledgers:
        return None
    peak = 0
    for entries in ledgers:
        n = len(entries)
        if n < peak:
            return _check("ledger_kept", False,
                          f"a later saved ledger holds {n} entries, fewer than the {peak} an earlier ledger of this mission "
                          "holds: a record was overwritten. Load the earlier ledger with ps.Ledger.open(path) before adding "
                          "to it, then save", "warn")
        peak = max(peak, n)
    return _check("ledger_kept", True, f"the saved ledgers never shrink (the largest holds {peak} entries)", "warn")


def _saved_scan_findings(history, run_root) -> list[dict] | None:
    """The findings of the latest scan the mission saved (out/scan*.json in the last run that wrote one and can be read).
    None when no scan was saved or the files cannot be read.

    Live electricity c1154fd1 (2026-11-23): the check read every scan the mission had ever saved, 838 findings from several
    scans, so an earlier 15-entity scan's censoring.stockout_runs and schema.missing_column blocked a 60-client answer. The
    decision API reads only the current scan, so those ids could never be decided. A later scan replaces an earlier one.
    """
    if run_root is None:
        return None
    latest: list[dict] | None = None
    seen = False
    for h in with_delegated(history):
        res = h.get("result") if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == "sandbox_python" else None
        if not isinstance(res, dict) or not isinstance(res.get("run_id"), str) or "/" in res["run_id"] or ".." in res["run_id"]:
            continue
        for o in res.get("outputs") or []:
            path = _output_path(o)
            if not SCAN_FILE.fullmatch(path):
                continue
            seen = True
            try:
                doc = json.loads((Path(run_root) / res["run_id"] / path).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(doc, dict) and isinstance(doc.get("findings"), list):
                latest = [f for f in doc["findings"] if isinstance(f, dict)]
    return latest if seen and latest is not None else None


def check_scan_decisions(history, run_root) -> dict | None:
    """Every blocker and major finding in the saved scan has a ledger decision that names its id (audit item 17: the scan's
    blockers were not enforced; a forecast could be built on a table the scan said was broken). A finding is recorded when a
    ledger entry's stage, finding or decision text contains its id, such as ``time.duplicate_timestamps``. None when no scan
    was saved or the sandbox folder cannot be read; the scan check reports the missing scan."""
    findings = _saved_scan_findings(history, run_root)
    if findings is None:
        return None
    required = sorted({f["id"] for f in findings if f.get("severity") in ("blocker", "major") and isinstance(f.get("id"), str)})
    if not required:
        return _check("scan_decisions_recorded", True, "the scan raised no blocker or major finding to decide on")
    texts = [" ".join(str(e.get(k, "")) for k in ("stage", "finding", "decision")) for entries in _saved_ledgers(history, run_root)
             for e in entries if isinstance(e, dict)]
    missing = [i for i in required if not any(i in t for t in texts)]
    if not missing:
        return _check("scan_decisions_recorded", True,
                      f"the ledger records a decision for each of the {len(required)} blocker and major findings in the scan")
    return _check("scan_decisions_recorded", False,
                  f"the scan has blocker or major findings with no ledger decision: {', '.join(missing[:8])}"
                  + (f" and {len(missing) - 8} more" if len(missing) > 8 else "")
                  + "; the usual way to record each one is ps.Ledger().add(stage, finding, decision), with the finding id in the text"
                  + _decision_recipe(findings, missing, history, run_root))


STAGE_OF = {"time": "time index", "coverage": "coverage", "values": "values", "zeros": "zeros and censoring",
            "censoring": "zeros and censoring", "changepoints": "outliers and level shifts",
            "outliers": "outliers and level shifts", "season": "seasonality"}


def _scope_text(names: list[str], show: int = 3) -> str:
    """"all", one name, or "14 series: MT_001, MT_004, MT_009 and 11 more"."""
    if len(names) == 1:
        return names[0]
    head = ", ".join(names[:show])
    return f"{len(names)} series: {head}" + (f" and {len(names) - show} more" if len(names) > show else "")


def _ledger_carry(history) -> str:
    """How a cell opens the newest saved ledger: the carry item and the Ledger.open call, or a new ledger when none is saved."""
    newest = next((h["result"]["run_id"] for h in reversed(with_delegated(history))
                   if isinstance(h, dict) and h.get("tool") == "sandbox_python" and isinstance(h.get("result"), dict)
                   and any(LEDGER_FILE.fullmatch(_output_path(o)) for o in (h["result"].get("outputs") or []))), None)
    ledger_path = next((_output_path(o) for h in reversed(with_delegated(history))
                        if isinstance(h, dict) and h.get("tool") == "sandbox_python" and isinstance(h.get("result"), dict)
                        and h["result"].get("run_id") == newest
                        for o in (h["result"].get("outputs") or []) if LEDGER_FILE.fullmatch(_output_path(o))), "out/ledger.json")
    return (f"carry=[{{run_id: '{newest}', file: '{ledger_path}'}}], then led = ps.Ledger.open('in/carried/{ledger_path.split('/')[-1]}')"
            if newest else "led = ps.Ledger()")


LEDGER_STAGE_NAMES = ("time index", "coverage", "zeros and censoring", "outliers and level shifts", "seasonality")


def _stage_recipe(history, run_root) -> str:
    """The cell that adds the stages the newest ledger still lacks, by name, when every scan finding is already decided.

    Panel round 3 NGSTORAGE and SPX (2026-11-26): changepoints and outliers both count as "outliers and level shifts", so
    four decisions made three stages; the recipe was blank because no scan id was open, and the lead spent eight cells
    guessing which stage was missing."""
    ledgers = _saved_ledgers(history, run_root)
    recorded = {str(e.get("stage", "")).strip().lower() for e in (ledgers[0] if ledgers else [])
                if isinstance(e, dict) and str(e.get("finding", "")).strip() and str(e.get("decision", "")).strip()}
    need = MIN_LEDGER_STAGES - len(recorded - {""})
    missing = [s for s in LEDGER_STAGE_NAMES if s not in recorded][:max(need, 0)]
    if not missing:
        return ""
    adds = "; ".join(f"led.add('{s}', '<what you checked and the measured result>', '<your decision and why>')"
                     for s in missing)
    return (f"; recorded stages: {', '.join(sorted(recorded - {''})) or 'none'}. Missing: {', '.join(missing)}. One cell does "
            f"it: {_ledger_carry(history)}; {adds}; led.save()")


def _decision_recipe(findings: list[dict], missing: list[str], history, run_root) -> str:
    """The cell that closes the check, in this mission's own names: the ledger to carry, and one add per undecided major
    finding with its scope. The decision text is left for the planner to write.

    Live Beijing rep5 (2026-11-23): the check named changepoints.level_shift; the planner read the scan six times, read the
    ledger with code that expected {'entries': ...} (the file is a list), saw nothing, and finished three more times."""
    # One add per finding id, its scopes folded into one list (live electricity rep9, 60 clients: the first six rows were all
    # censoring.plateau for six clients, so the recipe covered one of the eight ids, and 480 adds were never going to be written).
    scopes: dict[str, list[str]] = {}
    for f in findings:
        if f.get("id") in missing:
            got = scopes.setdefault(f["id"], [])
            if str(f.get("scope")) not in got:
                got.append(str(f.get("scope")))
    rows = [(i, _scope_text(scopes[i])) for i in missing if i in scopes]
    carry = _ledger_carry(history)
    # led.decide reads the stage and the finding text from the saved scan, so the cell has no scan parsing to get wrong
    # (live retail_biz rep5: guards on scan keys that do not exist skipped both adds, and the save changed nothing).
    adds = "; ".join(f"led.decide('{i}', '<your decision and why>')  # {scope}" for i, scope in rows)
    scan_at = next(((h["result"]["run_id"], p) for h in reversed(with_delegated(history))
                    if isinstance(h, dict) and h.get("tool") == "sandbox_python" and isinstance(h.get("result"), dict)
                    for p in [_output_path(o) for o in (h["result"].get("outputs") or [])] if SCAN_FILE.fullmatch(p)), None)
    scan_carry = (f" Carry the scan too ({{run_id: '{scan_at[0]}', file: '{scan_at[1]}'}}) so decide can read it."
                  if scan_at else "")
    return (f". The usual route is one cell: {carry}; {adds}; led.save(). led.decide reads the stage and the finding text from "
            f"the saved scan itself, so your code need not parse the scan file, and one call covers every series it names.{scan_carry}")


def scan_ran(history) -> bool:
    """True when an analysis step saved the dataset scan (``prophet_scan.write_scan`` writes ``out/scan.json``). A step that
    saved it and failed later in the cell still saved it: the listed output is the evidence."""
    for h in with_delegated(history):
        res = h.get("result") if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == "sandbox_python" else None
        # out/scan.json, or one scan per entity (out/scan_<name>.json): live, a 12-station panel saved per-station scans and
        # re-ran its profiling 9 times because this item never ticked.
        if isinstance(res, dict) and any(SCAN_FILE.fullmatch(_output_path(o)) for o in (res.get("outputs") or [])):
            return True
    return False


SCAN_FILE = re.compile(r"out/scan[^/]*\.json")


def _output_path(o: Any) -> str:
    return str(o.get("path", "")) if isinstance(o, dict) else str(o).split(" (")[0]


def check_scan(history, run_root) -> dict | None:
    """The forecast's data was scanned: duplicates, grid, gaps, scale, censoring, breaks and the rest ran as one battery and
    its findings were saved. None when ``run_root`` is unknown, as for the ledger."""
    if run_root is None:
        return None
    ok = scan_ran(history)
    return _check("data_scanned", ok,
                  "the dataset scan was run and saved" if ok else
                  "the dataset scan was never saved; the usual route is `import prophet_scan as sc; r = sc.scan(df, time_col, value_col); "
                  "sc.write_scan(r)` in a sandbox step, then the blocker and major findings each get a ledger decision")


CONTROL_OPTIONS = ("context_points", "ignore_ranges", "znorm", "symmetric_averaging")   # drivers (covariates) are inputs, not tuning


SELECTION_LIMIT = 3       # configurations a planner may try on one series before the choice is reported as an optimistic selection


def used_controls(args: dict, n_points: int | None = None) -> list[str]:
    """The TimesFM tuning options a forecast call switched on (a false or empty value is the default). A context window that
    covers the whole history is a no-op, not a treatment: the default already uses every point (A6-08; live retail rep4 used
    context_points=504 on 504 points, measured configured_vs_default_pct 0.0, and counted it as tested). The history length is
    ``n_points`` when known, else the length of the call's ``values``."""
    if n_points is None and isinstance(args.get("values"), list):
        n_points = len(args["values"])
    out: list[str] = []
    for k in CONTROL_OPTIONS:
        v = args.get(k)
        if not v:
            continue
        if k == "context_points" and _is_int(v) and _is_int(n_points) and v >= n_points:
            continue
        out.append(k)
    return out


def check_selection(history) -> dict | None:
    """Warns when more than SELECTION_LIMIT distinct treatment configurations were backtested on the mission's series. Each
    configured backtest is scored on the windows it was chosen on, with no multiplicity control, so the best of many is
    optimistic (A6-08). A warning. None when no configured backtest ran."""
    obs = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    configs = set()
    for h in obs:
        if not isinstance(h.get("args"), dict) or _ok_result(h, "backtest_series") is None:
            continue
        used = used_controls(h["args"])
        if used:
            configs.add(tuple((k, str(h["args"].get(k))) for k in used))
    if not configs:
        return None
    if len(configs) > SELECTION_LIMIT:
        return _check("controls_selection", False,
                      f"{len(configs)} treatment configurations were backtested on the same series; the best of them is optimistic "
                      f"(more than {SELECTION_LIMIT} tried). Report the number tried, or confirm the choice with control_lab",
                      "warn")
    return _check("controls_selection", True,
                  f"{len(configs)} treatment configuration(s) backtested, within the {SELECTION_LIMIT} allowed", "warn")


# The lab candidates that measure each hand-set treatment. The lab's own candidates are close to the planner's options, not
# identical: ctx_* are context windows (not an exact point count), ignore/replace_outliers are automatic (not the planner's
# ranges). The check accepts the closest measured candidate and says so in its detail.
TREATMENT_CANDIDATES = {
    "context_points": ("ctx_2h", "ctx_4h", "ctx_8h", "ctx_season"),
    "ignore_ranges": ("ignore_outliers", "replace_outliers"),
    "znorm": ("znorm",),
    "symmetric_averaging": ("symmetric_averaging",),
    "past_covariates": ("with_covariates",),
    "future_covariates": ("with_covariates",),
}


def check_controls(history, args: dict, record: dict | None = None) -> dict | None:
    """A forecast that tunes TimesFM by hand (shorter context, ignored points, znorm, symmetric averaging) needs a
    ``control_lab`` result on the history: measured evidence that the treatment helps, because measured evidence so far says
    most do not. Blocking when no lab measured it. Audit item 18: a lab counts only when it measured THIS forecast, so it must
    have run on the same horizon and series length (``record`` is the forecast's own record), and its table must hold a
    candidate for each treatment the forecast uses. A warning when the lab recommended the default or another treatment."""
    rec_cfg = record.get("config") if isinstance(record, dict) and isinstance(record.get("config"), dict) else {}
    used = used_controls(args, rec_cfg.get("history_points"))
    if not used:
        return None
    labs = [r for h in history if isinstance(r := _ok_result(h, "control_lab"), dict)]
    # backtest_series with the same options also scores default TimesFM on the same windows, which is the same measurement
    # (live WTI: control_lab cannot take explicit ignore_ranges, so the planner could not satisfy this check and stalled).
    configured = [r for h in history if isinstance(r := _ok_result(h, "backtest_series"), dict)
                  and isinstance(r.get("configured_vs_default_pct"), (int, float))
                  and set(used) <= set(used_controls(h.get("args") or {}))]
    if configured and not labs:
        gain = configured[-1]["configured_vs_default_pct"]
        if gain > 0:
            return _check("controls_tested", True, f"backtest_series measured the configuration {gain:+.1f}% against default TimesFM")
        return _check("controls_tested", False, f"backtest_series measured the configuration {gain:+.1f}% against default "
                      f"TimesFM, yet the forecast uses {', '.join(used)}", "warn")
    if not labs:
        return _check("controls_tested", False,
                      f"the forecast uses {', '.join(used)} but control_lab never ran; test the treatment on a leak-free "
                      "walk-forward comparison, or forecast with the default")
    cfg = record.get("config") if isinstance(record, dict) and isinstance(record.get("config"), dict) else {}
    want_h = cfg.get("horizon", args.get("horizon"))
    want_n = cfg.get("history_points")
    matching = [r for r in labs if (not _is_int(want_h) or r.get("horizon") == want_h)
                and (not _is_int(want_n) or r.get("points") == want_n)]
    if not matching:
        return _check("controls_tested", False,
                      f"control_lab ran on {labs[-1].get('points')} points at horizon {labs[-1].get('horizon')}, but the forecast "
                      f"is {want_n} points at horizon {want_h}: the lab did not test this forecast. Run control_lab on the same "
                      "series and horizon")
    lab = matching[-1]
    # The planner sees the lab through its compact observation, which lists every measured candidate in ``measured``.
    measured = {str(n) for n in (lab.get("measured") or [])} | {str(row.get("name")) for row in (lab.get("table") or [])
                                                             if isinstance(row, dict)}
    untested = [t for t in used if not set(TREATMENT_CANDIDATES.get(t, ())) & measured]
    if untested:
        return _check("controls_tested", False,
                      f"control_lab did not measure {', '.join(untested)} on this series (its table has {sorted(measured)[:12]}); "
                      "name the matching candidate in control_lab's candidates and run it again")
    rec = lab.get("recommended")
    if rec == "keep the default":
        return _check("controls_tested", False,
                      f"control_lab recommended keeping the default, yet the forecast uses {', '.join(used)}", "warn")
    chosen = rec.get("candidate") if isinstance(rec, dict) else None
    tested_treatments = {t for t in used if set(TREATMENT_CANDIDATES.get(t, ())) & {chosen}}
    if chosen is not None and not tested_treatments:
        return _check("controls_tested", False,
                      f"control_lab recommended {chosen}, not the treatment the forecast uses ({', '.join(used)})", "warn")
    return _check("controls_tested", True, "control_lab measured the forecast's own series and horizon and the treatment was tested")


def delivered_verdict(obs: list) -> str | None:
    """The health verdict of the pack the person receives.

    A later timesfm_forecast is a diagnostic. It does not replace the newest forecast_report.
    With no pack, the last forecast is what the answer delivers.
    """
    pack = last = None
    for h in obs if isinstance(obs, list) else []:
        if not isinstance(h, dict):
            continue
        rec = _forecast_record(h)
        verdict = delivered_health(rec) if isinstance(rec, dict) else None
        if not verdict:
            continue
        last = str(verdict)
        if h.get("tool") == "forecast_report":
            pack = last
    return pack or last


def delivered_health(rec: dict) -> str | None:
    """The health verdict of the band the pack delivers. The band is TimesFM's whatever centre line is drawn (forecast_report
    shifts it, it does not redraw it), so a simple rule as the centre does not clear a flat band. Live retail rep4 (measured):
    centre naive, health flat_unexpected, and the answer quoted "80% range 810k to 1.57m" built on that band. An earlier
    version returned "centre_rule:<rule>" here and let such a band through (A6-03)."""
    health = rec.get("health") if isinstance(rec, dict) else None
    return health.get("verdict") if isinstance(health, dict) else None


def check_ledger(history, run_root) -> dict | None:
    """The analyst's ledger: a sandbox step saved ``out/ledger.json`` (``ps.Ledger.save``) with a finding and a decision for at
    least ``MIN_LEDGER_STAGES`` distinct stages. A forecast whose data was never broken down and decided on leaves no such
    record. None when ``run_root`` is unknown, so the check is skipped where the sandbox folder cannot be read."""
    best = ledger_stages(history, run_root)
    if best is None:
        return None
    ok = best >= MIN_LEDGER_STAGES
    return _check("analysis_ledger", ok,
                  f"the analysis ledger records {best} stages with a finding and a decision" if ok else
                  f"the analysis ledger records {best} stages; a forecast needs at least {MIN_LEDGER_STAGES} (time index, coverage, "
                  "zeros and censoring, outliers and level shifts, seasonality) with a finding and a decision each; the usual way to save "
                  "them is ps.Ledger().save() in a sandbox step")


RESEARCH_TOOLS = ("web_research", "web_search", "web_fetch")


def _briefing(res: Any) -> bool:
    """True when a tool result holds something a reader can use: a non-empty body, and not marked ok False."""
    if isinstance(res, dict):
        if res.get("ok") is False:
            return False
        return any(v not in (None, "", [], {}) for k, v in res.items() if k not in ("ok", "error", "status"))
    if isinstance(res, (list, tuple)):
        return len(res) > 0
    return isinstance(res, str) and bool(res.strip())


def researched(history) -> bool:
    """True once a usable outside-context briefing exists: a web call returned content, or a researcher sub-agent gave a
    non-empty answer or its own web calls returned content. A failed or empty attempt does not tick the item, so the planner
    must research again or say plainly why research was not possible (A3-02; live WTI rep4: the researcher returned answer ""
    with "research briefing is incomplete", and the item ticked anyway)."""
    for h in history if isinstance(history, list) else []:
        if not isinstance(h, dict):
            continue
        if h.get("kind") == "tool" and h.get("tool") in RESEARCH_TOOLS:
            if not h.get("error") and _briefing(h.get("result")):
                return True
        if h.get("kind") == "subagent" and h.get("agent_type") == "researcher":
            if isinstance(h.get("answer"), str) and h["answer"].strip():
                return True
            for e in h.get("evidence") if isinstance(h.get("evidence"), list) else []:
                if (isinstance(e, dict) and e.get("kind") == "tool" and e.get("tool") in RESEARCH_TOOLS
                        and not e.get("error") and _briefing(e.get("result"))):
                    return True
    return False


def data_entity_count(history) -> tuple[int, str] | None:
    """How many entities the uploaded data holds, read from inspect_data: the unique count of its one grouping column, with
    the column's name. None when no inspection found exactly one grouping column with two or more values.

    Live Beijing rep4 (2026-11-23): the lead built every backtest and the pack from one analyst's file of 3 stations. The
    panel check read the expected count from those same results, so 3 of 3 looked complete; the data held 12."""
    obs = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    best: tuple[int, str] | None = None
    for h in obs:
        if _ok_result(h, "inspect_data") is None:
            continue
        # The full result when it was kept (round 4), else the planner's compact view, whose columns are lines such as
        # "entity: text, unique=60; e.g. [...]" and whose layout hints sit at the top (live rep6: only that view was read).
        r = h["full"] if isinstance(h.get("full"), dict) else h["result"]
        prof = r.get("profile") if isinstance(r.get("profile"), dict) else r
        groups = [g for hint in prof.get("layout_hints") or [] if isinstance(hint, str)
                  for g in re.findall(r"grouping column\(s\) \[([^\]]*)\]", hint)]
        names = [n.strip().strip("'\"") for g in groups for n in g.split(",") if n.strip()]
        if len(names) != 1:
            continue
        k = None
        for col in prof.get("columns") or []:
            if isinstance(col, dict) and col.get("name") == names[0]:
                k = col.get("unique")
            elif isinstance(col, str) and col.split(":", 1)[0].strip() == names[0]:
                m = re.search(r"\bunique=(\d+)", col)
                k = int(m.group(1)) if m else None
        if _is_int(k) and k >= 2 and (best is None or k > best[0]):
            best = (k, names[0])
    return best


def panel_build_cell(history) -> str | None:
    """The one cell that saves every entity of the uploaded long table as a panel file, in this data's own names: the file,
    the grouping, time and value columns read from inspect_data. None unless exactly one time column and one grouping column
    are found; with several numeric columns the value column is left for the planner to choose.

    Live electricity rep12 (measured, 2026-11-23): the only panel backtest covered one analyst's 15 clients; the coverage note
    said to build all 60 "with pl.panel(df, entity='entity', ...)", and the lead re-ran one cell that listed the entities three
    times, then stalled with no forecast."""
    counted = data_entity_count(history)
    if counted is None:
        return None
    for h in reversed([h for h in history if isinstance(h, dict)]):
        if _ok_result(h, "inspect_data") is None:
            continue
        r = h["full"] if isinstance(h.get("full"), dict) else h["result"]
        prof = r.get("profile") if isinstance(r.get("profile"), dict) else r
        cols = []
        for col in prof.get("columns") or []:
            if isinstance(col, dict):
                cols.append((str(col.get("name")), str(col.get("kind"))))
            elif isinstance(col, str) and ":" in col:
                name, rest = col.split(":", 1)
                cols.append((name.strip(), rest.strip().split(",")[0].strip()))
        times = [n for n, k in cols if k == "time"]
        values = [n for n, k in cols if k == "number" and n != counted[1]]
        file = (h.get("args") or {}).get("file") or r.get("file")
        if len(times) != 1 or not values or not isinstance(file, str):
            return None
        value = values[0] if len(values) == 1 else "<value column>"
        return (f"df = pd.read_csv('in/{file}'); series, report = pl.panel(df, entity='{counted[1]}', time='{times[0]}', "
                f"value='{value}'); print(len(series), 'series'); pl.save_panel(series)  # writes out/series.json; then "
                f"panel_backtest and forecast_report with source {{run_id of this cell, file: 'out/series.json'}}")
    return None


def result_entities(result) -> int | None:
    """How many series a forecast or backtest result covers: n_series, entities (panel_backtest) or its series table."""
    if not isinstance(result, dict):
        return None
    for key in ("n_series", "entities"):
        if _is_int(result.get(key)):
            return result[key]
    return None


def panel_entities(history) -> dict | None:
    """For a panel mission (a result naming more than one series): how many entities the mission has, how many the newest
    forecast delivered, and which are missing when the names are known. None when no panel result was seen (A3-12; live
    Beijing: 12 stations in the panel, the forecast held 10, and the answer said "all 12")."""
    obs = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    expected = None
    names = None
    delivered = None
    delivered_names = None
    not_shown = 0
    for h in obs:
        for tool in ("backtest_series", "forecast_report", "timesfm_forecast"):
            r = _ok_result(h, tool)
            if not isinstance(r, dict):
                continue
            if _is_int(r.get("n_series")) and r["n_series"] > 1:
                expected = r["n_series"]
                if tool == "backtest_series" and isinstance(r.get("series"), dict):
                    names = list(r["series"])
            if tool != "backtest_series" and isinstance(r.get("series"), dict):
                delivered_names = list(r["series"])
                not_shown = r.get("not_shown") if _is_int(r.get("not_shown")) else 0
                delivered = len(delivered_names) + not_shown
            elif tool != "backtest_series" and _is_int(r.get("series_count")):
                delivered, delivered_names, not_shown = r["series_count"], None, 0
    data = data_entity_count(obs)
    if data is not None and delivered is not None and data[0] > (expected or 0):
        expected, names = data[0], None      # the data holds more entities than any result covered
    if expected is None or expected < 2:
        return None
    missing = None
    if names is not None and delivered_names is not None and not not_shown:
        missing = [n for n in names if n not in delivered_names]
    return {"expected": expected, "delivered": delivered or 0, "missing": missing}




def _ledger_recipe(history, run_root) -> str:
    """The cell that fills the ledger from the saved scan: one led.decide per finding id, blockers and majors first.

    Live retail_biz rep6 (measured, 2026-11-23): with the scan saved and this item open, the lead printed the scan's findings
    in eleven cells and its rescue analyst in fourteen more, and no decision was recorded; the mission stalled with no
    forecast. The item said what was missing, not how to close it."""
    findings = _saved_scan_findings(history, run_root) or []
    rank = {"blocker": 0, "major": 1, "minor": 2, "info": 3}
    ids: list[str] = []
    for f in sorted((f for f in findings if isinstance(f.get("id"), str)), key=lambda f: rank.get(f.get("severity"), 4)):
        if f["id"] not in ids:
            ids.append(f["id"])
    if not ids:
        return _stage_recipe(history, run_root)
    texts = [" ".join(str(e.get(k, "")) for k in ("stage", "finding", "decision")) for entries in _saved_ledgers(history, run_root)
             for e in entries if isinstance(e, dict)]
    open_ids = [i for i in ids if not any(i in t for t in texts)][:8]
    if not open_ids:
        return _stage_recipe(history, run_root)
    return ("; " + _decision_recipe(findings, open_ids, history, run_root).lstrip(". ")
            + ". Printing the scan again does not count: only saved decisions do")


SERIES_FILE = re.compile(r"out/series(?:_[^/]+)?\.json\Z")
SERIES_ITEM = ("save a numeric series (out/series.json from save_series or save_panel, "
               "or bind_series accepted)")


def _observations(history) -> list:
    return [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []


def stored_web_fetch_urls(history) -> list[str]:
    """Urls of pages web_fetch stored. A failed call, including one given search queries, is not a stored page."""
    urls: list[str] = []
    for h in _observations(history):
        if h.get("kind") != "tool" or h.get("tool") != "web_fetch" or h.get("error"):
            continue
        res = h.get("result")
        if not isinstance(res, dict) or res.get("ok") is False:
            continue
        args = h.get("args") if isinstance(h.get("args"), dict) else {}
        url = args.get("url")
        if isinstance(url, str) and url and url not in urls:
            urls.append(url)
    return urls


def html_download_urls(history) -> list[str]:
    """Download urls whose error is an HTML page. The class comes from diagnose_failure."""
    urls: list[str] = []
    for h in _observations(history):
        if h.get("kind") != "tool" or h.get("tool") != "download_web_data" or not h.get("error"):
            continue
        if diagnose_failure(str(h.get("error"))).get("signal") != "html_page":
            continue
        args = h.get("args") if isinstance(h.get("args"), dict) else {}
        url = args.get("url")
        if isinstance(url, str) and url and url not in urls:
            urls.append(url)
    return urls


def extract_target_urls(history) -> list[str]:
    """The stored page to extract. Prefer the url the HTML download already tried, and keep at most three."""
    stored = stored_web_fetch_urls(history)
    matched = [url for url in html_download_urls(history) if url in stored]
    return (matched or stored)[:3]


def _column_kinds(res: Any) -> set[str]:
    if not isinstance(res, dict):
        return set()
    prof = res.get("profile") if isinstance(res.get("profile"), dict) else {}
    cols = prof.get("columns") if isinstance(prof.get("columns"), list) else res.get("columns")
    if not isinstance(cols, list):
        return set()
    kinds: set[str] = set()
    for col in cols:
        if isinstance(col, dict):
            kind = col.get("kind")
        elif isinstance(col, str) and ":" in col:
            kind = col.split(":", 1)[1].strip().split(",", 1)[0].strip()
        else:
            kind = ""
        if isinstance(kind, str) and kind:
            kinds.add(kind)
    return kinds


def _profile_has_time_and_number(res: Any) -> bool:
    kinds = _column_kinds(res)
    return "time" in kinds and "number" in kinds


def _table_has_numbers_and_no_time(history) -> bool:
    """An inspected table has a number column and no time column. One shared date is not stored as a time column."""
    saw_number = saw_time = False
    for h in _observations(history):
        kinds = _column_kinds(_ok_result(h, "inspect_data"))
        saw_number = saw_number or "number" in kinds
        saw_time = saw_time or "time" in kinds
    return saw_number and not saw_time


def _saved_series_file(h: Any) -> bool:
    res = _ok_result(h, "sandbox_python")
    if not isinstance(res, dict):
        return False
    return any(SERIES_FILE.fullmatch(_output_path(o)) for o in (res.get("outputs") or []))


def _series_documents(history, run_root) -> list:
    """Parsed series files. None means the name was saved and the bytes could not be read."""
    docs: list = []
    for h in _observations(history):
        res = _ok_result(h, "sandbox_python")
        if not isinstance(res, dict) or not isinstance(res.get("run_id"), str):
            continue
        run_id = res["run_id"]
        if "/" in run_id or ".." in run_id:
            continue
        for output in res.get("outputs") or []:
            path = _output_path(output)
            if not SERIES_FILE.fullmatch(path):
                continue
            if run_root is None:
                docs.append(None)
                continue
            try:
                doc = json.loads((Path(run_root) / run_id / path).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                docs.append(None)
                continue
            docs.append(doc if isinstance(doc, dict) else None)
    return docs


def _has_two_distinct_dates(doc: dict) -> bool:
    series, dates = doc.get("series"), doc.get("dates")
    pairs: list[tuple] = []
    if isinstance(series, list):
        pairs.append((series, dates if isinstance(dates, list) else []))
    elif isinstance(series, dict) and isinstance(dates, dict):
        pairs.extend((vals, dates.get(name) or []) for name, vals in series.items() if isinstance(vals, list))
    for vals, stamps in pairs:
        if isinstance(stamps, list) and len(stamps) == len(vals) and len({str(item) for item in stamps}) > 1:
            return True
    return False


def _undated_list_is_not_a_path(history, run_root) -> bool:
    """A number table with no time column, saved as a list with no dates, is not a path through time."""
    if not _table_has_numbers_and_no_time(history):
        return False
    docs = [doc for doc in _series_documents(history, run_root) if isinstance(doc, dict)]
    return bool(docs) and not any(_has_two_distinct_dates(doc) for doc in docs)


def numeric_series_ready(history, run_root=None) -> bool:
    """True when the evidence holds a numeric series the model tools can read.

    A scan or a ledger does not count. A profile with a time column and a number column can pass on one row.
    A table with numbers and no time column does not make an undated list a path."""
    skip_undated = _undated_list_is_not_a_path(history, run_root)
    for h in _observations(history):
        if _saved_series_file(h) and not skip_undated:
            return True
        bound = _ok_result(h, "bind_series")
        if isinstance(bound, dict) and bound.get("status") == "accepted" and not _one_time_many_rows(bound):
            return True
        if _profile_has_time_and_number(_ok_result(h, "inspect_data")):
            return True
        if any(isinstance(_ok_result(h, tool), dict)
               for tool in ("timesfm_forecast", "backtest_series", "panel_backtest", "forecast_report")):
            return True
    return False


def _extract_found_a_table(history) -> bool:
    for h in _observations(history):
        res = _ok_result(h, "extract_page_tables")
        if isinstance(res, dict) and isinstance(res.get("candidates"), list) and res["candidates"]:
            return True
    return False


def _one_time_many_rows(result: dict) -> bool:
    """Many rows that share one time are a cross-section. One row can still be a short series."""
    times = result.get("distinct_times")
    rows = result.get("row_count")
    return times == 1 and isinstance(rows, int) and not isinstance(rows, bool) and rows > 1


def _bound_cross_section(history) -> bool:
    return any(_one_time_many_rows(res) for h in _observations(history)
               if isinstance(res := _ok_result(h, "bind_series"), dict) and res.get("status") == "accepted")


def series_item_detail(history, run_root=None) -> str:
    """What to do before a model comparison. The url is one web_fetch already stored."""
    if _undated_list_is_not_a_path(history, run_root) or _bound_cross_section(history):
        return ("the table has one time and many rows, so a list of its numbers is not a path. "
                "Save one entity across dates, or say the path is not in the table.")
    urls = extract_target_urls(history)
    if html_download_urls(history) and urls and not _extract_found_a_table(history):
        named = ", ".join(f"'{url}'" for url in urls)
        return f"the stored page is not extracted yet; extract_page_tables can read {named}."
    if _extract_found_a_table(history):
        return "a table candidate is extracted; bind_series or out/series.json would make it a numeric series."
    return ("no numeric series is saved yet. out/series.json from save_series or save_panel, or an accepted bind_series, "
            "would make one. A scan or a ledger is not a series.")


_HOME = re.compile(r"^(?:home(?:[ _]?team)?|hometeam|team ?1|team1)$", re.I)
_AWAY = re.compile(r"^(?:away(?:[ _]?team)?|awayteam|visitor(?:[ _]?team)?|team ?2|team2)$", re.I)


def match_results_landed(obs: list) -> bool:
    """True when a downloaded or inspected table has a home-team column and an away-team column: a match results file."""
    for h in obs:
        for tool in ("download_web_data", "download_open_data", "inspect_data"):
            res = _ok_result(h, tool)
            if not isinstance(res, dict):
                continue
            cols = res.get("columns")
            if not isinstance(cols, list):
                prof = res.get("profile") if isinstance(res.get("profile"), dict) else {}
                cols = prof.get("columns") if isinstance(prof.get("columns"), list) else []
            names = [str(c.get("name") if isinstance(c, dict) else str(c).split(":", 1)[0]).strip() for c in cols]
            if any(_HOME.match(n) for n in names) and any(_AWAY.match(n) for n in names):
                return True
    return False


def _sports_band_expansion_status(obs: list[dict]) -> dict | None:
    """Check the latest season simulation against its matching prior-season interval recommendation.

    The league backtest is evidence for the next forecast only when the cut and model match. If that backtest recommends
    a widening, keep the planner's forecast tied to the measured expansion instead of relying on a prompt-only instruction.
    """
    backtests = [(i, _ok_result(h, "league_backtest")) for i, h in enumerate(obs)]
    backtests = [(i, r) for i, r in backtests if isinstance(r, dict)]
    if not backtests:
        return None
    backtest_index, backtest = backtests[-1]
    summary = backtest.get("summary")
    if not isinstance(summary, list):
        return None
    history_market = [r for r in summary if isinstance(r, dict) and r.get("model") == "history_market"
                      and _is_int(r.get("cut"))]
    if not history_market:
        return None

    simulations = [(i, h, _ok_result(h, "simulate_season")) for i, h in enumerate(obs)
                   if i > backtest_index and isinstance(_ok_result(h, "simulate_season"), dict)]
    if not simulations:
        candidates = [r for r in history_market if r.get("band_expansion_recommended_next") is True]
        if not candidates:
            return None
        suggested = ", ".join(f"{float(r['band_expansion_points_next']):.1f} points at cut {r['cut']}"
                               for r in candidates if _finite(r.get("band_expansion_points_next")) is not None)
        return {"required": True, "applied": False,
                "detail": ("the league backtest recommends a prior-season widening "
                           f"({suggested or 'for a tested cut'}); run simulate_season after the backtest and pass the "
                           "recommendation for the cut nearest the current matchday")}

    _sim_index, sim_obs, simulation = simulations[-1]
    settings = simulation.get("settings") if isinstance(simulation.get("settings"), dict) else {}
    n_played = _finite(settings.get("n_played"))
    teams = simulation.get("teams")
    n_teams = len(teams) if isinstance(teams, list) else 0
    if n_played is None or n_teams <= 0:
        return None
    current_matchday = int(math.floor((2 * n_played / n_teams) + 0.5))
    chosen = min(history_market, key=lambda r: (abs(r["cut"] - current_matchday), r["cut"]))
    if chosen.get("band_expansion_recommended_next") is not True:
        return {"required": False, "applied": True,
                "detail": (f"the matching history_market backtest cut {chosen['cut']} did not recommend a widening; "
                           "the raw interval is retained")}
    expected = _finite(chosen.get("band_expansion_points_next"))
    if expected is None or expected < 0:
        return None
    actual = _finite(settings.get("band_expansion_points"))
    if actual is None:
        actual = _finite((sim_obs.get("args") or {}).get("band_expansion_points"))
    applied = actual is not None and math.isclose(actual, expected, rel_tol=0.0, abs_tol=1e-6)
    applied_text = (f"the simulation applied {actual:.1f} points per side" if actual is not None else
                    "the simulation did not record an applied expansion")
    return {"required": True, "applied": applied,
            "detail": (f"the matching history_market backtest cut is {chosen['cut']} (nearest to matchday "
                       f"{current_matchday}) and recommends {expected:.1f} points per side; "
                       + applied_text)}


def _holds_data(obs) -> bool:
    """True once the lead itself has downloaded, opened or saved a data file. A researcher that opened a table to answer its own
    brief does not make the mission a modelling one."""
    for h in obs:
        r = h.get("result") if isinstance(h, dict) else None
        if isinstance(r, dict) and (r.get("dataset_id") or r.get("outputs") or h.get("tool") in INSPECTION_TOOLS and not h.get("error")):
            return True
    return False


def progress(history, *, run_root=None, wants_files: bool = False, external: bool = False, asks: bool = False,
             measured: str = "") -> list[dict]:
    """The mission checklist: what a finished forecast needs, each item done or still to do, from the evidence alone.

    Motivation: a model that sees only what it has done tends to finish when it has done something. Showing the whole list on
    every step is the same device as a feature list a long-running agent works down. The list is derived, never stored: it
    cannot drift from the evidence, and a resumed run reads the same list.
    Logic: items are ordered as an analyst would do them. ``status`` is "done", "todo", or "optional" for work whose need is the
    lead's judgement (owner decision, 2026-12-22): an optional item is never the next step and never hands work to an analyst.
    Items are not marked as next: the list is evidence, and the planner chooses the step."""
    obs = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    forecasts = [(i, r) for i, h in enumerate(obs) if (r := _forecast_record(h)) is not None]
    # Round 20261211-065938 (SPX): an analyst inspected, scanned and prepared the series, the lead forecast from the analyst's
    # saved series_prepared.json, and data_inspected passed; this item still read "todo" because the analyst's runs are not in
    # the lead's own history. The finish was refused for it, the lead's own inspection cells failed, and the run stalled with a
    # finished forecast. The item now reads the same evidence as data_inspected: an inspection by anyone in the mission, or a
    # forecast on a series file a sandbox run saved.
    inspected = (any(_ok_result(h, t) is not None for h in with_delegated(obs) for t in INSPECTION_TOOLS)
                 or any(_source_from_saved_run(h.get("args"), run_root) for h in obs if _forecast_record(h) is not None))
    # A panel backtest compares each entity with its own simple rules too (live electricity rep5: with only panel_backtest
    # run, this item stayed todo and the same panel_backtest was sent twice more until the run stalled).
    backtested = any(isinstance(_ok_result(h, t), dict) for h in obs for t in ("backtest_series", "panel_backtest"))
    stages = ledger_stages(obs, run_root)
    # A question researched from the web may need no series at all. ELECTION (2026-12-22) was told for forty minutes that its next
    # step was to save a numeric series. Until the lead takes up data itself, whether it needs any is the lead's judgement.
    # EVSHARE (2026-12-23) was first the opposite: a share with published figures was forecast without one of them. ``measured`` is
    # what the research plan says is being forecast, and its present value is the first thing to look up. Making the whole series
    # compulsory from there went wrong too: with eight dated values in hand the lead sent for a monthly series seven times. So the
    # line stands only until something has come back; what the evidence is enough for is the lead's judgement.
    need = "optional" if external and not _holds_data(obs) else "todo"
    # Each item may name the sub-agent type that does it ("agent": researcher, analyst or modeler). The harness delegates a stuck
    # item to that type (goal._stuck_agent), so the step's own record decides, not the words of the step (2026-12-23).
    items: list[dict] = []
    if measured and not _holds_data(obs) and not any(h.get("kind") == "subagent" for h in obs):
        items.append({"agent": "researcher", "item": f"look up where this stands now and its past values, up to the latest published: {measured}",
                      "status": "todo", "detail": "a few dated values are a usable start when no full series is published"})
    items += [{"agent": "analyst", "item": "inspect the data (sandbox_python or inspect_data)", "status": "done" if inspected else need}]
    if asks:
        # Panel round 11 (EPL): the request said "Ask me which clubs to keep", the planner never asked, and the evaluator
        # held the answer back for it. A question the person asked to be asked is an item of its own.
        answered = any(h.get("kind") in ("ask_user", "evaluator_question") and h.get("answers") for h in obs)
        items.append({"item": "ask the person the question the request says to ask (ask_user), once the data shows the "
                              "choices", "status": "done" if answered else "todo"})
    simulated = any(isinstance(_ok_result(h, "simulate_season"), dict) for h in obs)
    if simulated or match_results_landed(obs):
        # A league is forecast by simulating its remaining fixtures from match results, not as a time series. Panel round 3
        # (2026-11-26): EPL simulated the season and the list still asked for out/series.json and TimesFM, so 16 calls
        # re-saved panels; NBA downloaded all 1,207 games and spent 31 cells on the scan and ledger without simulating.
        items.append({"agent": "modeler", "item": "simulate the rest of the season from the match results (simulate_season, results naming the "
                              "downloaded file; its backtest compares the model with equal odds, the home rate and Elo)",
                      "status": "done" if simulated else "todo"})
        band_status = _sports_band_expansion_status(obs)
        if band_status is not None:
            items.append({"agent": "modeler", "item": "apply the matching history_market walk-forward band expansion when the league backtest "
                                  "recommends one",
                          "status": "done" if band_status["applied"] else "todo",
                          "detail": band_status["detail"]})
        return items
    if run_root is not None:
        items.append({"agent": "analyst", "item": "scan the data and save it (prophet_scan: sc.scan(...) then sc.write_scan(r))",
                      "status": "done" if scan_ran(obs) else "optional"})
    if stages is not None:
        items.append({"agent": "analyst", "item": f"analysis ledger: at least {MIN_LEDGER_STAGES} stages with a finding and a decision "
                              "(time index, coverage, zeros and censoring, outliers and level shifts, seasonality)",
                      "status": "done" if stages >= MIN_LEDGER_STAGES else "optional",
                      "detail": f"{stages} of {MIN_LEDGER_STAGES} recorded" + (_ledger_recipe(obs, run_root)
                                                                                if stages < MIN_LEDGER_STAGES else "")})
    if external:
        items.append({"agent": "researcher", "item": "outside context: what the research plan names and the history cannot show, researched by you or by "
                              "sub-agents",
                      "status": "done" if researched(obs) else "optional"})
    ready = numeric_series_ready(obs, run_root)
    items.append({"item": SERIES_ITEM, "agent": "analyst", "status": "done" if ready else need,
                  **({} if ready else {"detail": series_item_detail(obs, run_root)})})
    if not ready:
        # A scan and a ledger are not the series the model tools read. Asking for a backtest here sends a modeler
        # at a file that does not exist (measured mission 56465803efa547009cc7e054312ea7ab).
        return items
    items.append({"agent": "modeler", "item": "compare the forecast method with the simple baselines (backtest_series)",
                  "status": "done" if backtested else "todo"})
    items.append({"agent": "modeler", "item": "forecast the series (timesfm_forecast)", "status": "done" if forecasts else "todo"})
    entities = panel_entities(obs)
    if entities is not None:
        # A panel goal is not finished while an entity has no delivered forecast. Live Beijing (measured): 12 stations, 10 in
        # the forecast, and the answer said "for all 12".
        n, k = entities["expected"], entities["delivered"]
        detail = f"{min(k, n)} of {n} entities forecast"
        if entities["missing"]:
            detail += "; missing: " + ", ".join(entities["missing"][:12])
        items.append({"agent": "modeler", "item": "every panel entity has a delivered forecast (forecast_report on the whole panel)",
                      "status": "done" if k >= n else "todo", "detail": detail})
    if forecasts:
        verdict = delivered_health(forecasts[-1][1])
        items.append({"agent": "modeler", "item": "forecast health is not flat_unexpected", "status": "todo" if verdict == "flat_unexpected" else "done",
                      "detail": f"health: {verdict or 'not reported'}"})
    if wants_files:
        reports = [r for h in obs if isinstance(r := _ok_result(h, "forecast_report"), dict)]
        items.append({"agent": "modeler", "item": "produce the requested charts, workbook or report (forecast_report)",
                      "status": "done" if reports else "todo"})
    facts = trust_facts(obs)
    if facts and facts.get("verdict") == "baseline_better" and (wants_files or forecasts):
        # The delivery gate: a simple rule that beat TimesFM in the backtest is the centre line the person should see.
        packs = [h for h in obs if _ok_result(h, "forecast_report") is not None]
        # Recentred on the rule the backtest ranked best (or the checked blend). Live WTI rep4: this item named "naive or
        # drift" whatever the backtest said, and the pack went out on naive while mean_last_season was best.
        best = str(facts["best_baseline"])
        recentred = any(str((h.get("args") or {}).get("centre", "timesfm")) in (best, "blend") for h in packs)
        items.append({"agent": "modeler", "item": f"the backtest found {best} more accurate than TimesFM: build the pack with centre '{best}' "
                              "(TimesFM's band around it), or 'blend' for one series, or say plainly why not",
                      "status": "done" if recentred or not packs and not wants_files else "todo"})
    return items


def render_progress(items: list[dict]) -> str:
    """The checklist as plain lines for the planner. No item is marked as next."""
    if not items:
        return ""
    lines = []
    for it in items:
        mark = {"done": "[x]", "optional": "[?]"}.get(it["status"], "[ ]")
        tail = f" ({it['detail']})" if it.get("detail") else ""
        lines.append(f"{mark} {it['item']}{tail}")
    return ("Mission checklist (derived from the evidence: [x] done, [ ] a forecast needs it, [?] do it if this question needs it):\n"
            + "\n".join(lines))


RULE_TOLERANCE = 0.02   # a rule centre within 2 percent of the best rule's MASE counts as the best (2026-11-22)


def _delivered_horizon(delivered) -> int | None:
    """The horizon of a forecast record: its own field, else config.horizon, window.steps or the length of point."""
    if not isinstance(delivered, dict):
        return None
    for v in (delivered.get("horizon"), (delivered.get("config") or {}).get("horizon") if isinstance(delivered.get("config"), dict) else None,
              (delivered.get("window") or {}).get("steps") if isinstance(delivered.get("window"), dict) else None):
        if _is_int(v):
            return int(v)
    point = delivered.get("point")
    return len(point) if isinstance(point, list) and point and not isinstance(point[0], (list, dict)) else None


def _history_points(rec: dict | None, args: dict | None) -> int | None:
    """How many history points the delivered forecast started from, when the record or the call says."""
    if isinstance(rec, dict):
        if _is_int(rec.get("history_length")):
            return int(rec["history_length"])
        cfg = rec.get("config") if isinstance(rec.get("config"), dict) else {}
        if _is_int(cfg.get("history_points")):
            return int(cfg["history_points"])
    if isinstance(args, dict) and isinstance(args.get("values"), list):
        return len(args["values"])
    return None


def _history_season(rec: dict | None, args: dict | None) -> int | None:
    for src in ((rec or {}).get("config") if isinstance(rec, dict) else None, args):
        if isinstance(src, dict) and _is_int(src.get("season")) and int(src["season"]) > 1:
            return int(src["season"])
        if isinstance(src, dict) and _is_int(src.get("season_used")) and int(src["season_used"]) > 1:
            return int(src["season_used"])
    return None


def _cannot_backtest_horizon(n: int | None, horizon: int | None, season: int | None) -> bool:
    """True when no walk-forward backtest can cover this horizon on this history."""
    if not _is_int(n) or not _is_int(horizon) or int(n) <= 0 or int(horizon) <= 0:
        return False
    from prophet_agent.forecast.rolling import longest_fitting_horizon
    return longest_fitting_horizon(int(n), season) < int(horizon)


def _short_backtest_refusal(obs: list) -> bool:
    return any(isinstance(h, dict) and h.get("tool") == "backtest_series"
               and "too short to backtest" in str(h.get("error") or "") for h in obs)


def _baseline_unavailable(rec: dict, args: dict, obs: list) -> dict | None:
    """Advice, not a block, when the history cannot cover the delivered horizon. A long history with no backtest still blocks."""
    n, fh, season = _history_points(rec, args), _delivered_horizon(rec), _history_season(rec, args)
    if _short_backtest_refusal(obs) or _cannot_backtest_horizon(n, fh, season):
        return _check("baseline_compared", False,
                      f"the history is too short to ever backtest a horizon of {fh}; say so, and do not invent a comparison",
                      "note")
    return None


def _backtest_call(delivered: dict, args: dict) -> str:
    """The call that would cover the delivered horizon, said with the refusal. Panel round 20270101-113109 (GOLD): the
    forecast was rebuilt with 13 steps and the backtest run after it used 12 again; the refusal gave the numbers only."""
    source = args.get("source") if isinstance(args, dict) else None
    on = f"and source={json.dumps(source, sort_keys=True)}" if isinstance(source, dict) else "on the same series"
    return f". Run backtest_series with horizon={_delivered_horizon(delivered)} {on}"


def _baseline_gate(delivered: dict, backtests: list) -> dict:
    """The baseline check for the forecast that stands (audit 2026-11-22, item 4). A backtest counts only if it ran at the
    delivered horizon or longer, so a 14-day check does not vouch for a 60-day forecast. When the centre is TimesFM's own
    line and such a backtest finds a simple rule clearly better, the gate blocks it; a centre switch (forecast_report
    centre=rule) is the repair. A lower score the backtest does not separate is a note."""
    fh = _delivered_horizon(delivered)
    covering = [b for b in backtests if _is_int(b.get("horizon")) and (not _is_int(fh) or b["horizon"] >= fh)]
    if covering:
        # Panel round 12 (NVDA): the record carries its horizon under config and window, not at the top, so every backtest
        # counted; the 20-step one ranked naive best and the 44-step one drift, and the gate refused each centre in turn.
        # The newest backtest at the shortest covering horizon is the one that tested this forecast.
        nearest = min(b["horizon"] for b in covering)
        covering = [[b for b in covering if b["horizon"] == nearest][-1]]
    if not covering:
        ran = sorted({b.get("horizon") for b in backtests if _is_int(b.get("horizon"))})
        return _check("baseline_compared", False,
                      f"the forecast runs {fh} periods ahead but no backtest covers that horizon (backtests ran at {ran})")
    centre = delivered.get("centre") if isinstance(delivered, dict) else None
    on_timesfm = not (isinstance(centre, dict) and centre.get("rule") not in (None, "timesfm"))
    for b in covering:
        models = b.get("models") if isinstance(b.get("models"), dict) else {}
        best = b.get("best_baseline")
        tmodel = models.get("timesfm")
        bmodel = models.get(best) if isinstance(best, str) else None
        tm = _finite(tmodel.get("mase")) if isinstance(tmodel, dict) else None
        bm = _finite(bmodel.get("mase")) if isinstance(bmodel, dict) else None
        if on_timesfm and tm is not None and bm is not None and tm > bm and not _flagged(b):
            # Owner, 2026-12-30: a lower score blocks only when the backtest's own paired test calls the rule better.
            if b.get("verdict", "baseline_better") != "baseline_better":
                return _check("baseline_compared", False,
                              f"{best} scored lower than TimesFM (MASE {bm:.3f} against {tm:.3f}), but the backtest does not "
                              "separate the two over its windows; state both scores", "note")
            return _check("baseline_compared", False,
                          f"the forecast keeps TimesFM's centre line, but the backtest found {best} more accurate "
                          f"(MASE {bm:.3f} against {tm:.3f}); switch the centre to that rule")
        rule = centre.get("rule") if isinstance(centre, dict) else None
        rmodel = models.get(rule) if isinstance(rule, str) else None
        rm = _finite(rmodel.get("mase")) if isinstance(rmodel, dict) else None
        if (not on_timesfm and rule != "blend" and isinstance(best, str) and rule != best and rm is not None
                and bm is not None and rm > bm * (1 + RULE_TOLERANCE) and not _flagged(b)):
            # A rule centre must be the rule the backtest ranked best, or close to it (live WTI rep4: naive 7.27 delivered
            # while mean_last_season scored 6.66). The blend carries its own backtest, so it is judged there.
            return _check("baseline_compared", False,
                          f"the centre is the {rule} rule, but the backtest found {best} more accurate (MASE {bm:.3f} "
                          f"against {rm:.3f}); switch the centre to {best}")
    return _check("baseline_compared", True, "the forecast was compared with the baselines in a backtest at its horizon")


_SHIFT_ENTRY = re.compile(r"shift|break|changepoint", re.I)
_CAUSAL_DECISION = re.compile(r"correspond|\bregimes?\b|crisis|crash|\bcaused?\b|because|due to|driven by|known (?:event|oil|market)|"
                              r"lockdown|covid|launch|promotion", re.I)
_CITED_DECISION = re.compile(r"\bS\d{1,3}\b|control_lab|backtest|walk-forward|ignore_ranges|\btested\b|unexplained", re.I)
_PROMISED_TEST = re.compile(r"\bwill (?:test|run|check|be tested|be run)\b|\bto be (?:tested|run)\b", re.I)


def check_ledger_claims(history, run_root) -> list[dict]:
    """Two checks on the newest saved ledger (A3-04). A shift decision that attributes the shift to a cause must cite a research
    source id (S1, S2 ...) or a test, or say the shift is unexplained; otherwise it is a warning. A decision that promises a test
    ("will test ... in control_lab") must find that test run in the mission. Live evidence (measured, audit round 3, A3): WTI rep4
    named the regimes of five level shifts from memory and promised an ignore_ranges test no run performed. Empty when no ledger
    was saved or ``run_root`` is unknown."""
    ledgers = _saved_ledgers(history, run_root) if run_root is not None else []
    if not ledgers:
        return []
    entries = [e for e in ledgers[0] if isinstance(e, dict) and not e.get("superseded")]
    out: list[dict] = []
    shifts = [e for e in entries if _SHIFT_ENTRY.search(f"{e.get('stage', '')} {e.get('finding', '')}")]
    if shifts:
        bare = [e for e in shifts if _CAUSAL_DECISION.search(str(e.get("decision", "")))
                and not _CITED_DECISION.search(str(e.get("decision", "")))]
        if bare:
            out.append(_check("causal_shift_cited", False,
                              f"the ledger attributes a shift to a cause with no research source id or test (stage "
                              f"'{bare[0].get('stage')}'); cite the S-id or the control_lab result, or record the shift as "
                              "unexplained, kept as observed", "warn"))
        else:
            out.append(_check("causal_shift_cited", True, "every shift decision cites a source or a test, or says it is unexplained",
                              "warn"))
    promised = [e for e in entries if _PROMISED_TEST.search(str(e.get("decision", "")))]
    if promised:
        ran = any(_ok_result(h, "control_lab") is not None or _ok_result(h, "backtest_series") is not None
                  for h in with_delegated(history if isinstance(history, list) else []))
        out.append(_check("promised_tests_run", ran,
                          "the test the ledger promised ran in this mission" if ran else
                          f"the ledger promises a test ('{str(promised[0].get('decision'))[:120]}') and no control_lab or "
                          "backtest_series ran; run it, or drop the promise", "warn"))
    return out


def _likely_recording_break(ev: dict) -> bool:
    """A break the scan flags as possibly a recording change: on a calendar boundary, or shared by several entities on one date.
    The flags are read from the finding and from each break row when present (the scan slice adds them; absent means unflagged)."""
    rows = ev.get("breaks") if isinstance(ev.get("breaks"), list) else []
    for src in [ev, *[r for r in rows if isinstance(r, dict)]]:
        if src.get("on_calendar_boundary") is True:
            return True
        n = src.get("coincident_entities")
        if _is_int(n) and n > 1:
            return True
    return False


def check_shift_decisions(history, run_root) -> dict | None:
    """Where the scan flags a level shift as a likely recording break, the ledger must name the treatment options (truncate, ignore
    ranges, or flag) and a control_lab or backtest must have run before the shift is kept (A4-09). A warning. None when no flagged
    shift exists or the scan cannot be read."""
    findings = _saved_scan_findings(history, run_root)
    if findings is None:
        return None
    flagged = [f for f in findings if f.get("id") == "changepoints.level_shift" and isinstance(f.get("evidence"), dict)
               and _likely_recording_break(f["evidence"])]
    if not flagged:
        return None
    ledgers = _saved_ledgers(history, run_root)
    text = " ".join(str(e.get("decision", "")) for e in (ledgers[0] if ledgers else []) if isinstance(e, dict)
                    and not e.get("superseded"))
    names_options = bool(re.search(r"truncat|ignore_ranges|\bflag", text, re.I))
    tested = any(_ok_result(h, "control_lab") is not None or _ok_result(h, "backtest_series") is not None
                 for h in with_delegated(history if isinstance(history, list) else []))
    ok = names_options and tested
    if ok:
        return _check("shift_decision_tested", True,
                      "the flagged shift was tested (truncate, ignore or flag) before it was kept", "warn")
    gap = "no control_lab or backtest_series ran" if not tested else "the ledger does not name the options (truncate, ignore_ranges or flag)"
    return _check("shift_decision_tested", False,
                  f"{len(flagged)} level shift(s) are flagged as likely recording breaks (calendar boundary, or shared by several "
                  f"entities), and {gap}; test them before keeping the shift", "warn")


OUTLIER_SHARE_RULE = 0.02     # the outliers skill: above about 2% of steps, treat the flags as noise or a broken feed until shown otherwise
_OUTLIER_TEST = re.compile(r"winsori|robust|replace_outliers|ignore_ranges|control_lab|backtest", re.I)
_NOT_PROB = re.compile(r"\bCI\b|confidence|interval|Brier|coverage|log[- ]loss|backtest|\brange\b|ribbons?|\bbands?\b|"
                       r"chart|\.png|\.svg|percentile", re.I)
_HAS_PERCENT = re.compile(r"\d+(?:\.\d+)?\s?%")


def check_outlier_share(history, run_root) -> dict | None:
    """Where the saved scan flags more than OUTLIER_SHARE_RULE of the steps as outliers (Hampel share, the scan's own field),
    the ledger must state the share and test a winsorised or robust copy (A4-11). Measured, audit round 3: Beijing kept 6.3% to
    8.8% of rows as real spikes with one template sentence. A warning. None when the scan shows no such series or no folder is
    known."""
    findings = _saved_scan_findings(history, run_root)
    if findings is None:
        return None
    high = []
    for f in findings:
        ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
        shares = ev.get("share_by_method") if isinstance(ev.get("share_by_method"), dict) else {}
        share = _finite(shares.get("hampel"))
        if f.get("id") == "outliers.share" and share is not None and share > OUTLIER_SHARE_RULE:
            high.append((str(f.get("scope")), share))
    if not high:
        return None
    ledgers = _saved_ledgers(history, run_root)
    relevant = [e for e in (ledgers[0] if ledgers else []) if isinstance(e, dict) and not e.get("superseded")
                and re.search(r"outlier|spike", " ".join(str(e.get(k, "")) for k in ("stage", "finding", "decision")), re.I)]
    text = " ".join(f"{e.get('finding', '')} {e.get('decision', '')}" for e in relevant)
    names = ", ".join(f"{s} ({v:.1%})" for s, v in high[:6])
    if _HAS_PERCENT.search(text) and _OUTLIER_TEST.search(text):
        return _check("outlier_share_decided", True,
                      f"the ledger states the outlier share and tests a winsorised or robust copy for {names}", "warn")
    return _check("outlier_share_decided", False,
                  f"the scan flags more than {OUTLIER_SHARE_RULE:.0%} of the steps as outliers for {names}; the ledger must state the "
                  "share and test a winsorised or robust copy (replace_outliers, ignore_ranges or control_lab) before keeping them",
                  "warn")


_HYPOTHESIS_STAGE = re.compile(r"hypothes", re.I)
_HYPOTHESIS_OUTCOME = re.compile(r"\b(confirmed|refuted|supported|rejected)\b", re.I)


def check_hypotheses(history, run_root) -> dict | None:
    """The mission should state two or more falsifiable hypotheses and mark each confirmed or refuted (A4-10). An entry counts when it
    carries an ``expected`` statement and an ``outcome`` of confirmed or refuted. Without those fields, an entry staged as a
    hypothesis counts when its text states an outcome. A warning, not a block. None when no ledger was saved. Live evidence (measured,
    audit round 3, A4): none of six ledgers held an expectation, although planner step 4 asks for one."""
    ledgers = _saved_ledgers(history, run_root) if run_root is not None else []
    if not ledgers:
        return None
    entries = [e for e in ledgers[0] if isinstance(e, dict) and not e.get("superseded")]
    tested = 0
    for e in entries:
        expected = str(e.get("expected") or "").strip()
        outcome = str(e.get("outcome") or "").strip().lower()
        if expected and outcome in ("confirmed", "refuted"):
            tested += 1
        elif not e.get("expected") and not e.get("outcome") and _HYPOTHESIS_STAGE.search(str(e.get("stage", ""))) \
                and _HYPOTHESIS_OUTCOME.search(f"{e.get('finding', '')} {e.get('decision', '')}"):
            tested += 1
    if tested >= 2:
        return _check("hypotheses_tested", True,
                      f"{tested} falsifiable hypotheses were stated and marked confirmed or refuted", "warn")
    return _check("hypotheses_tested", False,
                  f"{tested} hypothesis test(s) recorded; the mission should state at least two falsifiable expectations and mark "
                  "each confirmed or refuted", "warn")


def check_frame(history, run_root) -> dict | None:
    """The mission should record a frame before it forecasts: what the forecast is for, its horizon, and the decision it feeds (A3-13).
    Read from the newest saved ledger, as an entry staged "frame" with a non-empty decision. A warning, not a block. None when no
    ledger was saved."""
    ledgers = _saved_ledgers(history, run_root) if run_root is not None else []
    if not ledgers:
        return None
    frames = [e for e in ledgers[0] if isinstance(e, dict) and not e.get("superseded")
              and str(e.get("stage", "")).strip().lower() == "frame" and str(e.get("decision", "")).strip()]
    if frames:
        return _check("frame_recorded", True, "the ledger records the frame: purpose, horizon and the decision it feeds", "warn")
    return _check("frame_recorded", False,
                  "the ledger has no frame entry; record what the forecast is for, its horizon and the decision it feeds before "
                  "forecasting", "warn")


def _source_from_saved_run(args: dict, run_root) -> bool:
    """Whether a forecast read its series from a file a sandbox run saved (source {run_id, file}) that exists on disk.

    Panel round 20261202-190732 (AUUNEMP): the lead delegated the data inspection to an analyst, its own first sandbox call
    failed, and it forecast from the analyst's saved series_final.json. The analyst's runs are not in the lead's history, so
    data_inspected failed and the answer stayed partial although the data had been profiled and prepared. A series file that a
    run saved is the evidence that the data was inspected; a forecast on a typed-in or missing file does not have it."""
    src = args.get("source") if isinstance(args, dict) else None
    if not (isinstance(src, dict) and run_root is not None):
        return False
    run_id, name = src.get("run_id"), src.get("file")
    if not (isinstance(run_id, str) and isinstance(name, str)) or not run_id or ".." in run_id or ".." in name or name.startswith("/"):
        return False
    try:
        return (Path(run_root) / run_id / name).is_file()
    except OSError:
        return False


def check_evidence(history, *, run_root=None) -> list[dict]:
    """Checks on a mission's observations, in order. Never raises: a missing or malformed piece skips its check."""
    obs = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    checks: list[dict] = []

    forecasts: list[tuple[int, dict, dict]] = []   # (position, forecast record, the call's arguments)
    for i, h in enumerate(obs):
        rec = _forecast_record(h)
        if rec is not None:
            args = h.get("args") if isinstance(h.get("args"), dict) else {}
            forecasts.append((i, rec, args))
    inspections = [i for i, h in enumerate(obs)
                   if any(_ok_result(h, t) is not None for t in INSPECTION_TOOLS)]
    backtests = [r for h in obs if isinstance(r := _ok_result(h, "backtest_series"), dict)]
    # For the comparison only: the checks on a backtest's own figures further down still read the lead's.
    compared = backtests or (_delegated_backtests(obs, forecasts[-1][2], forecasts[-1][1].get("series_digest"))
                             if forecasts else [])

    if forecasts:
        delivered = forecasts[-1][0]      # the forecast that stands must follow an inspection, so a re-run after one repairs it
        inspected = any(i < delivered for i in inspections) or _source_from_saved_run(forecasts[-1][2], run_root)
        checks.append(_check("data_inspected", inspected,
                             "the data was inspected before the forecast that stands" if inspected
                             else "the forecast was run before any sandbox or data inspection step succeeded"))
        checks.append(_check("forecast_exists", True, "a forecast result exists", "warn"))
    else:
        checks.append(_check("data_inspected", True, "no forecast yet; nothing to check"))
        checks.append(_check("forecast_exists", False, "no forecast has been produced yet", "warn"))

    if not forecasts:
        checks.append(_check("baseline_compared", True, "no forecast yet; nothing to compare"))
    elif not compared and forecasts[-1][1].get("panel") and any(isinstance(_ok_result(h, "panel_backtest"), dict) for h in obs):
        checks.append(_check("baseline_compared", True,
                             "the panel forecast was compared with each entity's simple rules in panel_backtest"))
    elif not compared:
        rec, args = forecasts[-1][1], forecasts[-1][2]
        if (advice := _baseline_unavailable(rec, args, obs)) is not None:
            checks.append(advice)
        else:
            checks.append(_check("baseline_compared", False,
                                 "the forecast was never compared with the simple baselines (no successful backtest)"))
    else:
        gate = _baseline_gate(forecasts[-1][1], compared)
        if not gate["ok"] and "no backtest covers that horizon" in gate["detail"]:
            rec, args = forecasts[-1][1], forecasts[-1][2]
            if (advice := _baseline_unavailable(rec, args, obs)) is not None:
                gate = advice
            else:
                gate = {**gate, "detail": gate["detail"] + _backtest_call(rec, args)}
        checks.append(gate)
    if (panel_centre := check_panel_centre(obs)) is not None:
        checks.append(panel_centre)

    if not forecasts:
        checks.append(_check("health_repaired", True, "no forecast yet; nothing to check"))
    else:
        # The gate follows the pack the person receives (forecast_report). A healthy timesfm_forecast run after a flat pack is a
        # diagnostic; it does not repair the band that ships (A6-07; the pack is rebuilt only by a later forecast_report).
        pack = next((rec for i, rec, _ in reversed(forecasts) if obs[i].get("tool") == "forecast_report"), None)
        if pack is None:
            pack = forecasts[-1][1]          # a run with no pack: its last forecast is what the answer delivers
        verdict = delivered_health(pack)
        if verdict == "flat_unexpected":
            checks.append(_check("health_repaired", False,
                                 "the forecast the answer delivers says the cycle was lost, and no later pack was built on a "
                                 "repaired forecast (rebuild the pack after the repair)"))
            period = _health_period(pack)
            if period is not None:
                tested = any(isinstance(_ok_result(h, "control_lab"), dict) and (h.get("args") or {}).get("period") == period
                             for h in obs)
                checks.append(_check("flagged_period_tested", tested,
                                     f"control_lab ran with period={period} on this flagged band" if tested else
                                     f"the flagged band has health period {period}, and no control_lab ran with period={period}; "
                                     "run control_lab with that period on the same series and horizon", "warn"))
        else:
            checks.append(_check("health_repaired", True, f"the pack's health is {verdict or 'not reported'}"))

        _, rec, args = forecasts[-1]
        point = rec.get("point")
        if _numbers(point) is not None:
            cfg = rec.get("config")
            horizon = cfg.get("horizon") if isinstance(cfg, dict) else None
            # A compact observation shows long forecasts thinned, with a note saying so: its length is not the horizon.
            thinned = isinstance(rec.get("note"), str) and "periods" in rec["note"]
            if thinned or not _is_int(horizon):
                horizon = None
            hist_vals = args.get("values")
            checks.extend(check_forecast(point, _quantile(rec, "0.1", "q10"), _quantile(rec, "0.9", "q90"),
                                         horizon=horizon, history=hist_vals if _numbers(hist_vals) is not None else None))

    if forecasts and (searched := _signal_search_missing(obs)) is not None:
        checks.append(searched)         # a gate, not an answer check: only a tool call can repair it

    if forecasts:
        controls = check_controls(obs, forecasts[-1][2], forecasts[-1][1])
        if controls is not None:
            checks.append(controls)
        scan = check_scan(obs, run_root)
        if scan is not None:
            checks.append(scan)
        ledger = check_ledger(obs, run_root)
        if ledger is not None:
            checks.append(ledger)
        kept = check_ledger_kept(obs, run_root)
        if kept is not None:
            checks.append(kept)
        decisions = check_scan_decisions(obs, run_root)
        if decisions is not None:
            checks.append(decisions)
        outliers = check_outlier_share(obs, run_root)
        if outliers is not None:
            checks.append(outliers)
        checks.extend(check_ledger_claims(obs, run_root))
        shifts = check_shift_decisions(obs, run_root)
        if shifts is not None:
            checks.append(shifts)
        hypotheses = check_hypotheses(obs, run_root)
        if hypotheses is not None:
            checks.append(hypotheses)
        frame = check_frame(obs, run_root)
        if frame is not None:
            checks.append(frame)

    selection = check_selection(obs)
    if selection is not None:
        checks.append(selection)

    if backtests and isinstance(backtests[-1].get("models"), dict):
        checks.extend(check_backtest(backtests[-1]))

    reports = [r for h in obs if isinstance(r := _ok_result(h, "forecast_report"), dict)]
    if reports and isinstance(reports[-1].get("files"), list):
        last = reports[-1]
        run_id = last.get("run_id")
        run_dir = None
        if run_root is not None and isinstance(run_id, str) and run_id.strip() and run_id not in (".", "..") \
                and "/" not in run_id and "\\" not in run_id:
            run_dir = Path(run_root) / run_id
        checks.extend(check_deliverables(last["files"], run_dir))
    return checks


# ---------------------------------------------------------------- reading the checks

def blocking(checks) -> list[dict]:
    """The checks that failed with severity block: these stop a finish from being accepted."""
    return [c for c in checks if isinstance(c, dict) and not c.get("ok") and c.get("severity") == "block"]


def summarise(checks, limit: int = 5) -> str:
    """Plain sentences for the failing checks: blocking ones first, then warnings. Each names its check in brackets."""
    failing = [c for c in checks if isinstance(c, dict) and not c.get("ok")]
    ordered = [c for c in failing if c.get("severity") == "block"] + [c for c in failing if c.get("severity") != "block"]
    if not ordered:
        return "No contract checks failed."
    shown = ordered[:max(int(limit), 0)]
    parts = []
    for c in shown:
        text = str(c.get("detail") or "").strip().rstrip(".") or "A check failed"
        parts.append(f"{text} [{c.get('name')}]")
    rest = len(ordered) - len(shown)
    if rest > 0:
        parts.append(f"and {rest} more")
    return "; ".join(parts)


BASELINE_NAMES = {"naive": "repeating the last value", "seasonal_naive": "repeating the value one season back",
                  "drift": "extending the recent average change", "mean_last_season": "the average of the last season",
                  "tsb_expected": "an intermittent-demand rule (TSB)"}
HEADLINE_MARGIN = 2.0     # percent: TimesFM is the headline only when it beats the best simple rule by more than this


def trust_facts(history) -> dict | None:
    """The accuracy facts a reader needs, taken from the newest successful backtest and calibration, never from model text.
    Returns None when no backtest ran."""
    obs = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    bt = next((r for h in reversed(obs) if isinstance(r := _ok_result(h, "backtest_series"), dict) and r.get("models")), None)
    if bt is None:
        return None
    models = bt.get("models") or {}
    best = bt.get("best_baseline")
    tf, base = (models.get("timesfm") or {}).get("mase"), (models.get(best) or {}).get("mase") if best else None
    facts = {"origins": bt.get("origins") or bt.get("n_origins"), "horizon": bt.get("horizon"), "timesfm_mase": tf,
             "best_baseline": best, "baseline_mase": base, "gain_pct": bt.get("timesfm_vs_best_baseline_pct"),
             "backtest_coverage": bt.get("timesfm_range_coverage_80"), "verdict": bt.get("verdict"),
             "random_walk": (bt.get("random_walk") or {}).get("verdict"),
             "mean_last_window": bt.get("mean_last_season_window")}
    te = bt.get("total_error")
    if isinstance(te, dict) and isinstance(te.get("variance_ratio"), (int, float)):
        facts.update(total_variance_ratio=te.get("variance_ratio"), total_origins=te.get("origins"),
                     total_held_measured=te.get("held_measured"), total_held_independent=te.get("held_independent"),
                     total_held_together=te.get("held_together"))
    cal = next((r for h in reversed(obs) if isinstance(r := _ok_result(h, "calibrate_intervals"), dict)
                and "heldout_coverage_raw" in r), None)
    if cal is not None:
        facts.update(heldout_raw=cal.get("heldout_coverage_raw"), heldout_calibrated=cal.get("heldout_coverage_calibrated"),
                     calibration=cal.get("recommend"))
    rep = next((r for h in reversed(obs) if isinstance(r := _ok_result(h, "forecast_report"), dict)), None)
    cfg = (rep.get("forecast") or {}).get("config") if isinstance(rep, dict) and isinstance(rep.get("forecast"), dict) else None
    if isinstance(cfg, dict):
        facts["drawn_band"] = {k: cfg.get(k) for k in ("band_source", "band_coverage", "band_windows")}
    if facts["verdict"] is None and isinstance(facts["gain_pct"], (int, float)):
        g = facts["gain_pct"]
        facts["verdict"] = "timesfm_better" if g > HEADLINE_MARGIN else ("baseline_better" if g < -HEADLINE_MARGIN else "no_clear_difference")
    return facts


def _pct(v: Any) -> str:
    return f"{100 * float(v):.0f}%" if isinstance(v, (int, float)) else "not measured"


TOTAL_Z90 = 1.2815515655446004      # as in report_tool: the 10-90 band is +-Z90 standard deviations


def _measured_total(history) -> tuple[dict, int] | None:
    """The pack's horizon total with its range built from the measured day-to-day error correlation, and the horizon it is for.

    The newest successful forecast_report gives the per-step band and the total's centre; the newest backtest with a
    total_error of the same horizon gives the variance ratio. The range is centre +- Z90 * sqrt(R * sum of day variances), so
    R = 1 is independent days and R = horizon is days that move together. None when either piece is missing or the horizons
    differ (a truncated table cannot be summed)."""
    obs = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []
    at = next((i for i in range(len(obs) - 1, -1, -1) if isinstance(_ok_result(obs[i], "forecast_report"), dict)), None)
    if at is None:
        return None
    rep = _ok_result(obs[at], "forecast_report")
    if any(isinstance(_ok_result(h, "scenario_forecast"), dict) for h in obs[at + 1:]):
        # Round 20261129-163137 (AUUNEMP): a scenario pack replaced the forecast, and this sentence still gave the range of the
        # earlier pack's average (3.96 to 5.82) beside the delivered end range (2.62 to 6.18); the evaluator refused the
        # answer over two ranges from two packs. The range is only computed for the pack that is delivered.
        return None
    table, tr = rep.get("table"), rep.get("total_range_80")
    if not isinstance(table, dict) or table.get("rows_omitted") != 0 or not isinstance(tr, dict):
        return None
    rows = table.get("rows") or []
    horizon = len(rows)
    te, measured_h = None, None
    with_te = [r for h in reversed(obs) if isinstance(r := _ok_result(h, "backtest_series"), dict)
               and isinstance(r.get("total_error"), dict) and _is_int(r.get("horizon"))]
    same = next((r for r in with_te if r["horizon"] == horizon), None)
    pick = same or (with_te[0] if with_te else None)
    if pick is None:
        return None
    te, measured_h = pick["total_error"], pick["horizon"]
    try:
        sd2 = sum(((float(row["q90"]) - float(row["q10"])) / (2 * TOTAL_Z90)) ** 2 for row in rows)
        centre, ratio = float(tr["centre"]), float(te["variance_ratio"])
    except (KeyError, TypeError, ValueError):
        return None
    if measured_h != horizon and measured_h > 1 and horizon > 1:
        # Live retail_biz rep3: the backtest ran 20 steps and the pack 43, so no measured range applied and the answer mixed
        # the two bounds into a range no tool printed. The ratio is carried to the pack's horizon at the same average
        # correlation between days, rho = (R - 1) / (h - 1), so R' = 1 + (h' - 1) * rho; the sentence says it was extended.
        rho = min(max((ratio - 1.0) / (measured_h - 1), -1.0 / (horizon - 1)), 1.0)
        ratio = min(max(1.0 + (horizon - 1) * rho, 1.0 / horizon), float(horizon))
    half = TOTAL_Z90 * (ratio * sd2) ** 0.5
    return ({"q10": centre - half, "q90": centre + half, "centre": centre, "variance_ratio": ratio,
             "mean": centre / horizon, "mean_q10": (centre - half) / horizon, "mean_q90": (centre + half) / horizon,
             "origins": te.get("origins"), "held_measured": te.get("held_measured"), "measured_horizon": measured_h}, horizon)


def measured_total_range(history) -> dict | None:
    """The 80 percent range of the pack's horizon total, using the day-to-day error correlation measured on the backtest.
    None when the pieces are missing or the backtest horizon differs from the pack's table length."""
    found = _measured_total(history)
    return found[0] if found else None


CENTRE_WORDS = {"timesfm": "TimesFM", "global_gbm": "the pooled gradient-boosted model",
                "global_blend": "the equal-weight blend of the pooled model and TimesFM", "naive": "the last value",
                "seasonal_naive": "the same step a season earlier", "mean_last_season": "the average of the last season",
                "drift": "the drift rule", "blend": "the blend", "combination": "backtest-weighted combination of rules and TimesFM",
                "damped_trend": "a damped trend", "recent_drift": "the recent average change",
                "momentum": "the recent change", "mean_reversion": "a pull toward the recent level with the season"}


def _panel_rules(h: dict, res: dict) -> list[str]:
    """The centre rule of each series a panel pack drew, from the full result when stored, else the shown lines."""
    full = h.get("full") if isinstance(h.get("full"), dict) else {}
    lines = ((full.get("forecast") or {}).get("series") if isinstance(full.get("forecast"), dict) else None) \
        or res.get("series") or {}
    return [((ln.get("centre") or {}).get("rule", "timesfm") if isinstance(ln.get("centre"), dict)
             else ln.get("centre") or "timesfm") for ln in lines.values() if isinstance(ln, dict)]


# A level (a price, a rate, a concentration, a daily mean) has no meaningful sum over days or series; a flow (sales, units,
# kWh in a day) does. Read from the measure's own names: the forecast pack's title and the uploaded data's numeric columns.
LEVEL_MEASURE = re.compile(r"price|spot|\brate\b|_rate|pm2|pm10|pm_|concentration|temperature|\btemp|index|\blevel|yield|"
                           r"ratio|percent|pct|%|\u00b5g|ug_?m3|humidity|pressure|_mean\b|\bmean\b|_avg|\bavg\b|average|"
                           r"per_barrel|per barrel|/bbl|usd_per|exchange|fx\b|"
                           # Panel round 2 (2026-11-26): "S&P 500 Daily Close" was given a 20-day total. Closes, stock
                           # indexes, stored quantities and anomalies are levels too.
                           r"\bclose\b|closing|adj_close|\bclose_|s&p|nasdaq|dow jones|\bdjia\b|ftse|nikkei|"
                           r"storage|inventor(?:y|ies)|\bppm\b|co2|anomal|unemployment|inflation|\bcpi\b", re.I)
FLOW_MEASURE = re.compile(r"_sum\b|\bsum\b|total|sales|revenue|units|count|volume|kwh|orders|demand|quantity|qty", re.I)


def is_level_name(text: str) -> bool:
    """True when a measure's name reads as a level (a price, rate, concentration), and not as a flow that sums over time."""
    return bool(LEVEL_MEASURE.search(text or "")) and not FLOW_MEASURE.search(text or "")


def _level_domain(goal: str) -> bool:
    """True when the goal names a domain whose measure is a level: a policy rate, an unemployment rate, a price."""
    from prophet_agent.forecast import candidates as cd
    from prophet_agent.research import driver_families as dfam
    domain = dfam.detect(goal)
    return domain in cd.MEAN_REVERTING or domain in cd.LEVEL_LOG_DOMAINS


def measure_is_level(history) -> bool:
    """True when the forecast measure is a level whose total over the horizon means nothing (live WTI rep9: "80% range for the
    20-day total is $1,644-$1,987" of an oil price; Beijing: a 14-day panel total of PM2.5 concentrations, 12,222 ug/m3). A
    name that reads as a flow (sales, kWh, a daily sum) wins over one that reads as a level."""
    names: list[str] = []
    for h in history:
        if not isinstance(h, dict) or h.get("kind") != "tool":
            continue
        args = h.get("args") if isinstance(h.get("args"), dict) else {}
        if h.get("tool") == "forecast_report" and isinstance(args.get("title"), str):
            names.append(args["title"])
        # Round 20261129-150148 (AURATE): the pack was titled "Forecast" and no inspect_data ran, so the cash rate got an
        # "80% range of the 60-step total: 202 to 410". The series' own name (RBA_cash_rate_target) and the goal's domain
        # say what the measure is.
        if h.get("tool") in ("forecast_report", "backtest_series", "calibrate_intervals") and not h.get("error"):
            src = args.get("source")
            if isinstance(src, dict) and isinstance(src.get("name"), str):
                names.append(src["name"])
            if h.get("tool") == "forecast_report" and isinstance(args.get("goal"), str) and _level_domain(args["goal"]):
                return True
        if _ok_result(h, "inspect_data") is not None:
            r = h["full"] if isinstance(h.get("full"), dict) else h["result"]
            prof = r.get("profile") if isinstance(r.get("profile"), dict) else r
            for col in prof.get("columns") or []:
                if isinstance(col, dict) and col.get("kind") == "number":
                    names.append(str(col.get("name")))
                elif isinstance(col, str) and ": number" in col:
                    names.append(col.split(":", 1)[0])
    return is_level_name(" ".join(names))


PANEL_VERDICTS_LISTED = 20     # up to this many series get one line each; beyond it, counts and the exceptions


def panel_verdicts(obs: dict, history) -> dict | None:
    """Each series of a panel pack with its verdicts side by side: the pack's health check and the panel backtest's best model
    for that series, with its MASE and the best simple rule's. None unless obs is a panel pack and a panel backtest exists.

    Live Beijing rep8 (measured, 2026-11-23), goal "give each station's forecast with its verdict": the pack held each
    station's health and panel_backtest each station's scores, in two results; the planner tried to join them from files, the
    evaluator rejected three finishes for missing verdicts, and the mission ended partial with a correct forecast."""
    res = obs.get("result") if isinstance(obs, dict) and obs.get("tool") == "forecast_report" and not obs.get("error") else None
    if not isinstance(res, dict) or not res.get("n_series"):
        return None
    bt = next((r for h in reversed(with_delegated(history)) if isinstance(r := _ok_result(h, "panel_backtest"), dict)
               and isinstance(r.get("per_entity"), list)), None)
    if bt is None:
        return None
    rules = ("naive", "seasonal_naive", "mean_last_season", "drift")
    scores = {str(e.get("entity")): e for e in bt["per_entity"] if isinstance(e, dict)}
    rows: dict[str, str] = {}
    counts: dict[str, dict[str, int]] = {"health": {}, "backtest_best": {}}
    exceptions: list[str] = []
    full = obs.get("full") if isinstance(obs.get("full"), dict) else {}
    full_series = (full.get("forecast") or {}).get("series") if isinstance(full.get("forecast"), dict) else None
    if isinstance(full_series, dict) and full_series:
        lines = {n: {"health": (fc.get("health") or {}).get("verdict") if isinstance(fc, dict) else None}
                 for n, fc in full_series.items()}
    else:
        lines = res.get("series") or {}
    for name, line in lines.items():
        health = line.get("health") if isinstance(line, dict) else None
        e = scores.get(str(name)) or {}
        models = {k: v for k, v in e.items() if k != "entity" and isinstance(v, (int, float))}
        best = min(models, key=models.get) if models else None
        rule = min((k for k in models if k in rules), key=models.get, default=None)
        text = f"health {health}"
        if best:
            text += f"; backtest best {best} (MASE {models[best]:.3g}" + (f", best simple rule {rule} {models[rule]:.3g}"
                                                                          if rule and rule != best else "") + ")"
        rows[str(name)] = text
        counts["health"][str(health)] = counts["health"].get(str(health), 0) + 1
        if best:
            counts["backtest_best"][best] = counts["backtest_best"].get(best, 0) + 1
        if health != "ok" or (best in rules):
            exceptions.append(f"{name}: {text}")
    drawn = set(_panel_rules(obs, res))
    basis = "health from this pack; scores from the newest panel_backtest" + (
        "; the health check judged TimesFM's line, not the drawn centre" if drawn and drawn != {"timesfm"} else "")
    if len(rows) <= PANEL_VERDICTS_LISTED:
        return {"per_series": rows, "basis": basis}
    return {"counts": counts, "series_scored": f"{len(scores)} of {len(rows)} (the stored panel_backtest view)",
            "exceptions": exceptions[:PANEL_VERDICTS_LISTED],
            "basis": basis + "; exceptions are series whose health is not ok or whose best model was a simple rule"}


PANEL_SCORE_OF = {"global_blend": "blend"}     # the pack's rule name -> panel_backtest's model name


def check_panel_centre(history) -> dict | None:
    """A panel pack that draws one rule for every series draws one the panel backtest did not score worse than its best by more
    than RULE_TOLERANCE. None when there is no panel pack, no panel backtest, or the pack sets rules per series.

    Live electricity rep11 (measured, 2026-11-23): panel_backtest put TimesFM first (overall MASE 1.331) and the pooled model
    fourth (1.539, 16 % worse); the pack drew the pooled model for all 60 clients, and its total was 3.08 million kWh where
    rep10's TimesFM pack gave 4.38 million. Nothing compared the drawn panel centre with the ranking."""
    pack = next(((h, r) for h in reversed(history) if isinstance(r := _ok_result(h, "forecast_report"), dict)
                 and r.get("n_series")), None)
    bt = next((r for h in reversed(with_delegated(history)) if isinstance(r := _ok_result(h, "panel_backtest"), dict)
               and isinstance(r.get("overall"), dict) and r.get("best_overall")), None)
    if pack is None or bt is None:
        return None
    rules = set(_panel_rules(*pack))
    if len(rules) != 1:
        return None
    rule = rules.pop()
    scored, best = PANEL_SCORE_OF.get(rule, rule), str(bt["best_overall"])
    overall = bt["overall"]
    if not isinstance(overall.get(scored), (int, float)) or not isinstance(overall.get(best), (int, float)):
        return None
    if scored == best or overall[scored] <= overall[best] * (1 + RULE_TOLERANCE):
        return _check("panel_centre_matches_backtest", True,
                      f"the panel pack draws {rule}, within {RULE_TOLERANCE:.0%} of the best panel score ({best})")
    pct = 100 * (overall[scored] / overall[best] - 1)
    return _check("panel_centre_matches_backtest", False,
                  f"the panel pack draws {rule} for every series, but panel_backtest scored it {overall[scored]:.3g} overall "
                  f"against {overall[best]:.3g} for {best}, {pct:.0f}% worse; rebuild the pack with centre "
                  f"'{ {'blend': 'global_blend'}.get(best, best) }', or set rules per series from the per-entity scores")


GLOBAL_RULES = ("global_gbm", "global_blend")
# A sentence that says which rule is the centre line, as opposed to ranking the methods ("TimesFM wins on 21 clients, global_gbm on 17").
_CENTRE_CLAIM = re.compile(r"centre|center|\bpack\b|delivered|\bdraws?\b|\bassigns?\b|forecast (?:uses|used|was|is)\b", re.I)


def _centre_named_wrong(text: str, obs: list) -> dict | None:
    """The answer says the centre line is one global rule while the newest panel pack drew the other for every series. Blocks.

    Live electricity 29acb1c0 (2026-11-23): the last forecast_report drew global_blend for all 60 clients, but a ledger written
    earlier said global_gbm, and the answer stated "the panel pack assigns global_gbm as the centre for every client". The
    check reads the pack's own rules; a sentence that names both rules, or negates the claim, is not read as a claim."""
    pack = next(((h, r) for h in reversed(obs) if isinstance(r := _ok_result(h, "forecast_report"), dict) and r.get("n_series")),
                None)
    if pack is None:
        return None
    rules = set(_panel_rules(*pack))
    if len(rules) != 1 or next(iter(rules)) not in GLOBAL_RULES:
        return None
    drawn = next(iter(rules))
    for unit in grounding.sentences(text):
        low = unit.lower()
        named = [r for r in GLOBAL_RULES if r in low]
        if not named or drawn in named or not _CENTRE_CLAIM.search(low):
            continue
        if re.search(r"\bnot\b|\bnor\b|rather than|instead of|requested", low):
            continue
        return _check("answer_centre_named_right", False,
                      f"the answer says the centre is {named[0]} ({unit.strip()[:160]}), but the newest forecast pack draws "
                      f"{drawn} for every series; name {drawn}, and take the other rule out")
    return None


# A table in the answer that gives each station's day-by-day figures must copy them from that station's own day. The figure
# check matches a number against every number in the evidence, so a table cell of 52 is "grounded" by any 52 anywhere.
# Live Beijing 0137871e (2026-11-23): the table gave Aotizhongxin day 1 as 52 (12 to 132); the stored forecast gives 40.7
# (4.5 to 114.2), and the figure check passed it.
_DAY_HEAD = re.compile(r"\bday\s*(\d{1,3})\b", re.I)
_AVG_HEAD = re.compile(r"average|\bmean\b", re.I)
_BAND_HEAD = re.compile(r"\bq\s*\d|\d\s*%|\bband|\brange\b|\blow|\bhigh|\blower\b|\bupper\b|\binterval|\bmin\b|\bmax\b|"
                        r"percentile|quantile", re.I)
_NUMBER_TOKEN = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


_SEP_ROW = re.compile(r"\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?")


def _row_cells(line: str) -> list[str]:
    """A table row's cells, with or without its outer pipes ("| a | b |" and "a | b" are both two cells)."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return s.split("|")


def _table_blocks(lines: list[str]) -> list[tuple[int, int]]:
    """(start, stop) of each markdown table in the lines.

    A run of pipe-bounded lines is a table, as before. Audit round 6m: a run with a separator row is a table too, even without
    outer pipes ("Station | Day 1" over "--- | ---"); its header is the line above the separator, so a pipe in the prose above
    does not join it."""
    out, i = [], 0
    while i < len(lines):
        if "|" not in lines[i] or not lines[i].strip():
            i += 1
            continue
        j = i
        while j < len(lines) and "|" in lines[j] and lines[j].strip():
            j += 1
        block = lines[i:j]
        if all(_is_table_line(l) for l in block):
            out.append((i, j))
        else:
            seps = [k for k, l in enumerate(block) if _SEP_ROW.fullmatch(l.strip())]
            if seps:
                out.append((i + max(seps[0] - 1, 0), j))
        i = j
    return out


def _tables(text: str) -> list[list[list[str]]]:
    """The markdown tables in a text, each as its rows of cells, separator rows dropped."""
    lines, tables = text.splitlines(), []
    for start, stop in _table_blocks(lines):
        rows = [[c.strip() for c in _row_cells(l)] for l in lines[start:stop]]
        rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) for c in r if c)]
        if rows:
            tables.append(rows)
    return tables


def _printed_matches(token: str, value: float) -> bool:
    """A printed figure matches the value when it is the value rounded to the printed decimals."""
    digits = token.replace(",", "")
    decimals = len(digits.split(".")[1]) if "." in digits else 0
    return abs(float(digits) - value) <= 0.5 * 10 ** -decimals + 1e-9


def _panel_series(obs: list) -> dict | None:
    """The newest panel forecast's series keyed by lower-cased name, read from its full result; None when there is none."""
    pack = next(((h, r) for h in reversed(obs) if isinstance(r := _ok_result(h, "forecast_report"), dict) and r.get("n_series")),
                None)
    if pack is None:
        return None
    h, res = pack
    full = h.get("full") if isinstance(h.get("full"), dict) else res
    fc_part = full.get("forecast") if isinstance(full, dict) else None
    series = fc_part.get("series") if isinstance(fc_part, dict) else None
    if not isinstance(series, dict) or not series:
        return None
    return {str(k).lower(): v for k, v in series.items() if isinstance(v, dict)}


def _day_columns(header: list[str]) -> tuple[dict[int, int], int | None]:
    """A header's day columns (column index -> day number) and its average column. A band header is never a day.

    A bare number header ("1", "14") is a day column too (audit round 6l): a station table often writes its days that way,
    and the day is only compared when its row names a station, so a plain number elsewhere is not checked.
    """
    day_cols, avg_col = {}, None
    for i, cell in enumerate(header):
        days = _DAY_HEAD.findall(cell)
        if _BAND_HEAD.search(cell):
            continue                       # "Day 14 q10" holds a band edge, not the point
        if not days and re.fullmatch(r"\d{1,3}", cell.strip()):
            day_cols[i] = int(cell.strip())
        elif len(days) == 1 and "→" not in cell and "->" not in cell:
            day_cols[i] = int(days[0])
        elif _AVG_HEAD.search(cell):
            avg_col = i
    return day_cols, avg_col


def _station_series(cell: str, by_name: dict) -> dict | None:
    """The series a table's first cell names: the exact name, or the name with a suffix in brackets or after a dash.

    Audit round 6m: "Aotizhongxin (north)" and "Aotizhongxin - north" named a station, but an exact match alone left their wrong
    figures unchecked. A suffix must follow a space and a separator, so "Dingling Annex" is not read as "Dingling"."""
    name = re.sub(r"[*_`]", "", cell).strip().lower()
    if name in by_name:
        return by_name[name]
    m = re.match(r"^(.+?)\s*(?:\([^)]*\)|\s[-–—:,]\s.*)$", name)
    return by_name.get(m.group(1).strip()) if m else None


_TOTAL_HEAD = re.compile(r"^(?:total|sum)\b", re.I)


def _total_column(header: list[str]) -> int | None:
    """The column named Total or Sum: the horizon total of the station's point forecast. A band or day header is never one.

    Audit round 6m: a "Total" column had no day and no average name, so its figures were never checked."""
    for i, cell in enumerate(header):
        c = re.sub(r"[*_`]", "", cell).strip()
        if _TOTAL_HEAD.match(c) and not _BAND_HEAD.search(c) and not _DAY_HEAD.search(c):
            return i
    return None


def _table_matches_panel(text: str, obs: list) -> dict | None:
    """The day-by-day cells of a station table match that station's own forecast on that day. Blocks on the first mismatch.

    Read from the newest panel forecast's full result. A row is a station when its first cell names a series exactly; a
    day column is a header with one "Day n"; a cell is checked when it holds the point alone or the point with its band.
    """
    by_name = _panel_series(obs)
    if by_name is None:
        return None
    checked, wrong = 0, []
    for table in _tables(text):
        day_cols, avg_col = _day_columns(table[0])
        total_col = _total_column(table[0])
        if not day_cols and avg_col is None and total_col is None:
            continue
        for row in table[1:]:
            fc = _station_series(row[0], by_name)
            if fc is None:
                continue
            point = _numbers(fc.get("point")) or []
            quant = fc.get("quantiles") if isinstance(fc.get("quantiles"), dict) else {}
            lo_all, hi_all = _numbers(quant.get("0.1")) or [], _numbers(quant.get("0.9")) or []
            for i, k in day_cols.items():
                if i >= len(row) or not (1 <= k <= min(len(point), len(lo_all), len(hi_all))):
                    continue
                toks = _NUMBER_TOKEN.findall(row[i])
                if not toks:
                    continue
                expected = (point[k - 1], lo_all[k - 1], hi_all[k - 1])
                # Audit round 6l: a point with its band is read whole. Any other shape ("52 (12)", "52 ± 5", "52 (12 to 132,
                # 90%)") still has its leading figure, the point, checked, so the extra figures cannot hide a wrong point.
                pairs = zip(toks, expected) if len(toks) in (1, 3) else [(toks[0], expected[0])]
                ok = all(_printed_matches(t, e) for t, e in pairs)
                checked += 1
                if not ok:
                    wrong.append(f"{row[0].strip(' *')} day {k} is {row[i]}; the forecast gives {expected[0]:.1f} "
                                 f"({expected[1]:.1f} to {expected[2]:.1f})")
            if avg_col is not None and avg_col < len(row) and point:
                toks = _NUMBER_TOKEN.findall(row[avg_col])
                if toks:                   # the leading figure is the average, whatever follows it (audit round 6l)
                    checked += 1
                    mean = sum(point) / len(point)
                    if not _printed_matches(toks[0], mean):
                        wrong.append(f"{row[0].strip(' *')} average is {row[avg_col]}; the forecast averages {mean:.1f}")
            if total_col is not None and total_col < len(row) and point:
                toks = _NUMBER_TOKEN.findall(row[total_col])
                if toks:                   # the leading figure is the horizon total of the point forecast (audit round 6m)
                    checked += 1
                    total = sum(point)
                    if not _printed_matches(toks[0], total):
                        wrong.append(f"{row[0].strip(' *')} total is {row[total_col]}; the forecast sums to {total:.1f}")
    if not checked:
        return None
    if wrong:
        return _check("answer_table_matches_forecast", False,
                      f"{len(wrong)} table cell(s) do not match the station's own forecast: {wrong[0][:200]}. Copy each "
                      "station's figures for each day from the forecast, not from another row")
    return _check("answer_table_matches_forecast", True, f"{checked} table cell(s) match each station's own forecast")


def _is_table_line(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and s.endswith("|") and len(s) > 1


def _restate(cell: str, values: list[float]) -> str:
    """The cell's numbers replaced in order by ``values``, each printed to the decimals it had; the rest of the cell is kept."""
    it = iter(values)

    def _one(m: re.Match) -> str:
        tok = m.group(0)
        decimals = len(tok.split(".")[1]) if "." in tok else 0
        return f"{next(it):.{decimals}f}"
    return _NUMBER_TOKEN.sub(_one, cell)


def _snap_block(lines: list[str], start: int, stop: int, by_name: dict, fixed: list[tuple[str, str]]) -> None:
    """Corrects one markdown table's station day and average cells in place, recording each (old, new) cell."""
    rows = [_row_cells(lines[k]) for k in range(start, stop)]
    day_cols, avg_col = _day_columns([c.strip() for c in rows[0]])
    total_col = _total_column([c.strip() for c in rows[0]])
    if not day_cols and avg_col is None and total_col is None:
        return
    for k in range(1, len(rows)):
        cells = rows[k]
        if all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in cells if c.strip()):
            continue                                   # the separator row
        fc = _station_series(cells[0], by_name)
        if fc is None:
            continue
        point = _numbers(fc.get("point")) or []
        quant = fc.get("quantiles") if isinstance(fc.get("quantiles"), dict) else {}
        lo_all, hi_all = _numbers(quant.get("0.1")) or [], _numbers(quant.get("0.9")) or []
        targets = [(i, (point[d - 1], lo_all[d - 1], hi_all[d - 1])) for i, d in day_cols.items()
                   if 1 <= d <= min(len(point), len(lo_all), len(hi_all))]
        if avg_col is not None and point:
            targets.append((avg_col, (sum(point) / len(point),)))
        if total_col is not None and point:
            targets.append((total_col, (sum(point),)))
        changed = False
        for i, expected in targets:
            if i >= len(cells) or "," in cells[i]:
                continue
            toks = _NUMBER_TOKEN.findall(cells[i])
            if len(toks) not in (1, len(expected)):
                continue
            if all(_printed_matches(t, e) for t, e in zip(toks, expected)):
                continue
            new = _restate(cells[i], list(expected[:len(toks)]))
            if new != cells[i]:
                fixed.append((cells[i].strip(), new.strip()))
                cells[i] = new
                changed = True
        if changed:
            line = lines[start + k]
            lead, trail = line[: len(line) - len(line.lstrip())], line[len(line.rstrip()):]
            s = line.strip()
            body = "|".join(cells)
            # The row keeps its own form: a row written without outer pipes is rewritten without them (audit round 6m).
            lines[start + k] = lead + ("|" if s.startswith("|") else "") + body + ("|" if s.endswith("|") else "") + trail


def snap_tables(text: str, obs: list) -> tuple[str, list[tuple[str, str]]]:
    """The answer with each station table's day and average cells set to the newest panel forecast, and the (old, new) pairs.

    The same kind of copying slip snap corrects in a figure, found by the same check: the row names the station and the
    column names the day, so the printed value is known. Only a cell holding one number, or a point with its band and no
    thousands comma, is changed, and only when it differs from the forecast at its printed decimals. Live Beijing 80bbc853
    (2026-11-23): eight stations' day cells were not their stored values; the one rewrite copied them wrong again, and the
    answer left partial.
    """
    by_name = _panel_series(obs)
    if by_name is None:
        return text, []
    lines = text.split("\n")
    fixed: list[tuple[str, str]] = []
    for start, stop in _table_blocks(lines):
        _snap_block(lines, start, stop, by_name, fixed)
    return "\n".join(lines), fixed


def panel_sentence(history) -> str:
    """The newest panel pack in plain words: which centre line it drew for how many series, and the panel total with both
    bounds named for what they assume.

    Live electricity rep10 (measured, 2026-11-23): the pack drew TimesFM for all 60 clients and the answer said the blend was
    the centre line; it called the sum of the clients' 10-90% bounds the likely range and said that assumed independent
    errors (summing bounds assumes every client misses the same way at once)."""
    for h in reversed(with_delegated(history)):
        res = _ok_result(h, "forecast_report")
        if not isinstance(res, dict) or not res.get("n_series"):
            continue
        rules = _panel_rules(h, res)
        counts: dict[str, int] = {}
        for r in rules:
            counts[r] = counts.get(r, 0) + 1
        n = res.get("n_series")
        shown = sum(counts.values())
        if counts and shown == n:
            parts = [f"{CENTRE_WORDS.get(r, r)} for {'all ' if k == n else ''}{k} series" for r, k in
                     sorted(counts.items(), key=lambda kv: -kv[1])]
            text = " The panel pack's centre line: " + "; ".join(parts) + "."
        else:
            text = ""
        pt = res.get("panel_total")
        if isinstance(pt, dict) and measure_is_level(history):
            text += (" No panel total is given: the measure is a level (a price, rate or concentration), so a sum over series "
                     "or days means nothing; read each series' own line and range.")
            pt = None
        if isinstance(pt, dict) and isinstance(pt.get("centre"), (int, float)):
            ind, tog = pt.get("if_entities_miss_independently") or {}, pt.get("if_entities_miss_together") or {}
            if all(isinstance(d.get(k), (int, float)) for d in (ind, tog) for k in ("q10", "q90")):
                text += (f" Panel total over {pt.get('steps')} steps: {pt['centre']:,.0f}. Its 80% range lies between two bounds: "
                         f"{ind['q10']:,.0f} to {ind['q90']:,.0f} if the series miss independently, and {tog['q10']:,.0f} to "
                         f"{tog['q90']:,.0f} if they all miss the same way at once (the sum of each series' own bounds, the "
                         "cautious one).")
        return text
    return ""


FEW_WINDOWS = 5     # a backtest with fewer windows than this says little about a range's width


def trust_statement(history) -> str:
    """One computed paragraph on how far to trust the forecast: the backtest score against the best simple rule, what that
    means for the centre line, and how often the range held. It is appended to the answer as written by code, so a model can
    never misquote it (live: an answer said a range "reached 87.5%" when the stored calibration said otherwise)."""
    f = trust_facts(history)
    extra = panel_sentence(history)
    found = _measured_total(history)
    if found is not None:
        mr, h = found
        # SciFore (2026-11-24): this sentence is appended to the answer, then the withheld-total check reads it. A level,
        # or a pack that withheld its total, must not be called a total here or the check fails on Prophet's own line.
        level = measure_is_level(history)
        withheld = _withheld_totals(history if isinstance(history, list) else [])
        if level or withheld:
            why = next(iter(withheld.values()), "")
            head_range = ((" The pack withheld a summed total (" + why + ")." if why else "")
                          + (" This measure is a level, so it is not summed over the horizon." if level else "")
                          + f" 80% range of its average over the {h} steps: {mr['mean_q10']:,.2f} to "
                          f"{mr['mean_q90']:,.2f} (centre {mr['mean']:,.2f})")
            noun = "value"
        else:
            head_range = (f" 80% range of the {h}-step total: {mr['q10']:,.0f} to {mr['q90']:,.0f} (per step on average: "
                          f"{mr['mean']:,.2f}, range {mr['mean_q10']:,.2f} to {mr['mean_q90']:,.2f})")
            noun = "total"
        extra = (head_range + f", using the day-to-day error correlation "
                 f"measured over {mr['origins']} past windows of {mr['measured_horizon']} steps"
                 + (f", extended to {h} steps at the same average correlation between days"
                    if mr["measured_horizon"] != h else "")
                 + f"; built the same way, the range held the actual {noun} in {mr['held_measured']} of {mr['origins']} windows."
                 + extra)
    if not f or not isinstance(f.get("timesfm_mase"), (int, float)) or not isinstance(f.get("baseline_mase"), (int, float)):
        return ("**Accuracy check (computed from the stored backtest):**" + extra) if extra else ""
    rule = BASELINE_NAMES.get(f["best_baseline"], str(f["best_baseline"]))
    mlw = f.get("mean_last_window")
    if f["best_baseline"] == "mean_last_season" and isinstance(mlw, dict) and mlw.get("season", 2) <= 1 and mlw.get("points"):
        rule = f"the average of the last {mlw['points']} points; no season was found, so it is not a season mean"
    head = (f"Over {f['origins']} past windows of {f['horizon']} steps, TimesFM scored MASE {f['timesfm_mase']:.3g} against "
            f"{f['baseline_mase']:.3g} for the best simple rule ({rule}).")
    v = f.get("verdict")
    drawn = _delivered_centre(history if isinstance(history, list) else [])
    if v == "baseline_better" and drawn not in (None, "timesfm"):
        # Round 20261129-163137 (AURATE): the pack drew the combination, and an instruction to put the simple rule's line
        # under TimesFM's range led the composer to type a 60-month table of 4.60 that no pack held.
        call = (f" The simple rule was more accurate than TimesFM alone; the delivered centre line is the "
                f"{CENTRE_WORDS.get(drawn, drawn)}, with its own range.")
    elif v == "baseline_better":
        call = (" The simple rule was more accurate, so use it for the centre line and treat TimesFM's range as the band; "
                "the TimesFM centre line is shown for reference only.")
    elif v == "timesfm_better":
        call = f" TimesFM was {abs(f['gain_pct']):.1f}% more accurate." if isinstance(f.get("gain_pct"), (int, float)) else ""
    elif drawn not in (None, "timesfm"):
        call = (f" The two are not distinguishable over this many windows. The delivered centre line is "
                f"{CENTRE_WORDS.get(drawn, drawn)}, with its own range.")
    else:
        call = " The two are not distinguishable over this many windows, so the centre line is no better than the simple rule."
    if f.get("random_walk") == "consistent_with_random_walk":
        call += (" A variance-ratio test finds no evidence of predictability at this sample size: the changes look like a "
                 "random walk, so no method is expected to call its direction; read the range, not the line.")
    rng = f" In that backtest the 10-90% range held {_pct(f.get('backtest_coverage'))} of outcomes (target 80%)."
    band = _delivered_band(history if isinstance(history, list) else [])
    if band is not None and drawn not in (None, "timesfm"):
        # Audit 2026-12-09: "the 10-90% range held 64.5%" quoted TimesFM's own band while the delivered band was the
        # combination's, which held 81.8% (AURATE); SPX 69.1% against 76.6%, GOLD 68.7% against 76.4%.
        rng = (f" In that backtest TimesFM's own 10-90% range held {_pct(f.get('backtest_coverage'))} of outcomes. The delivered "
               f"range is the {CENTRE_WORDS.get(drawn, drawn)}'s: scored on {band['windows']} past windows it held "
               f"{_pct(band['coverage'])} (target 80%)")
        if band.get("below") is not None and band.get("above") is not None:
            rng += f", with {_pct(band['below'])} below its 10th percentile and {_pct(band['above'])} above its 90th"
        rng += "."
        if band.get("widened"):
            rng += " Its sides were widened on today's level to hold the past errors."
        am = band.get("above_median")
        if isinstance(am, (int, float)) and (am > 0.6 or am < 0.4):
            rng += (f" {_pct(am)} of outcomes came in above its centre line, so the centre ran "
                    f"{'low' if am > 0.6 else 'high'} in the backtest.")
    elif band is None and drawn not in (None, "timesfm"):
        rng = f" In that backtest TimesFM's own 10-90% range held {_pct(f.get('backtest_coverage'))} of outcomes (target 80%)."
        if (f.get("drawn_band") or {}).get("band_source") not in ("calibrated", "checked"):   # that check is stated below
            rng += " The delivered range has a different centre and was not scored on past windows."
    members = _driver_members(history if isinstance(history, list) else [])
    if members and drawn == "combination":
        names = ", ".join(f"{n} {100 * w:.0f}%" for n, w in members)
        rng += (f" Part of the centre line is built on named drivers: {names} (together {100 * sum(w for _, w in members):.0f}%). "
                "Each earned its weight in the same backtest as every other candidate; the driver scan tested TimesFM with "
                "a driver as a covariate, which is a different model, so its verdict on a driver does not remove that driver "
                "from these members.")
    if isinstance(f.get("origins"), (int, float)) and f["origins"] < FEW_WINDOWS:
        # Round 20261130-232113 (VNUNEMP): "held 100% of outcomes" over two windows of a 27-quarter series is two outcomes' record.
        rng += (f" That is {int(f['origins'])} window{'s' if f['origins'] != 1 else ''} of a short series, too few to tell "
                "whether the range is the right width.")
    checked = f.get("drawn_band")
    if checked and checked["band_source"] in ("calibrated", "checked") and isinstance(checked["band_coverage"], (int, float)):
        n = checked["band_windows"]
        rng += (f" The range drawn was also checked around its own centre line on {f'{n} ' if _is_int(n) else ''}later windows and held "
                f"{_pct(checked['band_coverage'])} there")
        rng += (", after being widened; that figure is optimistic, because the widening was chosen on the same windows."
                if checked["band_source"] == "calibrated" else ", so it was kept as it is.")
    elif f.get("heldout_raw") is not None:
        # Audit 2026-12-22 (gold): "held 82% after calibration; the calibrated range is used" described TimesFM's own line while the
        # chart drew the drift line with an unchecked range. On UK inflation the two differ by 92 against 62 per cent.
        measured = f"{_pct(f['heldout_raw'])} raw and {_pct(f.get('heldout_calibrated'))} after calibration"
        if drawn == "combination":
            rng += f" On later held-out windows TimesFM's own range held {measured}."
        elif drawn not in (None, "timesfm"):
            rng += (f" On later held-out windows TimesFM's range held {measured}, around its own line. The range drawn is that range moved "
                    f"to {CENTRE_WORDS.get(drawn, drawn)}, and how often it holds there was not measured.")
        elif f.get("calibration") == "use_calibrated" and checked:
            rng += f" On later held-out windows it held {measured}; the range drawn is the raw one."
        else:
            used = "the calibrated range is used" if f.get("calibration") == "use_calibrated" else "the raw range is kept"
            rng += f" On later held-out windows it held {measured}; {used}."
    return "**Accuracy check (computed from the stored backtest):** " + head + call + rng + extra


# ---------------------------------------------------------------- the written answer (A6-09)

def _health_period(rec: dict) -> int | None:
    health = rec.get("health") if isinstance(rec, dict) else None
    p = health.get("period") if isinstance(health, dict) else None
    return p if _is_int(p) and p >= 2 else None


def _newest_backtest(obs: list) -> dict | None:
    return next((r for h in reversed(obs) if isinstance(r := _ok_result(h, "backtest_series"), dict)
                 and isinstance(r.get("models"), dict)), None)


def _scan_shift_counts(history: list, run_root) -> list[int] | None:
    """The level-shift counts the saved scan reports, one per entity. A saved scan with no level-shift finding holds zero."""
    findings = _saved_scan_findings(history, run_root)
    if findings is None:
        return None
    counts = [f["evidence"]["count"] for f in findings if f.get("id") == "changepoints.level_shift"
              and isinstance(f.get("evidence"), dict) and _is_int(f["evidence"].get("count"))]
    return counts or [0]


FLAGGED = ("minor", "major", "blocker")
SHIFT_DATE_DAYS = 90      # how far a stated shift date may sit from a scan break
TOPIC_WORDS = {"level_shift": "level shifts", "outliers": "outliers", "missing": "missing values or gaps"}


def _scan_topic_findings(findings: list[dict]) -> dict[str, list[dict]]:
    """The saved scan's flagged findings by answer topic: level shifts, outliers, missing values or gaps."""
    out: dict[str, list[dict]] = {"level_shift": [], "outliers": [], "missing": []}
    for f in findings:
        fid, sev, ev = str(f.get("id", "")), f.get("severity"), f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
        if sev not in FLAGGED:
            continue
        if fid == "changepoints.level_shift" and (ev.get("count") or ev.get("breaks")):
            out["level_shift"].append(f)
        elif fid.startswith("outliers."):
            out["outliers"].append(f)
        elif fid in ("values.missing", "gaps.missing") and (ev.get("missing_values") or ev.get("missing_steps")):
            out["missing"].append(f)
    return out


def _finding_dates(found: list[dict]) -> list[str]:
    """The break dates (YYYY-MM-DD) of level-shift findings."""
    return [str(b.get("at", ""))[:10] for f in found for b in (f.get("evidence") or {}).get("breaks") or [] if isinstance(b, dict)]


def _finding_summary(topic: str, found: list[dict]) -> str:
    ev = found[0].get("evidence") or {}
    if topic == "level_shift":
        dates = [str(b.get("at", ""))[:10] for b in ev.get("breaks") or [] if isinstance(b, dict)]
        return f"{ev.get('count', len(dates))} level shifts ({', '.join(dates[:6])})"
    if topic == "outliers":
        share = (ev.get("share_by_method") or {}).get(ev.get("severity_uses", "hampel"))
        return f"an outlier share of {share:.1%} ({found[0].get('severity')})" if isinstance(share, float) else "outliers"
    n = ev.get("missing_values", ev.get("missing_steps"))
    return f"{n} missing values or steps"


def fix_scan_denials(text: str, history: list, run_root) -> str:
    """The answer with each sentence that denies a finding the saved scan flagged rewritten from the scan: what it found,
    and the ledger's decision for it when one is recorded; topics the sentence denied that the scan did not flag stay denied.

    Round 20261130-111357 (AUUNEMP): "no missing values and no level shifts were detected" against three level shifts
    (1982-09-01, 1999-11-01, 2021-11-01) ended the mission partial; rounds 9 and 10 had the same sentence. The facts the
    sentence needs are the scan's and the ledger's own."""
    findings = _saved_scan_findings(history, run_root)
    if not findings or not text:
        return text
    topics = _scan_topic_findings(findings)
    texts = [(str(e.get("finding", "")) + " " + str(e.get("stage", "")), str(e.get("decision", "")))
             for entries in _saved_ledgers(history, run_root) for e in entries if isinstance(e, dict)]
    denied: dict[str, list[str]] = {}
    for topic, sentence, strong_only in grounding.denied_findings(text):
        denied.setdefault(sentence, [])
        if topic not in denied[sentence]:
            denied[sentence].append(topic)
    for sentence, names in denied.items():
        flagged = [t for t in names if topics.get(t)]
        if not flagged or all(grounding.acknowledges(text, t, _finding_dates(topics[t])) for t in flagged):
            continue
        parts = []
        for t in names:
            found = topics.get(t)
            if not found:
                parts.append(f"no {TOPIC_WORDS[t]}")
                continue
            ids = {str(f.get("id", "")) for f in found}
            decision = next((d for k, d in texts if d.strip() and any(i and i in k for i in ids)), "")
            # The ledger's words are the model's: only the first sentence, and none that dates anything (a year there is a
            # claim the date check would have to judge).
            decision = re.split(r"(?<=[.;!?])\s+", decision.strip())[0].rstrip(".;") if decision else ""
            if re.search(r"\b(?:18|19|20)\d\d\b", decision):
                decision = ""
            parts.append(_finding_summary(t, found) + (f" (decided: {decision[:140]})" if decision else ""))
        lead = re.match(r"^\s*(?:[-*]\s+|\d+\.\s+)?", sentence).group(0)
        body = sentence[len(lead):]
        opening = "the data scan found " if body[:1].islower() else "The data scan found "
        new = lead + opening + "; ".join(parts) + "."
        text = text.replace(sentence, new, 1)
    return text


def _scan_contradictions(text: str, obs: list, run_root) -> list[dict]:
    """Blocks an answer that denies what the saved scan flagged, or dates a level shift where the scan found none.

    Motivation: round 9 independent audit. CPI, AUUNEMP and SPX wrote "no level shifts, outliers or missing values"; CO2
    "Level shifts / regime changes: None detected"; NGSTORAGE "no outliers" against a 9.8% share and "one level shift in
    early 2012" against breaks in 2013, 2015, 2017, 2019 and 2023; SPX dated a break 2020-03-23 against breaks from 2021.
    Logic: the newest saved scan's findings of severity minor or above, by topic. A denial of a topic the scan flagged
    blocks ("no major outliers" only when one is major). A year placed on a shift must lie within a year of a scan break.
    """
    findings = _saved_scan_findings(obs, run_root)
    if not findings or not text:
        return []
    topics = _scan_topic_findings(findings)
    checks: list[dict] = []
    for topic, sentence, strong_only in grounding.denied_findings(text):
        found = [f for f in topics.get(topic, []) if not strong_only or f.get("severity") in ("major", "blocker")]
        if found and not grounding.acknowledges(text, topic, _finding_dates(found)):
            checks.append(_check("answer_scan_consistent", False,
                                 f"the answer says there were no {TOPIC_WORDS[topic]} ({sentence[:160]}), but the saved "
                                 f"scan flagged {_finding_summary(topic, found)}; say what the scan found and what was decided"))
            break
    stamps = []
    for f in topics["level_shift"]:
        for b in (f.get("evidence") or {}).get("breaks") or []:
            try:
                stamps.append(date.fromisoformat(str(b.get("at", ""))[:10]))
            except (AttributeError, ValueError):
                continue
    if stamps:
        # A year names the calendar year, give or take SHIFT_DATE_DAYS at either end (a break in late December of the year
        # before still reads as "early 2013"); a date names that day, give or take the same.
        def near(y: int, claimed: date | None, sentence: str = "") -> bool:
            if claimed is not None:
                return any(abs((s - claimed).days) <= SHIFT_DATE_DAYS for s in stamps)
            # Round 20261212-071515 (AURATE bda1b3b1): "(easing cycles in the 1990s rec...)" beside the scan's dates was read as a
            # shift in 1990, where the scan's break was 1992-04-30. A decade ("1990s", "1990's") spans its ten years.
            last = y + 9 if y % 10 == 0 and re.search(rf"(?<!\d){y}'?s\b", sentence) else y
            lo, hi = date(y, 1, 1) - timedelta(days=SHIFT_DATE_DAYS), date(last, 12, 31) + timedelta(days=SHIFT_DATE_DAYS)
            return any(lo <= s <= hi for s in stamps)
        # A shift dated after today is a path the forecast may take, never a break the scan could have found in the history.
        today = date.today()
        wrong = [(y, s) for y, s, d in grounding.claimed_shift_dates(text)
                 if not near(y, d, s) and not (d is not None and d > today) and not (d is None and y > today.year)]
        if wrong:
            y, s = wrong[0]
            checks.append(_check("answer_shift_dates_match", False,
                                 f"the answer places a level shift in {y} ({s[:160]}), but the saved scan's breaks are "
                                 f"{_finding_summary('level_shift', topics['level_shift'])}; use the scan's dates"))
    if not checks:
        invented = _invented_categories(text, findings)
        if invented:
            checks.append(_check("answer_scan_consistent", False,
                                 f"the answer reports a {invented[0]} among the scan's findings ({invented[1][:150]}), but the scan "
                                 "has no such check and no tool reported one; list only what the scan found"))
    if not checks:
        checks.append(_check("answer_scan_consistent", True, "the answer denies nothing the saved scan flagged"))
    return checks


# Round 13 audit (NVDA): "7 scan findings: 3 level shifts, 2 outliers, 1 variance change, 1 trend bend". The scan reports
# no variance or trend-change finding (its ids: changepoints.level_shift, outliers.share, gaps, calendar, seasonality,
# stationarity, time, censoring, trend.strength), so those two were invented.
_INVENTED = re.compile(r"\b(?:variance (?:changes?|shifts?|breaks?)|volatility (?:changes?|shifts?|breaks?|regimes?)|"
                       r"trend (?:bends?|breaks?|changes?|kinks?)|heteroscedasticity)\b", re.I)
_SHIFT_FINDING = re.compile(r"\blevel[ -]shifts?\b|\bstructural breaks?\b|\bchange-?points?\b", re.I)
_SCAN_CONTEXT = re.compile(r"\bscan\b|\bfindings?\b|\bdetected\b|\bflagged\b|\bledger\b", re.I)


def _invented_categories(text: str, findings: list) -> tuple[str, str] | None:
    ids = " ".join(str(f.get("id", "")) for f in findings if isinstance(f, dict))
    if "variance" in ids or "trend.change" in ids:
        return None
    for unit in grounding.sentences(text):
        m = _INVENTED.search(unit)
        if m and _SCAN_CONTEXT.search(unit) and not grounding.negated(unit, m.start()):
            # Round 20261201-170403 (GOLD): "Four structural breaks detected at ... where the series steps up and volatility
            # changes" describes the level shifts the scan did find; the volatility there is a verb of that finding.
            if (_SHIFT_FINDING.search(unit) and re.match(r"(?:volatility|variance)\b", m.group(0), re.I)
                    and re.search(r"\b(?:and|where|while|as|with)\s+$", unit[max(0, m.start() - 20):m.start()], re.I)):
                continue            # a verb clause of the shift finding ("steps up and volatility changes"), not a list item
            return m.group(0), unit.strip()
    return None


def fix_invented_scan_categories(text: str, history: list, run_root) -> str:
    """Remove a separable final unsupported list item; leave ambiguous sentences blocked."""
    findings = _saved_scan_findings(history, run_root)
    if not findings:
        return text
    while invented := _invented_categories(text, findings):
        sentence = invented[1]
        item = re.search(r",?\s+and\s+([^,;]+)([.!?])$", sentence, re.I)
        if not item or not re.fullmatch(r"(?:a\s+)?(?:persistent\s+)?(?:low[- ]|high[- ])?volatility\s+regime"
                                        r"(?:\s+since\s+(?:19|20)\d{2})?", item.group(1).strip(), re.I):
            break
        replacement = sentence[:item.start()] + item.group(2)
        updated = text.replace(sentence, replacement, 1)
        if updated == text:
            break
        text = updated
    return text


# Round 20261128-125459 (AUUNEMP): "was **4.1% in October 2026** (the latest official figure)", where October was 4.865; the
# phrase named a figure, not a value, and came after it, so the check did not read it.
_LATEST = re.compile(r"\b(?:latest|last|most recent)\s+(?:(?:observed|recorded|actual|official|published|available|monthly|"
                     r"weekly|daily|quarterly)\s+){0,2}(?:value|reading|level|close|observation|data point|figure|print|"
                     r"number)s?\b", re.I)
_MONTH_YEAR = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?:19|20)\d{2}\b", re.I)
_ON_DAY = re.compile(r"\b(?:closed|close|stood|settled|ended|finished|was|read|recorded)\s+(?:at|of|on)?\b", re.I)
# Quarter labels: round 20261129-051952 (VNUNEMP) quoted the official 2026-Q3 rate, 2.22 % (printed 2.2178), while the
# series forecast was monthly, derived from the quarters, and ended at 2.21348. "Official" alone stays checked (round 27:
# "4.1% in October 2026, the latest official figure" against 4.865). The figure itself is still checked by the figure check.
_OUTSIDE = re.compile(r"\bS\d{1,3}\b|release|reported|according|announced|survey|statement|forecast|predict|expected|"
                      r"range|band|centre|median|naive|baseline|\bMASE\b|\brule\b|repeat|\bmean\b|average|"
                      r"\bQ[1-4]\b|-Q[1-4]\b", re.I)
_CITATION_MARKS = re.compile(r"`[^`\n]{0,80}`|\[\s*\d+(?:\s*[,\u2013-]\s*\d+)*\s*\]")
_FIGURE = re.compile(r"(?<![\w.,-])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\d-])")
_COUNT_AFTER = re.compile(r"\s+(?:\w+\s+)?(?:points?|rows?|observations?|days?|weeks?|months?|years?|values?|records?|"
                          r"intervals?|readings?|closes|games?|matches)\b", re.I)
# Round 20261202-164831 (AUUNEMP): a quoted release "... participation rate 66.7%, down 0.2 pts" - confirms the latest print" gave 0.2 as the
# latest value. A figure in points, percentage points or basis points is a change, not a level.
_CHANGE_AFTER = re.compile(r"\s*(?:pts?|ppts?|pp|percentage[- ]points?|basis[- ]points?|bps)\b", re.I)
_DATA_WORDS = re.compile(r"\b(?:observations?|observed|closes|rows|data|series|history|record|readings)\b", re.I)
_AHEAD_WORDS = re.compile(r"\b(?:forecasts?|window|horizon|ahead|next|predict\w*|projected|steps?)\b", re.I)
_OTHER_SOURCE_DATE = re.compile(r"\b(?:outflows?|inflows?|net flows?|holdings|positioning|CFTC|COT|ETFs?|GLD|IAU|SPY)\b", re.I)
_TARGET_SERIES_WORDS = re.compile(r"\b(?:series|observations?|closes|history|monthly averages?|last observed)\b", re.I)
_SPAN_END = re.compile(r"(?:\bto\b|\bthrough\b|\buntil\b|\bending\b|[–—]|\s-\s)\s*(\d{4}-\d{2}-\d{2})")


_STRENGTH_CLAIM = re.compile(r"\b(?:cycle|seasonal(?:ity)?|season)\b[^.;\n]{0,40}?\bstrength\s*(?:of\s*|=\s*|:\s*|~\s*)?(\d?\.\d+)"
                             r"|\bstrength\s*(?:of\s*|=\s*|:\s*|~\s*)?(\d?\.\d+)[^.;\n]{0,40}?\b(?:cycle|seasonal|season)", re.I)
# Live (GOLD 278da80b, round 20261207-193654): "a plateau at the upper bound (censoring.plateau, 1.2% of values), and outlier
# shares of 0.0%, 3.1%..." read 1.2% as an outlier share, because the gap crossed ")" and ",". A gap never crosses a bracket
# or a comma, so a percentage belongs to the outlier it sits beside.
_OUTLIER_CLAIM = re.compile(r"\boutliers?\b[^.;\n(),]{0,25}?(\d+(?:\.\d+)?)\s*%|(\d+(?:\.\d+)?)\s*%[^.;\n(),]{0,25}?\boutliers?\b", re.I)


def _keyed_values(obj: Any, key_test: Callable[[str], bool], out: list[float], depth: int = 0) -> None:
    """Every number kept under a key that passes key_test, anywhere in a tool result."""
    if depth > 8:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if key_test(str(k)) and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                out.append(float(v))
            elif key_test(str(k)) and isinstance(v, dict):
                _keyed_values(v, lambda _k: True, out, depth + 1)
            else:
                _keyed_values(v, key_test, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:400]:
            _keyed_values(v, key_test, out, depth + 1)


def _measured(obs: list, run_root, key_test: Callable[[str], bool], word: str = "") -> list[float]:
    """Values kept under matching keys, and numbers printed within a few words after ``word`` in tool output text (a
    helper that prints "cycle_strength 0.927" in stdout measured it too). Numbers the model typed into its own code are
    not counted (grounding._typed_numbers)."""
    vals: list[float] = []
    typed = grounding._typed_numbers(obs) if word else set()
    for h in with_delegated(obs):
        if isinstance(h, dict) and h.get("kind") == "tool" and not h.get("error"):
            for res in (h.get("full"), h.get("result")):
                _keyed_values(res, key_test, vals)
                if word and res is not None:
                    text = grounding._as_text(res).replace("\\n", "\n")
                    for m in re.finditer(word + r"[^\n]{0,40}", text, re.I):
                        vals.extend(float(t.replace(",", "")) for t in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", m.group(0))
                                    if t not in typed)
    for f in _saved_scan_findings(obs, run_root) or []:
        _keyed_values(f.get("evidence"), key_test, vals)
    return vals


def _near_written(token: str, values: list[float], scale: float = 1.0) -> bool:
    x = float(token)
    dec = len(token.split(".")[1]) if "." in token else 0
    tol = 0.5 * 10 ** -dec + 1e-9
    return any(abs(v * scale - x) <= tol for v in values)


def _named_measures(text: str, obs: list, run_root) -> list[dict]:
    """Blocks a cycle strength or an outlier share the tools never measured.

    Motivation: panel round 11 audit. AUUNEMP: "moderate annual cycle (strength 0.34)" where the scan measured seasonal
    strength 0.0 and the forecast found no cycle, and "outliers: 1.7% of points" where the scan measured 4.4% (Hampel) and
    5.6%; both numbers were typed into the model's own ledger text and passed because 0.34 and 1.7 occur elsewhere.
    Logic: a strength written next to cycle or season must be a value kept under a key with "strength" in its name; an
    outlier percentage must be a value kept under a "share" key (as a fraction) or a key with "outlier" in it.
    """
    checks: list[dict] = []
    if not text:
        return checks
    strengths = None
    for m in _STRENGTH_CLAIM.finditer(text):
        token = m.group(1) or m.group(2)
        strengths = strengths if strengths is not None else _measured(obs, run_root, lambda k: "strength" in k.lower(),
                                                                      "strength")
        if strengths and not _near_written(token, strengths):
            checks.append(_check("answer_measures_match", False,
                                 f"the answer gives a cycle strength of {token}, but no tool measured it (measured strengths: "
                                 f"{', '.join(f'{v:.2f}' for v in sorted(set(strengths))[:6])}); give a measured value"))
            break
    shares = None
    for m in _OUTLIER_CLAIM.finditer(text):
        token = m.group(1) or m.group(2)
        # Round 20261202-045600 (VNUNEMP): "The single outlier is 2020-Q1 (2.3447%)" gives the outlier's value in a named period,
        # not a share of the points. A figure that follows a date or period label is that period's value.
        if m.group(1) and re.search(r"\b(?:19|20)\d{2}\b|\bQ[1-4]\b", text[m.start():m.start(1)]):
            continue
        shares = shares if shares is not None else _measured(
            obs, run_root, lambda k: "share" in k.lower() or "outlier" in k.lower() or k.lower() in ("hampel", "stl_remainder"),
            "outlier")
        if shares and not (_near_written(token, shares, 100.0) or _near_written(token, shares)):
            checks.append(_check("answer_measures_match", False,
                                 f"the answer gives an outlier share of {token}%, but the scan measured "
                                 f"{', '.join(f'{v:.1%}' for v in sorted(set(v for v in shares if v <= 1))[:4])}; give "
                                 "the measured share"))
            break
    return checks


_ANNUAL = re.compile(r"\b(?:annual|yearly|12-month|twelve-month)\b[^.;\n]{0,25}?\b(?:cycle|season\w*|pattern|periodicity)\b|"
                     r"\b(?:cycle|season\w*|pattern|periodicity)\b[^.;\n]{0,15}?\b(?:annual|yearly)\b", re.I)


_SETTING = re.compile(r"\b(?:set to|was set|configured|specified|as requested|you asked|parameter|argument|season\s*=|"
                      r"was used|were used|used as the)", re.I)


def _annual_word(text: str, obs: list) -> list[dict]:
    """Blocks a cycle called annual when the measured period is not a year in the series' own steps.

    Motivation: panel round 12 (GISTEMP): "Annual cycle measured at 24 months (strength 0.55)" on a monthly series, where a
    year is 12 steps; round 11 the same answer called a measured 24 "annual". Logic: steps per year = 365.25 / series_step
    (days) from the newest forecast record; a measured period more than 15 percent from it is not annual.
    """
    # Round 13 (GISTEMP): a quoted passage ("timeseries are available for annual, seasonal and individual months") is the
    # source's words, not the answer's claim about the cycle.
    text = re.sub(r"\"[^\"\n]{0,400}\"|“[^”\n]{0,400}”", " ", text or "")
    if not text or not _ANNUAL.search(text):
        return []
    rec = next((r for h in reversed(obs) if (r := _forecast_record(h)) is not None), None)
    if rec is None:
        return []
    period = _health_period(rec)
    step = _finite((rec.get("config") or {}).get("series_step")) if isinstance(rec.get("config"), dict) else None
    if not period or not step or step <= 0:
        return []
    # A daily step may be a trading or business calendar (252 or 260 steps a year). Only a measured period longer than a year
    # is read: a short one (2 or 10 steps against a stated annual cycle) is usually the health measure missing the season,
    # and the cycle-length check already reads a stated number.
    years = [365.25 / step] + ([252.0, 260.0] if step <= 1.5 else [])
    per_year = min(years, key=lambda y: abs(period - y))
    if period <= per_year * 1.15:
        return []
    # Round 14 (GISTEMP): "Seasonality was set to 12 months (annual cycle) as specified" states a setting, not a measurement.
    units = [u for u in grounding.sentences(text) if _ANNUAL.search(u) and not _SETTING.search(u)
             and not grounding.negated(u, _ANNUAL.search(u).start())]
    if not units:
        return []
    unit = units[0]
    return [_check("answer_cycle_matches_health", False,
                   f"the answer calls the cycle annual ({unit.strip()[:140]}), but the measured period is {period} steps and "
                   f"a year is about {per_year:.0f} steps of this series; describe it as a {period}-step cycle, not annual")]


_PROB_WORDS = re.compile(r"\b(?:probabilit\w*|chance\w*|odds|likelihood|title|top[- ]?\w*|relegat\w*|playoffs?|play-in|"
                         r"champions|promotion)\b", re.I)
_PERCENT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*%")
# Round 20261130-111357 (EPL): "Key Arsenal player injury (Saka, Odegaard): 15% probability; title probability -10 to -15 pp"
# is a scenario's probability and its effect, not Arsenal's simulated chance. A line about an event, a scenario or a shift
# in percentage points is not a team's simulated probability.
# Round 20261130-221938 (EPL): "Polymarket prices Arsenal at 73.5% to win the title, aligned with the model" gives the market's
# figure, not the simulation's; a line that names a market, bookmaker, odds or a rating site is another source's probability.
# Round 20261203-040423 (EPL): "Liverpool's defensive stability supports current points pace (judgement, 60% probability)" is the lead's
# own scenario probability; a line that calls its figure a judgement is not the simulation's.
_SCENARIO_LINE = re.compile(r"\b(?:polymarket|markets?|bookmakers?|odds|betting|priced?|prices?|implied|opta|clubelo|elo|"
                            r"scenarios?|injur\w*|suspen\w*|sack\w*|dismiss\w*|manager\w*|shocks?|risks?|events?|"
                            r"transfers?|pp|percentage points?|if|would|could|rises?|rising|falls?|drops?|climbs?|"
                            r"lifts?|judg\w+)\b|(?:^|[\s(])[+\u2212]\d", re.I)


_OUTSIDE_LEAD = re.compile(r"^\s*(?:[-*\u2022]\s*)?\*\*[^*\n]{0,80}?\b[\w-]+\.(?:com|org|net|co|io|uk|au|gov|edu|info|news)\b[^*\n]{0,60}\*\*",
                           re.I)
_QUOTED_FIGURES = re.compile(r"\u201c[^\u201d\n]{3,400}\u201d|\"[^\"\n]{3,400}\"")


_RULE_CUE = re.compile(r"\b(?:capped|limit(?:ed|s)?|thresholds?|ceilings?|squad costs?|SCR|PSR|FFP|wage[- ]to[- ]revenue)\b", re.I)
# "1.83 average margin, 30% draws": a share of matches (draws, possession) in a driver row, not a team's chance (same round, EPL).
_MATCH_SHARE = re.compile(r"\s*(?:draws?\b|possession\b|of\s+(?:all\s+)?(?:matches|games|fixtures)\b)", re.I)
_CHANCE_CUE = re.compile(r"\b(?:probabilit\w*|chances?|likelihood|odds|to win|simulat\w*)\b", re.I)


def _team_probabilities(text: str, obs: list) -> list[dict]:
    """Blocks a percentage given for a team's simulated probability that is none of that team's probabilities.

    Motivation: panel round 12 audit (EPL): "Probability to finish in the top four: 87%" where the simulation held 0.865 for
    the club; 87 passed grounding because it appears elsewhere. Logic: the team is the last team (from the newest
    simulate_season rows) named on or before the line; a percentage on a line with a probability word must round to one of
    that team's values between 0 and 1.
    """
    sim = next((r for h in reversed(obs) if isinstance(h, dict) and _ok_result(h, "simulate_season") is not None
                for r in (h.get("full"), h.get("result")) if isinstance(r, dict) and isinstance(r.get("teams"), list)), None)
    if sim is None or not text:
        return []
    probs: dict[str, list[float]] = {}
    for row in sim["teams"]:
        if isinstance(row, dict) and isinstance(row.get("team"), str):
            probs[row["team"]] = [float(v) for k, v in row.items() if isinstance(v, (int, float)) and not isinstance(v, bool)
                                  and 0.0 <= v <= 1.0 and k not in ("current",)]
    # Round 20261201-000122 (EPL): "Manchester City - title 14.0%" was read against Arsenal because the simulation spells the club
    # "Man City" and the line's club was not found, so the last club named stayed the one the figure was read against.
    from prophet_agent.forecast.sports import _CLUB_ALIASES, club_key
    alias = {a.title(): t for t in probs for a, v in _CLUB_ALIASES.items() if v == club_key(t)}
    # In a paired sentence such as "model gives Man City 19.6% vs. market 8.1%", the market wording causes the
    # ordinary line scan below to skip both figures. Check the model side against that club's simulation row here.
    market_prices = _market_prices(obs)
    for line in text.splitlines():
        for label, match in _model_vs_market_pairs(line, market_prices):
            team = next((name for name in probs if club_key(name) == club_key(label)), None)
            if team is None or any(_matches_value(match.group("model"), 100 * value) for value in probs[team]):
                continue
            return [_check("answer_team_probability", False,
                           f"the answer gives {match.group('model')}% as the model probability for {team} beside a market quote, "
                           f"but the simulation's probabilities for {team} are "
                           f"{', '.join(f'{100 * value:.1f}%' for value in probs[team])}; give the simulated value")]
    names = sorted([*probs, *alias], key=len, reverse=True)
    if not names:
        return []
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in names) + r")\b")
    team = None
    section_prob = False
    # Round 20261201-073737 (EPL): "All other clubs have <1% title probability." after a blank line was read against Brighton, the
    # last club listed. A blank line ends the club's paragraph, and a line about other or every club names no single club.
    # Round 20261209-072935 (EPL aa7026ea): "any top-six club breaching the 115% red threshold faces ..." under Man City's lines was
    # read as City's probability. A line about any club names no single club.
    others = re.compile(r"\b(?:all |the )?(?:other|remaining) (?:clubs|teams)\b|\bevery (?:club|team)\b|\beach (?:club|team)\b|"
                        r"\bany (?:[\w-]+ ){0,2}(?:club|team|side)s?\b", re.I)
    for line in text.splitlines():
        if not line.strip():
            team = None
            continue
        if re.match(r"\s*#{1,6}\s", line):
            section_prob = False         # a new heading starts a new section
            # Round 20261202-211132 (EPL): "## Outside context" followed a club's rows, and a Bank of England line ("inflation about 5%
            # by mid-2027") was read as Arsenal's probability. A heading ends the club's section; its own text may name another.
            team = None
        if line.lstrip().startswith("|") and not pattern.search(line):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not cells or not all(re.fullmatch(r"[:\- ]*", cell) for cell in cells):
                # A table owns its probability context. In particular, the later market-price table must not inherit
                # "Title" / "Top places" from the generated simulation table above it (round 20261206-072851, EPL).
                section_prob = (bool(_PROB_WORDS.search(line))
                               and not bool(re.search(r"\b(?:market|prices?|odds|implied)\b", line, re.I)))
        # Round 13 (NBA): "- San Antonio Spurs: 15 -> 46 [41-52], 74%" under a legend line that says "playoff probability";
        # the row itself carries no probability word.
        section_prob = section_prob or bool(_PROB_WORDS.search(line) and not pattern.search(line))
        found = [alias.get(n, n) for n in pattern.findall(line)]
        if len(set(found)) > 1:
            team = None                  # a line about several teams: no single team to read against
            continue
        if found:
            team = found[0]
        elif line.lstrip().startswith("|"):
            team = None                  # a table row names its own team ("Manchester City" when the file says "Man City")
        if team is None or not (_PROB_WORDS.search(line) or section_prob) or _NOT_PROB.search(line) \
                or _SCENARIO_LINE.search(line):
            continue
        # Audit 2026-12-09 E7: "Arsenal 61% to win the title, more than any other side" skipped the whole line, so a wrong 61% passed.
        # A line about other or any club is skipped only when it names no club itself; when it does, the figures before the
        # phrase are that club's and are checked, and those after it are about the others.
        if (other := others.search(line)):
            if not found:
                continue
            line = line[:other.start()]
        # Round 20261203-230138 (EPL): "- **statsultra.com (28 Dec 2025):** \u201cPremier League 2026/27: Arsenal 67% to win the league\u201d
        # earlier simulation, lower" is an outside page's figure in its own bullet, quoted; it is checked against that page, not
        # against this simulation. A bullet led by a site's name, and a figure inside quotation marks, are another source's.
        if _OUTSIDE_ITEM.match(line) or _OUTSIDE_LEAD.match(line):
            continue
        line = _QUOTED_FIGURES.sub(" ", line)
        for m in _PERCENT.finditer(line):
            token = m.group(1)
            # Round 20261204-210500 (EPL): "expected final 81.2 points (10-90% 73-89)" gave "90%" for Arsenal, the label of a range;
            # a percentage that closes a range ("10-90%", "10 to 90%") is not a team's probability.
            if re.search(r"\d\s*(?:[-\u2013\u2014]|to)\s*$", line[max(0, m.start(1) - 6):m.start(1)]):
                continue
            # The same round: 115% is a ratio (a wage or squad-cost threshold), and no probability is above 100%.
            if float(token) > 100:
                continue
            # Round 20261210-081520 (EPL 36f3fb69): "SCR compliance assumes all title contenders remain under 70% UEFA limit" was read
            # as 70% for Man City, named earlier in the line. A percentage that is the figure of a limit, cap, threshold or ratio
            # (the words follow it, or "limit of" precedes it) is a rule's number, not a team's chance.
            # Round 20261210-103719 (EPL 5147b305): "squad costs capped at 85% of revenue (70% for Champions League clubs)" was read as 85%
            # for Man City. A rule cue (capped, limit, squad costs, SCR, PSR) in the clause just before the figure, with no
            # probability word there, makes it the rule's number, so the parenthetical 70% is skipped too.
            window = line[max(0, m.start(1) - 60):m.start(1)]
            if (re.match(r"\s*(?:[\w-]+\s+){0,2}(?:limits?|caps?|thresholds?|ceilings?|ratios?|margins?)\b", line[m.end():], re.I)
                    or re.search(r"\b(?:limit(?:ed)?|cap(?:ped)?|thresholds?|ceilings?|ratios?)\s+(?:of|at|to|is|was)\s*$",
                                 line[max(0, m.start(1) - 24):m.start(1)], re.I)
                    or (_RULE_CUE.search(window) and not _CHANCE_CUE.search(window))
                    or _MATCH_SHARE.match(line[m.end():])):
                continue
            if not any(_matches_value(token, 100 * v) for v in probs[team]):
                return [_check("answer_team_probability", False,
                               f"the answer gives {token}% for {team} ({line.strip()[:120]}), but the simulation's "
                               f"probabilities for {team} are {', '.join(f'{100 * v:.1f}%' for v in probs[team])}; give the "
                               "simulated value")]
    return []


# Round 20261130-221938 (EPL): "Polymarket ... implies Arsenal 73.5%, Liverpool 14.8%, Man City 7.6%, Chelsea 3.8%, Tottenham 1.9%,
# Brighton 1.5%" where the stored prices were Liverpool 13.2%, Man City 5.0%, Brighton 3.9%, Chelsea 1.8%, Tottenham 0.8%. Each
# figure appears somewhere in the evidence (14.8% is City's simulated title chance), so grounding passed them. A price the
# answer attributes to a market is read against that market's own price for that outcome.
_MARKET_WORDS = re.compile(r"polymarket|prediction[- ]markets?|\bmarkets? (?:price[sd]?|impl\w+|put|gives?|has|have|show\w*)|"
                           r"\bprice[sd]? (?:in|at|by)\b|market-implied(?= (?:\d|probabilit|odds|chance|price|pricing|likelihood|cuts?|hikes?))|"
                           r"market prices?", re.I)
# Round 20261201-005358 (AURATE): "Forecast centre: 4.98% - weighted blend of TimesFM, simple rules, market-implied paths and
# structural models" names a method, not a price. Round 20261201-024556 (SPX): "Market-implied range (VIX, ...)" is a volatility
# reading. "market-implied" is a market word only before a probability word or a figure.
# Round 20261201-000122 (AURATE, AUUNEMP): "The scenario probabilities are judgement, not market prices: ... 25%" was read as a
# sentence about what a market prices. A sentence that says the figure is not a market's, or is a judgement, is not one.
# Round 20261202-004654 (AURATE): "Market prices shallow cuts within 3 months - confirmed by bank-bill implied forwards (1m 4.705%,
# 3m 4.72%) [`market_benchmark step 5`]" gives interest rates from the market benchmark, not a prediction market's prices.
_NOT_MARKET = re.compile(r"\bnot (?:a |the |from )?(?:market|prediction)|\bjudg(?:e)?ments?\b|\bscenario probabilit|"
                         r"\bbank[- ]bills?\b|\bimplied forwards?\b|\bmarket_benchmark\b", re.I)
# Round 20261201-014432 (AURATE): an outside-context bullet, "**RBA Rate Watch (rbaratewatch.com, 27 Nov 2026):** "Markets currently
# expect ...", quotes a page; its figures are checked against that page, not against a prediction market.
_OUTSIDE_ITEM = re.compile(r"^\s*(?:[-*\u2022]\s*)?\*\*[^*\n]{2,80}\(\s*[\w.-]+\.[a-z]{2,}[^)\n]*\):?\*\*", re.I)
# Round 20261201-014432 (EPL): "markets give Arsenal 73.5%, Liverpool 13.2%; the simulation's title probabilities (Arsenal 74.7%,
# ...16.5%)" had its second clause read as market prices because it holds two percentages. A clause about the simulation, the
# model or the forecast that names no market is not one.
_OWN_CLAUSE = re.compile(r"\b(?:simulation|simulated|model|forecast|backtest|our)\b", re.I)
_CLAUSE_BREAK = re.compile(r"\b(?:while|whereas|versus|vs\.?|but|compared|against|than)\b|;", re.I)


def _market_prices(obs: list, subagents: bool = False) -> dict[str, list[float]]:
    """{outcome label: [price as a share, ...]} over the liquid and thin markets of every stored prediction_markets call.

    ``subagents`` also reads the calls a sub-agent made. Only the check that asks whether a percentage beside a market's name is
    some stored price uses it; the checks that pair a label ("Ukraine", "US", "China") with the price beside it read the lead's
    own calls, since a sub-agent's contracts bring labels of unrelated outcomes that a line could be mistaken to name."""
    from prophet_agent.runtime import market_block
    out: dict[str, list[float]] = {}
    spelled: dict[str, str] = {}
    for _as_of, e in (market_block.all_events(obs) if subagents else market_block._events(obs)):
        for m in e.get("markets") or []:
            if isinstance(m, dict) and m.get("label") and isinstance(m.get("yes"), (int, float)):
                # Round 20261201-064721 (AURATE): "No change" (8 Dec meeting, 97.9%) and "No Change" (February, 73.5%) were two
                # labels, so the December price was read against the February ones. Labels that differ only in case are one.
                label = spelled.setdefault(str(m["label"]).strip().lower(), str(m["label"]))
                out.setdefault(label, []).append(float(m["yes"]))
    return out


def _model_vs_market_pairs(line: str, prices: dict[str, list[float]]) -> list[tuple[str, Any]]:
    """Find the market-side quote in a clause shaped like 'model gives X 19% vs. market 8%'."""
    from prophet_agent.forecast.sports import club_key

    aliases: list[tuple[str, str]] = []
    for label in prices:
        for alias in {label.lower(), club_key(label)}:
            if len(alias) >= 3:
                aliases.append((alias, label))
    aliases.sort(key=lambda item: -len(item[0]))
    pairs: list[tuple[str, Any]] = []
    for alias, label in aliases:
        pattern = re.compile(
            r"\bmodel\s+(?:gives?|puts?|shows?|estimates?|assigns?)\s+"
            + r"(?<![\w])" + re.escape(alias) + r"(?![\w])\s+(?:at\s+)?"
            + r"(?P<model>\d{1,3}(?:\.\d+)?)\s*%\s+vs\.?\s+(?:the\s+)?market\s+(?:at\s+)?"
            + r"(?P<market>\d{1,3}(?:\.\d+)?)\s*%",
            re.I,
        )
        pairs.extend((label, match) for match in pattern.finditer(line))
    return pairs


def _model_vs_market_claims(text: str, prices: dict[str, list[float]]) -> tuple[list[dict], set[str]]:
    """Validate only the market-side figure in a model-versus-market comparison."""
    paired_lines: set[str] = set()
    for line in text.splitlines():
        pairs = _model_vs_market_pairs(line, prices)
        if not pairs:
            continue
        paired_lines.add(line)
        for label, match in pairs:
            token = match.group("market")
            if any(_matches_value(token, 100 * value) for value in prices[label]):
                continue
            stored = ", ".join(f"{100 * value:.1f}%" for value in sorted(set(prices[label])))
            return ([_check("answer_market_price", False,
                            f"the answer gives market {token}% for {label} beside the model's {match.group('model')}%, "
                            f"but the stored prediction_markets price for {label} is {stored}; give the stored market price")],
                    paired_lines)
    return [], paired_lines


def _fix_model_vs_market_quotes(text: str, obs: list) -> str:
    """Repair only the market-side percentage when one stored outcome price is unambiguous."""
    prices = _market_prices(obs)
    if not text or not prices:
        return text
    replacements: list[tuple[int, int, str]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        for label, match in _model_vs_market_pairs(content, prices):
            values = sorted(set(round(100 * value, 6) for value in prices[label]))
            if len(values) != 1 or _matches_value(match.group("market"), values[0]):
                continue
            token = match.group("market")
            decimals = max(len(token.partition(".")[2]), len(f"{values[0]:g}".partition(".")[2]))
            start, end = match.span("market")
            replacements.append((offset + start, offset + end, f"{values[0]:.{decimals}f}"))
        offset += len(line)
    for start, end, value in reversed(replacements):
        text = text[:start] + value + text[end:]
    return text


# Round 20261203-221947 (SPX): "US recession by end-2026 and end-2027 are well below the 11.7% model probability" gives the model's
# figure as the thing the market is compared with. What follows "below", "above" or "lower than" is the comparator, not a price.
_MARKET_TURN = re.compile(r"\b(?:aligned|consistent|agrees?|agreeing|in line|compared|compares|against|the (?:model|simulation|forecast)|"
                          r"model\s+(?:gives?|puts?|shows?|estimates?|assigns?)|"
                          r"this forecast|forecast'?s|our|vs\.?|versus|while|whereas|but|(?:well |far |much |slightly )?"
                          r"(?:below|above|under|over)|(?:lower|higher|less|more|smaller|larger|greater) than)\b|;", re.I)


def _market_spreads(obs: list) -> list[tuple[float, float]]:
    """(bid, ask) as percentages, for every stored market that prints both."""
    from prophet_agent.runtime import market_block
    out: list[tuple[float, float]] = []
    for _as_of, e in market_block.all_events(obs):
        for m in e.get("markets") or []:
            if isinstance(m, dict) and isinstance(m.get("bid"), (int, float)) and isinstance(m.get("ask"), (int, float)):
                out.append((100 * float(m["bid"]), 100 * float(m["ask"])))
    return out


def _market_sentence_percents(text: str, prices: dict[str, list[float]], spreads: list[tuple[float, float]] | None = None,
                              obs: list | None = None) -> list[dict]:
    """Blocks a sentence that says what a market prices when none of its percentages is a stored price (or its complement).

    Round 20261130-221938 (SPX): "Prediction markets price a US recession by end-2026 at ~20-25%" stood above a code-written block
    whose price was 2.8%. The part of the sentence before it turns to the forecast ("consistent with", "while the model") is read."""
    from prophet_agent.runtime import grounding
    stored = [100 * v for vs in prices.values() for v in vs]
    for unit in grounding.sentences(text):
        if not _MARKET_WORDS.search(unit) or _NOT_MARKET.search(unit) or _OUTSIDE_ITEM.match(unit):
            continue
        if _judgement_scenario_bullet(unit, text, obs or []):
            continue
        head = _MARKET_TURN.split(unit)[0]
        # Round 20261201-064721 (AUUNEMP): "US recession probability (NFCI, 10.9%) and RBA meeting probabilities (prediction
        # markets)" put a model's figure before the market words. A price follows the words that name the market.
        # Round 20261202-055502 (SPX): "| Recession risk (NFCI, prediction markets) | ... | NFCI 12-month probability 10.9%;
        # prediction markets show a low recession risk |" put a model's figure in a table cell of its own, before the market
        # words of the next cell. A cell or a clause cut by | or ; is read alone: a figure there needs a market word before it.
        tokens: list[str] = []
        for part in re.split(r"[|;]", head):
            first = _MARKET_WORDS.search(part)
            if first is None:
                # Round 20261201-105237 (GOLD): "| Risk appetite | GVZ implied vol 31.78% (...); ... | options market prices wide
                # uncertainty |" names the market only after the turn; the implied volatility before it is not a market's price.
                continue
            tokens += [m.group(1) for m in _PERCENT.finditer(part[first.start():])]
        if not tokens:
            continue
        if any(_matches_value(t, v) or _matches_value(t, 100 - v) for t in tokens for v in stored):
            continue
        # Round 20261203-221947 (GOLD): "(1.5-2.8%)" for Polymarket's 2.7% (bid 2.5, ask 2.9) and Kalshi's 1.5%. A figure between a
        # market's bid and ask is a price that market printed, as the market probability check reads it.
        if spreads and all(any(lo - 0.05 <= float(t) <= hi + 0.05 for lo, hi in spreads) or
                           any(_matches_value(t, v) or _matches_value(t, 100 - v) for v in stored) for t in tokens):
            continue
        shown = ", ".join(f"{v:.1f}%" for v in sorted(set(round(x, 1) for x in stored), reverse=True)[:8])
        return [_check("answer_market_price", False,
                       f"the answer says what a market prices ({unit.strip()[:140]}), but none of its percentages is a stored "
                       f"prediction_markets price (the stored prices include {shown}); write the stored price, or say in words "
                       "that the markets agree or disagree without a figure")]
    return []


def _judgement_scenario_bullet(unit: str, text: str, obs: list) -> bool:
    """A named scenario's probability is not a quote of the market path it compares against."""
    scenario = next((h for h in reversed(obs) if isinstance(h, dict) and h.get("kind") == "tool"
                     and h.get("tool") == "scenario_forecast" and "error" not in h
                     and isinstance(h.get("result"), dict)), None)
    if not scenario:
        return False
    for row in (scenario.get("args") or {}).get("scenarios") or []:
        if not isinstance(row, dict) or row.get("probability_source") != "judgement":
            continue
        name, probability = row.get("name"), row.get("probability")
        if not isinstance(name, str) or not name or not isinstance(probability, (int, float)) or isinstance(probability, bool):
            continue
        pattern = (r"\s*[-*]\s*" + re.escape(name) + r"\s*\((\d+(?:\.\d+)?)%\s+probability\)"
                   r"\s*→\s*\*\*tested as scenario\*\*\.\s*")
        m = re.fullmatch(pattern, unit, re.I)
        def same_percent(token: str) -> bool:
            decimals = len(token.partition(".")[2])
            return abs(float(token) - 100 * probability) <= 0.5 * 10 ** -decimals + 1e-9
        if not m or not same_percent(m.group(1)):
            continue
        label = (r"scenario probabilities are judgement, not market prices:\s*"
                 + re.escape(name) + r"\s+(\d+(?:\.\d+)?)%")
        stated = re.search(label, text, re.I)
        if stated and same_percent(stated.group(1)):
            return True
    return False


# Round 20261201-221845 (AURATE): "price the December decision at 98.3% no change, 1.7% for a 25 bp hike, and 0% for a cut" puts
# each figure before its label. Read label-then-figure, "no change" took the 1.7% that belongs to the hike, and the repair
# then rewrote it to 98.3%. A label with a figure right before it owns that figure.
_FIGURE_BEFORE = re.compile(r"\d\s*%\s*(?:for|on|in|of|at)?\s*$")


def _figure_precedes(prefix: str) -> bool:
    return bool(_FIGURE_BEFORE.search(prefix))


def _clauses_with_tail(line: str) -> list[tuple[int, int, str]]:
    """(start, end, clause + the next 14 characters) for each clause of the line, so a lookahead can see a "vs" that the clause
    split took away."""
    cuts = [0, *[m.end() for m in _CLAUSE_BREAK.finditer(line)]]
    ends = [*[m.start() for m in _CLAUSE_BREAK.finditer(line)], len(line)]
    return [(a, b, line[a:b + 14]) for a, b in zip(cuts, ends)]


# Round 20261205-162242 (GOLD): a 97% *above-rate threshold* price was described as a 97% chance of a cut.
# A threshold does not identify whether the Fed cut; check the quoted event and period, not just the number.
_FED_CUT_MARKET = re.compile(r"\b(?:kalshi|polymarket|prediction[- ]markets?|market(?:s| pricing)?|fed[- ]funds futures)\b", re.I)
_CUT_PROBABILITY = re.compile(r"(?P<p>\d{1,3}(?:\.\d+)?)\s*%\s+(?:probability|chance|odds)\s+"
                              r"(?:of\s+(?:a\s+)?(?:fed\s+)?(?:rate\s+)?cuts?|"
                              r"(?:that\s+)?(?:the\s+)?fed\s+(?:will\s+)?cut(?:s)?\s+rates?)\b", re.I)
_CUT_FOLLOWING_PROBABILITY = re.compile(r"\bhave\s+(?:a\s+)?(?P<p>\d{1,3}(?:\.\d+)?)\s*%\s+(?:probability|chance|odds)\b", re.I)
_CUT_EVENT = re.compile(r"\b(?:cuts?|cutting)\b", re.I)
_FED_MONTH = re.compile(r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(?:\d{1,2},?\s+)?(20\d{2})\b", re.I)

# A threshold market's price belongs to that exact threshold. A percentage from another outcome in the same event must not
# validate a paraphrase such as "62% chance of fed funds above 3.75%" when 62% prices "above 4.25%".
_FED_THRESHOLD_PROBABILITY = re.compile(r"(?P<p>\d{1,3}(?:\.\d+)?)\s*%\s*(?:probability|chance|odds)\b", re.I)
_FED_THRESHOLD = re.compile(r"(?P<direction>above|over|greater\s+than|below|under|less\s+than|at\s+least|at\s+most|>=|<=|>|<)\s*"
                            r"(?P<level>\d+(?:\.\d+)?)\s*%", re.I)
_FED_THRESHOLD_LABEL = re.compile(r"\b(?P<direction>above|over|greater\s+than|below|under|less\s+than|at\s+least|at\s+most|>=|<=|>|<)\s*"
                                  r"(?P<level>\d+(?:\.\d+)?)\s*%", re.I)


def _threshold_direction(value: str) -> str:
    direction = re.sub(r"\s+", " ", value.strip().lower())
    if direction in {"above", "over", "greater than", ">"}:
        return "above"
    if direction in {"below", "under", "less than", "<"}:
        return "below"
    if direction in {"at least", ">="}:
        return "at least"
    if direction in {"at most", "<="}:
        return "at most"
    return direction


def _fed_threshold_market_claims(text: str, obs: list) -> list[dict]:
    """Require a Fed funds probability claim to match the quoted threshold and, when stated, meeting month."""
    from prophet_agent.runtime import market_block

    events = market_block._events(obs)
    if not events:
        return []
    for unit in grounding.sentences(text):
        # Split on comparison separators first, so "judgement" in one clause cannot exempt the market quote after it.
        for clause in re.split(r"[|;—–]", unit):
            if (not (_MARKET_WORDS.search(clause) or _FED_CUT_MARKET.search(clause)) or _NOT_MARKET.search(clause)
                    or _OUTSIDE_ITEM.match(clause)
                    or not re.search(r"\b(?:fed(?:eral)? funds(?:\s+rate)?|policy rate|interest rate)\b", clause, re.I)):
                continue
            probabilities = list(_FED_THRESHOLD_PROBABILITY.finditer(clause))
            thresholds = list(_FED_THRESHOLD.finditer(clause))
            # Multiple claims in one sentence need clause-level pairing. Leave those to the existing outcome-label check rather
            # than guessing which price belongs to which threshold.
            if len(probabilities) != 1 or len(thresholds) != 1:
                continue
            probability, threshold = probabilities[0], thresholds[0]
            direction = _threshold_direction(threshold.group("direction"))
            level = float(threshold.group("level"))
            months = list(_FED_MONTH.finditer(clause))
            month = min(months, key=lambda match: abs(match.start() - threshold.start())) if months else None
            candidates: list[float] = []
            for _, event in events:
                event_text = str(event.get("title") or "")
                event_month = _FED_MONTH.search(event_text)
                if month:
                    if (not event_month or event_month.group(1)[:3].lower() != month.group(1)[:3].lower()
                            or event_month.group(2) != month.group(2)):
                        continue
                if not re.search(r"\b(?:fed(?:eral)? funds(?:\s+rate)?|policy rate|interest rate)\b", event_text, re.I):
                    continue
                for market in event.get("markets") or []:
                    if not isinstance(market, dict) or market.get("thin") or not isinstance(market.get("yes"), (int, float)):
                        continue
                    label = str(market.get("label") or market.get("question") or "")
                    quoted = _FED_THRESHOLD_LABEL.search(label)
                    if (quoted and _threshold_direction(quoted.group("direction")) == direction
                            and abs(float(quoted.group("level")) - level) < 1e-9):
                        candidates.append(100 * float(market["yes"]))
            # Without a dated event, the text must identify one unambiguous price across the fetched events.
            expected = sorted({round(value, 6) for value in candidates})
            if expected and all(_matches_value(probability.group("p"), value) for value in expected):
                continue
            if not expected:
                detail = "no liquid fetched Fed funds market has that threshold for the stated meeting"
            else:
                shown = ", ".join(f"{value:.1f}%" for value in expected)
                detail = f"the matching Fed funds threshold is priced at {shown}, not {probability.group('p')}%"
            return [_check("answer_market_price", False,
                           f"the answer gives {probability.group('p')}% as the probability of the Fed funds rate being "
                           f"{direction} {level:g}% ({clause.strip()[:140]}), but {detail}; use the matching price or leave the "
                           "figure out")]
    return []


def _fed_cut_market_claims(text: str, obs: list) -> list[dict]:
    """Require an actual cut contract for an explicit market probability of cuts."""
    from prophet_agent.runtime import grounding, market_block
    events = market_block._events(obs)
    if not events:
        return []
    for unit in grounding.sentences(text):
        if not _FED_CUT_MARKET.search(unit) or not re.search(r"\b(?:fed|federal funds)\b", unit, re.I):
            continue
        claims = list(_CUT_PROBABILITY.finditer(unit))
        if not claims and _CUT_EVENT.search(unit):
            claims = list(_CUT_FOLLOWING_PROBABILITY.finditer(unit))
        for claim in claims:
            tail = unit[claim.end():]
            period_text = tail if (_FED_MONTH.search(tail) or re.search(r"\b(?:in|during|by)\s+20\d{2}\b", tail, re.I)) else unit[:claim.start()]
            date = _FED_MONTH.search(period_text)
            annual = re.search(r"\b(in|during|by)\s+(20\d{2})\b", period_text, re.I) if not date else None
            by_month = bool(date and re.search(r"\bby\s*$", period_text[:date.start()], re.I))
            matched = False
            for _, event in events:
                for row in event.get("markets") or []:
                    if not isinstance(row, dict) or row.get("thin") or not isinstance(row.get("yes"), (int, float)):
                        continue
                    question = str(row.get("question") or "") + " " + str(row.get("label") or "")
                    if not _CUT_EVENT.search(question) or not _matches_value(claim.group("p"), 100 * row["yes"]):
                        continue
                    event_dates = _FED_MONTH.findall(question)
                    if date and not any(m[:3].lower() == date.group(1)[:3].lower() and y == date.group(2)
                                        for m, y in event_dates):
                        continue
                    if by_month and not re.search(r"\bby\s+" + re.escape(date.group(1)[:3]), question, re.I):
                        continue
                    if annual and not re.search(r"\b" + re.escape(annual.group(1)) + r"\s+"
                                                + re.escape(annual.group(2)) + r"\b", question, re.I):
                        continue
                    matched = True
                    break
                if matched:
                    break
            if not matched:
                return [_check("answer_market_price", False,
                               "the answer attributes a rate-cut probability to a market, but no stored cut contract "
                               "matches that price and stated month; an above-rate threshold is not a cut probability")]
    return []


_MARKET_RANGE = re.compile(r"(?P<lo>\$?\d[\d,]*(?:\.\d+)?)\s*(?:to|[-–—])\s*(?P<hi>\$?\d[\d,]*(?:\.\d+)?)", re.I)
_MARKET_RANGE_PRICE = re.compile(
    r"(?P<lo>\$?\d[\d,]*(?:\.\d+)?)\s*(?:to|[-–—])\s*(?P<hi>\$?\d[\d,]*(?:\.\d+)?)"
    r"\s*(?:\(\s*(?P<pct>\d{1,3}(?:\.\d+)?)\s*%\s*\)|(?::|=)\s*(?P<pct_alt>\d{1,3}(?:\.\d+)?)\s*%)", re.I)


def _market_range_key(text: str) -> tuple[int | float, int | float] | None:
    """A bracket's endpoints, accepting prose that drops a market's trailing .99 cents."""
    match = _MARKET_RANGE.search(text)
    if not match:
        return None

    def endpoint(raw: str) -> int | float:
        value = float(raw.replace("$", "").replace(",", ""))
        whole = math.floor(value)
        # Kalshi index bins commonly print 7,400 to 7,599.99 while answers shorten the upper bound to 7,599.
        return whole if 0.98 <= value - whole < 1 else round(value, 2)

    lo, hi = endpoint(match.group("lo")), endpoint(match.group("hi"))
    return (lo, hi) if hi > lo else None


def _market_range_words(text: str) -> set[str]:
    """Topic words for identifying the asset, excluding generic market and range wording."""
    low = text.lower()
    low = re.sub(r"\bs\s*&\s*p(?:\s*500)?\b|\bsp\s*500\b", " spx ", low)
    stop = {"market", "markets", "prediction", "kalshi", "polymarket", "price", "prices", "close", "closing",
            "end", "year", "yearend", "bin", "bins", "range", "ranges", "what", "will", "the", "at", "of", "in",
            "to", "for", "on", "as", "by", "a", "an", "and", "or", "from", "this", "that", "is", "are"}
    return {word for word in re.findall(r"[a-z]+", low) if word not in stop}


def _market_range_scope(text: str) -> tuple | None:
    months = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4,
              "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8,
              "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
              "nov": 11, "november": 11, "dec": 12, "december": 12}
    month = re.search(r"\b(" + "|".join(sorted(months, key=len, reverse=True)) + r")\.?\s+(20\d{2})\b", text, re.I)
    if month:
        return ("month", months[month.group(1).lower().rstrip(".")], int(month.group(2)))
    year = re.search(r"\b(20\d{2})\b", text)
    return ("year", int(year.group(1))) if year else None


def _market_range_context_matches(unit: str, event: dict) -> bool:
    """Require the same asset and stated year/month, and honor a named market venue."""
    title = str(event.get("title") or "")
    if not title or not (_market_range_words(unit) & _market_range_words(title)):
        return False
    claim_scope, event_scope = _market_range_scope(unit), _market_range_scope(title)
    if event_scope is None:
        for raw in (event.get("ends"),):
            if isinstance(raw, str) and re.fullmatch(r"20\d{2}-\d{2}-\d{2}", raw):
                event_scope = ("year", int(raw[:4]))
                break
    if claim_scope != event_scope:
        return False
    low = (str(event.get("url") or "") + " " + title).lower()
    provider = next((name for name in ("kalshi", "polymarket") if re.search(rf"\b{name}\b", unit, re.I)), None)
    return provider is None or provider in low


def _market_range_price_check(text: str, obs: list) -> list[dict]:
    """Check every quoted bracket against that range in the matching dated market event."""
    if not text or not _MARKET_WORDS.search(text):
        return []
    from prophet_agent.runtime import market_block

    events = market_block._events(obs)
    for unit in grounding.sentences(text):
        if not _MARKET_WORDS.search(unit) or _NOT_MARKET.search(unit) or _OUTSIDE_ITEM.match(unit):
            continue
        for claim in _MARKET_RANGE_PRICE.finditer(unit):
            key = _market_range_key(claim.group(0))
            if key is None:
                continue
            candidates: list[float] = []
            relevant = False
            for _, event in events:
                if event.get("coherent") is False or not _market_range_context_matches(unit, event):
                    continue
                rows = event.get("markets") or []
                if any(_market_range_key(str(row.get("label") or row.get("question") or "")) is not None
                       for row in rows if isinstance(row, dict)):
                    relevant = True
                for row in rows:
                    if (not isinstance(row, dict) or row.get("thin")
                            or not isinstance(row.get("yes"), (int, float)) or isinstance(row.get("yes"), bool)):
                        continue
                    if _market_range_key(str(row.get("label") or row.get("question") or "")) == key:
                        candidates.append(round(100 * float(row["yes"]), 6))
            if not relevant:
                continue
            expected = sorted(set(candidates))
            token = claim.group("pct") or claim.group("pct_alt")
            if expected and len(expected) == 1 and _matches_value(token, expected[0]):
                continue
            if len(expected) > 1:
                detail = "the matching fetched market rows disagree at " + ", ".join(f"{p:g}%" for p in expected)
            elif expected:
                detail = f"the matching bin is priced at {expected[0]:g}%, not {token}%"
            else:
                detail = "no liquid fetched row prices that bin"
            return [_check("answer_market_price", False,
                           f"the answer gives {token}% for the market range {claim.group('lo')} to {claim.group('hi')} "
                           f"({unit.strip()[:120]}), but {detail}; use that bin's price or leave the figure out")]
    return []


def _fix_market_range_quotes(text: str, obs: list) -> str:
    """Correct a dated market-range quote only when one liquid row gives an unambiguous price."""
    if not text:
        return text
    from prophet_agent.runtime import market_block

    events = market_block._events(obs)
    replacements: list[tuple[int, int, str]] = []
    cursor = 0
    for unit in grounding.sentences(text):
        start = text.find(unit, cursor)
        if start < 0:
            continue
        cursor = start + len(unit)
        if not _MARKET_WORDS.search(unit) or _NOT_MARKET.search(unit) or _OUTSIDE_ITEM.match(unit):
            continue
        for claim in _MARKET_RANGE_PRICE.finditer(unit):
            key = _market_range_key(claim.group(0))
            if key is None:
                continue
            candidates: set[float] = set()
            relevant = False
            thin_match = False
            for _, event in events:
                if not _market_range_context_matches(unit, event):
                    continue
                rows = event.get("markets") or []
                if event.get("coherent") is False:
                    thin_match = thin_match or any(
                        isinstance(row, dict) and _market_range_key(str(row.get("label") or row.get("question") or "")) == key
                        for row in rows)
                    continue
                if any(_market_range_key(str(row.get("label") or row.get("question") or "")) is not None
                       for row in rows if isinstance(row, dict)):
                    relevant = True
                for row in rows:
                    if (not isinstance(row, dict) or not isinstance(row.get("yes"), (int, float))
                            or isinstance(row.get("yes"), bool)):
                        continue
                    if _market_range_key(str(row.get("label") or row.get("question") or "")) != key:
                        continue
                    if row.get("thin"):
                        thin_match = True
                        continue
                    candidates.add(round(100 * float(row["yes"]), 6))
            if relevant and not candidates and not thin_match:
                # The sentence's year can differ from the bin's ("year-end 2026 ... and 2027 year-end at 8,400-8,599.99"): the
                # note only says why there is no price, so any event of the same asset that lists the bin thin or incoherent counts.
                thin_match = any(
                    isinstance(row, dict) and (row.get("thin") or event.get("coherent") is False)
                    and _market_range_key(str(row.get("label") or row.get("question") or "")) == key
                    for _, event in events if _market_range_words(unit) & _market_range_words(str(event.get("title") or ""))
                    for row in event.get("markets") or [])
            if relevant and not candidates:
                # Round 20261211-180115 (SPX 84f395fb): "2027 year-end at 8,400-8,599.99 (12.0%)" quoted a thin row (volume
                # 1,299) of an event whose prices do not add up. No liquid row prices that bin, so there is no price to put in
                # its place: the figure is taken out, and said to be thinly traded when that is why.
                a = claim.end("hi")
                b = claim.end(0)
                replacements.append((start + a, start + b, " (thinly traded; no price quoted)" if thin_match else ""))
                continue
            if not relevant or len(candidates) != 1:
                continue
            old = claim.group("pct") or claim.group("pct_alt")
            price = candidates.pop()
            if _matches_value(old, price):
                continue
            decimals = len(old.partition(".")[2])
            field = "pct" if claim.group("pct") else "pct_alt"
            a, b = claim.span(field)
            replacements.append((start + a, start + b, f"{price:.{decimals}f}"))
    for start, end, value in reversed(replacements):
        text = text[:start] + value + text[end:]
    return text


def _market_quotes(text: str, obs: list) -> list[dict]:
    """Blocks a price the answer gives for an outcome as a market's when it is not that market's stored price."""
    if not text:
        return []
    threshold_claims = _fed_threshold_market_claims(text, obs)
    if threshold_claims:
        return threshold_claims
    range_claims = _market_range_price_check(text, obs)
    if range_claims:
        return range_claims
    cut_claims = _fed_cut_market_claims(text, obs)
    if cut_claims:
        return cut_claims
    if not _MARKET_WORDS.search(text):
        return []
    prices = _market_prices(obs)
    if not prices:
        return []
    pair_claims, paired_lines = _model_vs_market_claims(text, prices)
    if pair_claims:
        return pair_claims
    sentence = _market_sentence_percents(text, _market_prices(obs, subagents=True), _market_spreads(obs), obs)
    if sentence:
        return sentence
    from prophet_agent.forecast.sports import club_key
    aliases: list[tuple[str, str]] = []
    for label in prices:
        for a in {label.lower(), club_key(label)}:
            if len(a) >= 3:
                aliases.append((a, label))
    aliases.sort(key=lambda t: -len(t[0]))
    for line in text.splitlines():
        if line in paired_lines:
            continue
        if not _MARKET_WORDS.search(line) or _NOT_MARKET.search(line) or _OUTSIDE_ITEM.match(line):
            continue
        for a0, b0, tailed in _clauses_with_tail(line):
            clause = line[a0:b0]
            if not _MARKET_WORDS.search(clause) and not re.search(r"\d\s*%.*\d\s*%", clause):
                continue
            if not _MARKET_WORDS.search(clause) and _OWN_CLAUSE.search(clause):
                continue
            low = tailed.lower()
            for alias, label in aliases:
                for m in re.finditer(r"(?<![\w])" + re.escape(alias) + r"(?![\w])[^\d%\n]{0,24}?(\d{1,3}(?:\.\d+)?)\s*%(?!\s*(?:vs\.?|versus)\b)", low):
                    if m.end(1) > len(clause) or _figure_precedes(low[:m.start()]):
                        continue
                    token = m.group(1)
                    if not any(_matches_value(token, 100 * v) for v in prices[label]):
                        stored = ", ".join(f"{100 * v:.1f}%" for v in prices[label])
                        return [_check("answer_market_price", False,
                                       f"the answer gives {token}% for {label} as a market price ({line.strip()[:120]}), but the "
                                       f"stored prediction_markets price for {label} is {stored}; give the stored price or leave "
                                       "the figure out")]
    return []


def _fix_fed_threshold_quotes(text: str, obs: list) -> str:
    """Replace a wrong paraphrased Fed threshold price only when the matching event has one unambiguous liquid quote."""
    from prophet_agent.runtime import market_block

    events = market_block._events(obs)
    if not text or not events:
        return text
    replacements: list[tuple[int, int, str]] = []
    cursor = 0
    for unit in grounding.sentences(text):
        unit_start = text.find(unit, cursor)
        if unit_start < 0:
            continue
        cursor = unit_start + len(unit)
        for part in re.finditer(r"[^|;—–]+", unit):
            clause = part.group()
            if (not (_MARKET_WORDS.search(clause) or _FED_CUT_MARKET.search(clause)) or _NOT_MARKET.search(clause)
                    or _OUTSIDE_ITEM.match(clause)
                    or not re.search(r"\b(?:fed(?:eral)? funds(?:\s+rate)?|policy rate|interest rate)\b", clause, re.I)):
                continue
            probabilities = list(_FED_THRESHOLD_PROBABILITY.finditer(clause))
            thresholds = list(_FED_THRESHOLD.finditer(clause))
            if len(probabilities) != 1 or len(thresholds) != 1:
                continue
            probability, threshold = probabilities[0], thresholds[0]
            direction = _threshold_direction(threshold.group("direction"))
            level = float(threshold.group("level"))
            months = list(_FED_MONTH.finditer(clause))
            month = min(months, key=lambda match: abs(match.start() - threshold.start())) if months else None
            values: set[float] = set()
            for _, event in events:
                event_text = str(event.get("title") or "")
                event_month = _FED_MONTH.search(event_text)
                if month and (not event_month or event_month.group(1)[:3].lower() != month.group(1)[:3].lower()
                              or event_month.group(2) != month.group(2)):
                    continue
                if not re.search(r"\b(?:fed(?:eral)? funds(?:\s+rate)?|policy rate|interest rate)\b", event_text, re.I):
                    continue
                for market in event.get("markets") or []:
                    if not isinstance(market, dict) or market.get("thin") or not isinstance(market.get("yes"), (int, float)):
                        continue
                    quoted = _FED_THRESHOLD_LABEL.search(str(market.get("label") or market.get("question") or ""))
                    if (quoted and _threshold_direction(quoted.group("direction")) == direction
                            and abs(float(quoted.group("level")) - level) < 1e-9):
                        values.add(round(100 * float(market["yes"]), 6))
            if not values:
                # Panel round 20261206-194609 (GOLD): "96% probability of Fed funds above 4% by Jan 2027 (thin volume)" where no
                # liquid fetched market has that threshold; two composer rewrites kept the figure and the answer ended partial.
                # With no liquid price to replace it by, the figure is left out and the clause says why.
                replacements.append((unit_start + part.start() + probability.start(), unit_start + part.start() + probability.end(),
                                     "an unpriced probability (no liquid market quotes this threshold)"))
                continue
            if len(values) != 1:
                continue
            expected = values.pop()
            if _matches_value(probability.group("p"), expected):
                continue
            start = unit_start + part.start() + probability.start("p")
            end = start + len(probability.group("p"))
            replacements.append((start, end, f"{expected:g}"))
    for start, end, value in reversed(replacements):
        text = text[:start] + value + text[end:]
    return text


def fix_market_quotes(text: str, obs: list) -> str:
    """The answer with each price given for an outcome as a market's set to that market's stored price, when the outcome has one.

    Round 20261201-053012 (EPL): "Polymarket shows Arsenal at 73.5%, Manchester City at 5.0% and Liverpool at 8.1%" where the stored
    price for Liverpool is 13.2%. The stored price is the fact, so the figure is replaced, not argued over. An outcome with more
    than one stored price (a title and a top-four market) is left to the check, and a clause about the simulation is skipped as in
    the check."""
    if not text:
        return text
    text = _fix_model_vs_market_quotes(text, obs)
    text = _fix_market_range_quotes(text, obs)
    prices = _market_prices(obs)
    if not prices:
        return _fix_fed_threshold_quotes(text, obs)
    from prophet_agent.forecast.sports import club_key
    aliases: list[tuple[str, str]] = []
    for label in prices:
        for a in {label.lower(), club_key(label)}:
            if len(a) >= 3:
                aliases.append((a, label))
    aliases.sort(key=lambda t: -len(t[0]))
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        low = line.lower()
        if (_model_vs_market_pairs(line.rstrip("\r\n"), prices) or len(low) != len(line) or not _MARKET_WORDS.search(line) or _NOT_MARKET.search(line)
                or _OUTSIDE_ITEM.match(line)):
            out.append(line)
            continue
        edits: dict[int, tuple[int, str]] = {}
        for a, b, tailed in _clauses_with_tail(line):
            clause = line[a:b]
            if not _MARKET_WORDS.search(clause) and (not re.search(r"\d\s*%.*\d\s*%", clause) or _OWN_CLAUSE.search(clause)):
                continue
            for alias, label in aliases:
                if len(prices[label]) != 1:
                    continue
                for m in re.finditer(r"(?<![\w])" + re.escape(alias) + r"(?![\w])[^\d%\n]{0,24}?(\d{1,3}(?:\.\d+)?)\s*%(?!\s*(?:vs\.?|versus)\b)", low[a:b + 14]):
                    if m.end(1) > b - a or _figure_precedes(low[a:b + 14][:m.start()]):
                        continue
                    token = m.group(1)
                    if _matches_value(token, 100 * prices[label][0]):
                        continue
                    dec = len(token.split(".")[1]) if "." in token else 0
                    edits.setdefault(a + m.start(1), (a + m.end(1), f"{100 * prices[label][0]:.{dec}f}"))
        for start in sorted(edits, reverse=True):
            end, new_token = edits[start]
            line = line[:start] + new_token + line[end:]
        out.append(line)
    return _fix_fed_threshold_quotes("".join(out), obs)


def _latest_combination_report(obs: list) -> tuple[dict, dict] | None:
    """The newest forecast report, only if its delivered centre is the combination."""
    for h in reversed(obs):
        result = _ok_result(h, "forecast_report")
        if not isinstance(result, dict):
            continue
        if (h.get("args") or {}).get("centre") != "combination":
            return None
        return h, result
    return None


def _combination_band_measure(obs: list) -> dict | None:
    """The delivered combination band's held-out coverage from its final forecast report."""
    report = _latest_combination_report(obs)
    if report is None:
        return None
    h, result = report
    combination = result.get("combination")
    band = combination.get("band") if isinstance(combination, dict) else None
    coverage = _finite(band.get("coverage_scored")) if isinstance(band, dict) else None
    if coverage is None or not 0 <= coverage <= 1:
        return None
    calibration = band.get("calibration") if isinstance(band.get("calibration"), dict) else {}
    windows = calibration.get("windows")
    return {"coverage": coverage, "windows": windows if _is_int(windows) and windows > 0 else None,
            "step": h.get("step")}


def _delivered_band_coverage_claims(text: str, obs: list) -> list[dict]:
    measure = _combination_band_measure(obs)
    if not measure or not text:
        return []
    expected = 100 * measure["coverage"]
    for line in text.splitlines():
        if not re.search(r"\bdelivered\b", line, re.I) or not re.search(r"\bband\b", line, re.I):
            continue
        claims = list(re.finditer(r"\b(?:held|covered)\s+(?P<p>\d{1,3}(?:\.\d+)?)\s*%", line, re.I))
        delivered_band = re.search(r"\bdelivered\b.*?\bband\b", line, re.I)
        claim = next((item for item in claims if delivered_band and item.start() >= delivered_band.end()),
                     claims[0] if claims else None)
        if not claim or _matches_value(claim.group("p"), expected):
            continue
        windows = f" over {measure['windows']} rolling windows" if measure.get("windows") else ""
        stated = f"{claim.group('p')}%"
        return [_check("answer_band_coverage_matches_report", False,
                       f"the delivered combination band in forecast_report covers {expected:.1f}%{windows}, but this line "
                       f"attributes {stated} to the delivered band; if {stated} is the standalone TimesFM result, label it "
                       "as such and state the combination's coverage separately")]
    return []


def fix_delivered_band_coverage(text: str, obs: list) -> str:
    """Separate a raw TimesFM coverage result from the delivered combination's scored band."""
    measure = _combination_band_measure(obs)
    raw_entry, raw_backtest = None, None
    for h in reversed(obs):
        if not isinstance(h, dict):
            continue
        result = _ok_result(h, "backtest_series")
        if isinstance(result, dict) and _finite(result.get("timesfm_range_coverage_80")) is not None:
            raw_entry, raw_backtest = h, result
            break
    if not measure or not isinstance(raw_backtest, dict) or not isinstance(raw_entry, dict):
        return text
    raw_coverage = _finite(raw_backtest.get("timesfm_range_coverage_80"))
    if raw_coverage is None:
        return text
    raw_origins = raw_backtest.get("n_origins")
    report_data = _latest_combination_report(obs)
    if report_data is None:
        return text
    report, _ = report_data
    report_step = report.get("step")
    origins_text = f" over {measure['windows']} rolling windows" if measure.get("windows") else ""
    origins_text_raw = f" across {raw_origins} origins" if _is_int(raw_origins) else ""
    citations = [f"backtest_series step {raw_entry.get('step')}" if _is_int(raw_entry.get("step")) else "backtest_series"]
    calib_steps = [h.get("step") for h in obs if isinstance(h, dict) and h.get("tool") == "calibrate_intervals"
                   and h.get("error") and isinstance(h.get("step"), int)]
    if calib_steps:
        calib_steps = sorted(set(calib_steps))
        cite = (f"calibrate_intervals step {calib_steps[0]}" if len(calib_steps) == 1 else
                f"calibrate_intervals steps {calib_steps[0]}–{calib_steps[-1]}")
        citations.append(cite)
    citations.append(f"forecast_report step {report_step}" if _is_int(report_step) else "forecast_report")
    calibration_failed = any(h.get("tool") == "calibrate_intervals" and h.get("error") for h in obs if isinstance(h, dict))
    raw_clause = (f"The standalone TimesFM 10–90% band could not be calibrated and held {100 * raw_coverage:.1f}%"
                  f"{origins_text_raw}." if calibration_failed else
                  f"The standalone TimesFM 10–90% band held {100 * raw_coverage:.1f}%{origins_text_raw}.")
    replacement = (f"{raw_clause} The delivered combination band covered {100 * measure['coverage']:.1f}%{origins_text}. "
                   f"[{'; '.join(citations)}]")
    out = []
    for line in text.splitlines(keepends=True):
        if (re.search(r"\bdelivered\b", line, re.I) and re.search(r"\bband\b", line, re.I)
                and _delivered_band_coverage_claims(line, obs)):
            newline = "\n" if line.endswith("\n") else ""
            prefix = re.match(r"\s*(?:[-*]\s*)?", line).group(0)
            out.append(prefix + replacement + newline)
        else:
            out.append(line)
    return "".join(out)


def _matches_value(token: str, value: float) -> bool:
    """True when a written figure is the value at its own rounding, or the value as a percentage."""
    x = float(token.replace(",", ""))
    dec = len(token.split(".")[1]) if "." in token else 0
    tol = 0.5 * 10 ** -dec + 1e-9
    return abs(x - value) <= tol or abs(x - abs(value)) <= tol or abs(x / 100 - value) <= tol / 100


def _last_observed(obs: list) -> dict | None:
    """The last observed point the newest single-series forecast started from ({date, value}), or None."""
    for h in reversed(obs):
        rec = _forecast_record(h) if isinstance(h, dict) else None
        if isinstance(rec, dict) and isinstance(rec.get("last_observed"), dict):
            return rec["last_observed"]
        if isinstance(rec, dict):
            return None
    return None


_OTHER_INDEX = re.compile(r"\b(?:VIX|VXN|GVZ|OVX|NFCI|DXY)\b|\b(?:volatility|dollar) index\b|\bimplied vol(?:atility)?\b", re.I)


def _latest_and_end(text: str, obs: list) -> list[dict]:
    """Blocks a "latest value" that is not the last observed value, and a data span that ends after the last observation.

    Motivation: panel round 9 audit. AUUNEMP: "Latest observed value: 4.1% (October 2026)", where October was 4.86 and 4.1 was
    January's. SPX: "1,799 observed rows from 2020-01-02 to 2026-11-27" with the last close on 2026-11-24. NVDA the same, a
    day of interpolated closes past the data.
    Logic: the forecast record's last_observed. A figure right after "latest value" (and the like) in a sentence with no
    source id, release or forecast word must round to that value (or its percentage). A span in a sentence about the data,
    not the forecast, may not end after the last observed date.
    """
    last = _last_observed(obs)
    if not last or not text:
        return []
    checks: list[dict] = []
    value = _finite(last.get("value"))
    day = str(last.get("date") or "")[:10]
    if value is not None:
        for unit in grounding.sentences(text):
            # Round 20261201-233308 (AUUNEMP): "other drivers lacked tier-1 latest values `a4`, `a6`, `a7` [8,9,10]." read the
            # citation number 8 as the latest value. Citation lists and code spans name sources; they are not figures.
            unit = _CITATION_MARKS.sub(" ", unit)
            m = _LATEST.search(unit)
            if not m and day and day in unit:
                # Round 10 (NVDA): "closed at $148.82 on 2026-11-25", where 148.82 was the mean of the last four closes and
                # the close that day was 149.30. A value stated for the last observed day is that day's value.
                # Round 12 (NGSTORAGE): "was used as downloaded (882 weekly points, 2010-01-01 to 2026-11-20)" is a span, not a
                # value for that day: the verb must be followed by a figure and then the day.
                m = next((v for v in _ON_DAY.finditer(unit)
                          if re.match(r"\s*\$?" + _FIGURE.pattern + r"[^.;]{0,30}?\b(?:on|for)\s+" + re.escape(day),
                                      unit[v.end():])), None)
                # Round 20261202-080205 (SPX): "VIX, the CBOE Volatility Index, was 21.96 on 2026-11-30" gives another series'
                # value for the last day; the S&P 500's close that day was 7,390.2. A reading of a named index is not the target's.
                if m and _OTHER_INDEX.search(unit[:m.start()]):
                    m = None
            if not m or _OUTSIDE.search(unit):
                continue
            # Round 11: "latest observation 20 Nov 2026 = 3,858 Bcf" (NGSTORAGE) read the day as the value, and "521 points,
            # last observed $149.3 on 2026-11-25" (NVDA) read the count. Dates are not values, and a sentence that states
            # the last observed value anywhere states it.
            # Month and year go first: "October 2026" read as the day "October 20" left "26" as a value (round 20261128-222642).
            unit = grounding.drop_catalogue(unit)
            plain = grounding.DATE_WORDS.sub(" ", _MONTH_YEAR.sub(" ", unit))
            if any(_matches_value(f.group(1), value) for f in _FIGURE.finditer(plain)):
                continue
            tail = grounding.DATE_WORDS.sub(" ", _MONTH_YEAR.sub(" ", unit[m.end():m.end() + 60]))
            # A count ("882 weekly points", "521 rows") is not a value.
            fig = next((f for f in _FIGURE.finditer(tail) if not re.fullmatch(r"(?:19|20)\d{2}", f.group(1))
                        and not _COUNT_AFTER.match(tail[f.end():])
                        and not _CHANGE_AFTER.match(tail[f.end():])), None)
            if fig is None:
                # "was 4.1% in October 2026 (the latest official figure)": the phrase follows the figure it names.
                head = grounding.DATE_WORDS.sub(" ", _MONTH_YEAR.sub(" ", unit[max(0, m.start() - 80):m.start()]))
                # Figures before a closing quotation mark are a source's own words ("... participation rate 66.7%, down 0.2
                # pts" - confirms the latest print), not the answer's claim of the latest value (round 20261202-164831).
                head = head[max(head.rfind('"'), head.rfind("\u201d")) + 1:]
                fig = next((f for f in reversed(list(_FIGURE.finditer(head)))
                            if not re.fullmatch(r"(?:19|20)\d{2}", f.group(1)) and not _COUNT_AFTER.match(head[f.end():])
                                and not _CHANGE_AFTER.match(head[f.end():])),
                           None)
            if fig is None:
                continue
            token = fig.group(1)
            checks.append(_check("answer_latest_value", False,
                                 f"the answer gives {token} as the latest value ({unit.strip()[:160]}), but the last observed "
                                 f"value is {value:g}{' on ' + last['date'][:10] if last.get('date') else ''}; give that value, "
                                 "or say which source the figure is from"))
            break
    end = str(last.get("date") or "")[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", end):
        for unit in grounding.sentences(text):
            if not _DATA_WORDS.search(unit) or _AHEAD_WORDS.search(unit):
                continue
            # Round 20261201-170403 (GOLD): a driver-table row, "GLD outflow 20.4t week to 2026-11-20; CFTC gold rows not
            # parsed", dates another source (fund flows), not the target series.
            if _OTHER_SOURCE_DATE.search(unit) and not _TARGET_SERIES_WORDS.search(unit):
                continue
            stated = [d for d in _SPAN_END.findall(unit)]
            # A sentence that also names the last observed date (NVDA round 11: "2024-11-27 to 2026-11-27 ... last observed
            # $149.3 on 2026-11-25") gives the requested span and the real end; it does not claim data past the end.
            # A monthly series labelled at the start of each period holds the whole month: round 20261129-111603 (SPX)
            # resampled daily closes to months ("MS"), so the 25 November close was dated 2026-11-01, and "daily closes to
            # 2026-11-25" read as data past the end.
            ceiling = end
            if end.endswith("-01"):
                y_, m_ = int(end[:4]), int(end[5:7])
                ceiling = (_dt.date(y_ + (m_ == 12), m_ % 12 + 1, 1) - _dt.timedelta(days=1)).isoformat()
            later = [d for d in stated if d > ceiling] if end not in unit else []
            if later:
                checks.append(_check("answer_data_end", False,
                                     f"the answer says the data runs to {later[0]} ({unit.strip()[:160]}), but the last "
                                     f"observation is on {end}; state the last observed date"))
                break
    return checks


_SPORT_SETTING_CLAIMS = {
    "market_weight": re.compile(r"\bmarket[\s-]+weight\b\s*(?:(?:of|is|was|=|:)\s*)?(?P<value>\d+(?:\.\d+)?)", re.I),
    "xg_weight": re.compile(r"\bxg[\s-]*weight\b\s*(?:(?:of|is|was|=|:)\s*)?(?P<value>\d+(?:\.\d+)?)", re.I),
    "half_life_days": re.compile(r"\bhalf[\s-]+life(?:\s+days?)?\b\s*(?:(?:of|is|was|=|:)\s*)?(?P<value>\d+(?:\.\d+)?)", re.I),
    "prior_sd": re.compile(r"\bprior\s+(?:sd|standard deviation)\b\s*(?:(?:of|is|was|=|:)\s*)?(?P<value>\d+(?:\.\d+)?)", re.I),
}


def _latest_sports_settings(obs: list) -> dict | None:
    """The settings recorded by the newest successful season simulation, or None."""
    for h in reversed(obs):
        result = _ok_result(h, "simulate_season")
        if result is None:
            continue
        for payload in (h.get("full"), h.get("result"), result):
            if isinstance(payload, dict) and isinstance(payload.get("settings"), dict):
                return payload["settings"]
        return None
    return None


def _setting_number_matches(token: str, measured: Any) -> bool:
    value = _finite(measured)
    if value is None:
        return True
    try:
        stated = float(token)
    except (TypeError, ValueError):
        return False
    decimals = len(token.partition(".")[2]) if "." in token else 0
    return abs(stated - value) <= 0.5 * (10 ** -decimals) + 1e-9


def _sports_settings_match(text: str, obs: list) -> list[dict]:
    """A stated sports-model setting must round to the newest simulation's recorded setting."""
    settings = _latest_sports_settings(obs)
    if not text or settings is None:
        return []
    claims = []
    wrong = []
    for key, pattern in _SPORT_SETTING_CLAIMS.items():
        measured = settings.get(key)
        if _finite(measured) is None:
            continue
        for match in pattern.finditer(text):
            token = match.group("value")
            claims.append((key, token))
            if not _setting_number_matches(token, measured):
                wrong.append(f"{key} {token} (stored {measured:g})")
    if not claims:
        return []
    if wrong:
        return [_check("answer_sports_settings_match", False,
                       "the answer states season-model settings that differ from the newest simulate_season result: "
                       + "; ".join(wrong) + ". Replace each with the stored value.")]
    return [_check("answer_sports_settings_match", True,
                   "the numeric season-model settings stated in the answer match the newest simulate_season result")]


def fix_sports_settings(text: str, obs: list) -> str:
    """Replace wrong numeric sports settings with the values recorded by the newest season simulation."""
    settings = _latest_sports_settings(obs)
    if not text or settings is None:
        return text
    for key, pattern in _SPORT_SETTING_CLAIMS.items():
        measured = _finite(settings.get(key))
        if measured is None:
            continue

        def replace(match):
            token = match.group("value")
            return match.group(0) if _setting_number_matches(token, measured) else match.group(0)[:match.start("value") - match.start()] + f"{measured:g}"

        text = pattern.sub(replace, text)
    return text


def _pack_floor(obs) -> float | None:
    """The smallest value the newest pack's table gives a positive level series (the lowest q10 or point), or None.

    Panel round 20261212-140407 (GOLD): the answer listed a data gap, "India Q3 2026 jewellery demand in tonnes (only total
    India demand 162 t available)", and answer_total_withheld read it as the gold price's total over the horizon. A total over
    the horizon of a series whose every forecast value is at least F is itself at least F, so a sentence whose figures are all
    below F (162 against $3,612) states the total of something else."""
    for h in reversed(obs):
        res = _ok_result(h, "forecast_report")
        if not isinstance(res, dict):
            continue
        rows = (res.get("table") or {}).get("rows") if isinstance(res.get("table"), dict) else None
        vals = [r.get(k) for r in rows or [] if isinstance(r, dict) for k in ("q10", "point")]
        vals = [v for v in vals if isinstance(v, (int, float))]
        return min(vals) if vals and min(vals) > 0 else None
    return None


def _withheld_totals(obs) -> dict[str, str]:
    """Why the delivered pack (the newest forecast_report) withheld its headline total: {"": reason} for one series,
    {entity: reason} for a panel. Empty when the total stands or no pack was built."""
    for h in reversed(obs):
        res = _ok_result(h, "forecast_report")
        if not isinstance(res, dict):
            continue
        head = res.get("headline")
        if isinstance(head, dict):
            return {"": str(head["withheld"])} if head.get("withheld") else {}
        series = res.get("series")
        if isinstance(series, dict):
            return {str(n): str(ln["total_withheld"]) for n, ln in series.items()
                    if isinstance(ln, dict) and ln.get("total_withheld")}
        return {}
    return {}


def check_ledger_answer(answer, history, run_root) -> dict | None:
    """The answer and the newest saved ledger must take the same stance on negatives, outliers and gaps (A4-04). Live evidence
    (measured): retail rep3 ledger "keep negative values" against an answer that "clipped to 0"; WTI rep3 "no gaps filled"
    against a ledger of 109 gaps filled by interpolation. An entry marked superseded is left out, so a later correction counts.
    None when no ledger was saved or ``run_root`` is unknown."""
    ledgers = _saved_ledgers(history, run_root) if run_root is not None else []
    if not ledgers:
        return None
    decided = " . ".join(str(e.get("decision", "")) for e in ledgers[0]
                         if isinstance(e, dict) and not e.get("superseded") and not e.get("superseded_by"))
    ledger = grounding.treatment_stances(decided)
    said = grounding.treatment_stances(answer if isinstance(answer, str) else "")
    clashes = [(topic, l, a) for topic in sorted(set(ledger) & set(said)) for l in sorted(ledger[topic]) for a in sorted(said[topic])
               if (l, a) in grounding.OPPOSED_STANCES or (a, l) in grounding.OPPOSED_STANCES]
    if clashes:
        topic, l, a = clashes[0]
        return _check("ledger_answer_consistent", False,
                      f"the ledger decides {topic} as '{l}', but the answer says '{a}'; make the answer follow the ledger, or "
                      "record a superseding decision in the ledger first", "warn")
    if set(ledger) & set(said):
        return _check("ledger_answer_consistent", True,
                      "the answer's treatments of " + ", ".join(sorted(set(ledger) & set(said))) + " agree with the ledger", "warn")
    return None


def _level_summed(text: str, obs: list) -> dict | None:
    """An answer that states the pack's total over days or series for a level measure (a price, rate or concentration). Blocks.

    Live WTI rep9 (2026-11-23) gave "the 80% range for the 20-day total is $1,644-$1,987" of an oil price; Beijing reps 8 and 9
    gave a 14-day panel total of PM2.5 concentrations, 12,222 ug/m3. The figures are the pack's own, so the figure check passed."""
    if not measure_is_level(obs):
        return None
    res = next((r for h in reversed(obs) if isinstance(r := _ok_result(h, "forecast_report"), dict)), None)
    if not isinstance(res, dict):
        return None
    tr = res.get("panel_total") if res.get("n_series") else res.get("total_range_80")
    if not isinstance(tr, dict):
        return None
    figs = [tr.get("centre")] + [b.get(k) for b in tr.values() if isinstance(b, dict) for k in ("q10", "q90")]
    mr = measured_total_range(obs) if not res.get("n_series") else None
    if mr:
        figs += [mr.get(k) for k in ("q10", "q90", "centre")]
    figs = [f for f in figs if isinstance(f, (int, float)) and f]
    for s in grounding.sentences(text):
        if not re.search(r"\btotal\b|\bsum\b|\bsummed\b|\bcumulative\b", s, re.I):
            continue                     # a year or an outside figure near the total is not a claim of one
        vals = grounding._sentence_values(s)
        if any(abs(v - f) <= 0.01 * abs(f) for v in vals for f in figs):
            return _check("answer_level_not_summed", False,
                          f"the measure is a level (a price, rate or concentration), so its sum over days or series means "
                          f"nothing, but the answer states one ({s[:160]}); give the average over the horizon and each "
                          "series' or day's own values instead")
    return None


HEALTH_WORDS = ("flat_expected", "flat_unexpected", "check")
HEALTH_TOKEN = re.compile(r"\b(flat[_ ]expected|flat[_ ]unexpected)\b|\b(check)\b(?= verdict| health)", re.I)


def _series_health_named(text: str, obs: list) -> dict | None:
    """A sentence that gives one panel series a health verdict the pack did not give it. Blocks.

    Live Beijing rep9 (measured, 2026-11-23): "Two stations (Nongzhanguan, Huairou) received a flat_expected verdict" while the
    pack, and the answer's own table, gave Huairou "ok". Only a sentence with one non-ok verdict and no "ok" in it is read, so a
    sentence contrasting two verdicts is left alone."""
    pack = next(((h, r) for h in reversed(obs) if isinstance(r := _ok_result(h, "forecast_report"), dict) and r.get("n_series")),
                None)
    if pack is None:
        return None
    h, res = pack
    full = h.get("full") if isinstance(h.get("full"), dict) else {}
    fs = (full.get("forecast") or {}).get("series") if isinstance(full.get("forecast"), dict) else None
    health = ({str(n): (fc.get("health") or {}).get("verdict") for n, fc in fs.items() if isinstance(fc, dict)}
              if isinstance(fs, dict) and fs else
              {str(n): ln.get("health") for n, ln in (res.get("series") or {}).items() if isinstance(ln, dict)})
    if not health:
        return None
    for s in grounding.sentences(text):
        if s.lstrip().startswith("|"):
            continue                                   # a table row states its own series' cell
        tokens = {m.group(0).lower().replace(" ", "_") for m in HEALTH_TOKEN.finditer(s)}
        if len(tokens) != 1 or re.search(r"\bok\b", s, re.I):
            continue
        said = tokens.pop()
        wrong = [n for n in health if re.search(rf"\b{re.escape(n)}\b", s) and health[n] != said]
        if wrong:
            return _check("answer_series_health_matches", False,
                          f"the answer gives {', '.join(wrong[:4])} the health verdict {said} ({s[:160]}), but the pack gave "
                          + "; ".join(f"{n}: {health[n]}" for n in wrong[:4]) + ". State each series' verdict as the pack gives it")
    return None


_SCORE_WORDS = {"rps": re.compile(r"\bRPS\b|ranked probability score", re.I), "brier": re.compile(r"\bBrier\b", re.I)}
_SCORE_TOKEN = re.compile(r"(?<![\d.])0?\.\d{2,}(?!\d|\.\d|%)")
# A sign written against a figure: a score is never signed, so "-0.060" or "+0.012" is a difference or a bound of one
# (round 20261220-014420 EPL). A hyphen after a digit is a range, not a sign.
_SIGNED = re.compile(r"(?<![\d.])[-+\u2212]$")
_SCORE_PRINTED = re.compile(r"\b(rps|brier)\w*['\"]?\s*[:=]?\s*(0?\.\d+)", re.I)


def _stored_scores(obs: list) -> dict[str, list[float]]:
    """Every RPS and Brier value the mission's tools stored: a value under a key that names the score, at any depth, and a
    score printed in an analysis cell's output ("rps: 0.2153")."""
    found: dict[str, list[float]] = {"rps": [], "brier": []}

    def walk(node: Any, key: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, str(k))
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, (int, float)) and not isinstance(node, bool):
            for name in found:
                if name in key.lower():
                    found[name].append(float(node))
        elif isinstance(node, str) and len(node) < 200_000:
            for m in _SCORE_PRINTED.finditer(node):
                found[m.group(1).lower()].append(float(m.group(2)))

    for h in with_delegated(obs):
        if isinstance(h, dict) and h.get("kind") == "tool" and not h.get("error"):
            walk(h.get("full"))
            walk(h.get("result"))
    return found


_R_SQUARED = re.compile(r"(?:\br\s?\u00b2|\br\s?\^\s?2|\br2\b|\br-squared|\bcorrelation|\bcorr\.?)\s*(?:of\s+|=\s*|:\s*)?$", re.I)
_READING = re.compile(r"\b(?:reading|reads|read at|readings?\s+of|index(?:\s+level)?|level)\s*(?:of\s+|at\s+|=\s*|:\s*)?"
                      r"[-\u2013\u2212]?\s*$", re.I)
_PROB_CLAUSE = re.compile(r"\b(?:probabilit\w*|chance|odds|weight\w*|likelihood|share)\b", re.I)


def _scores_match(text: str, obs: list) -> list[dict]:
    """Blocks an RPS or Brier score in the answer that none of the mission's tools stored.

    Round 20261209-072935 (EPL aa7026ea): "the model with history and market weights beat equal weights on RPS at every cut
    (e.g. after MD 19: 0.196 vs 0.203)". No call stored either figure: the backtest's scores were Dixon-Coles 0.2153 and equal
    0.2282 over all matches, with no per-matchday score. 0.203 passed the figure check only because a team's defence_sd was
    0.2034. A score is read against the scores of its own name, not against any number in the evidence.
    Logic: each sentence that names RPS or Brier; its decimals between 0.05 and 1 must each be a stored value of that score at
    the written rounding. A score with no stored values is not judged here."""
    if not text or not any(w.search(text) for w in _SCORE_WORDS.values()):
        return []
    stored = _stored_scores(obs)
    # "(e.g. after MD 19: 0.196 vs 0.203)": the dots of "e.g." would end the sentence before its figures.
    text = re.sub(r"\b(e\.g|i\.e)\.", lambda m: m.group(1).replace(".", ""), text)
    for unit in grounding.sentences(text):
        names = [n for n, w in _SCORE_WORDS.items() if w.search(unit)]
        values = [v for n in names for v in stored[n]]
        if not names or not values:
            continue
        for m in _SCORE_TOKEN.finditer(unit):
            token = m.group(0)
            x = float(token)
            if not 0.05 <= x <= 1 or any(_matches_value(token, v) for v in values) or _SIGNED.search(unit[:m.start()]):
                continue
            # Audit 2026-12-09 (E7): "Brier skill 0.12; the recession probability is 0.117" read 0.117 as a score. A decimal
            # whose own clause says probability, chance, weight or odds, and names no score, is not a score.
            clause = re.split(r"[;,()]|\band\b", unit[:m.start()])[-1]
            if _PROB_CLAUSE.search(clause) and not any(w.search(clause) for w in _SCORE_WORDS.values()):
                continue
            # Round 20261210-141958 (EPL bae7aab4): a driver-map row "r² 0.62 at 10 matches predicting final 28 ... RPS" read
            # the r² as an RPS score. A decimal introduced as an r-squared or a correlation is that statistic.
            if _R_SQUARED.search(unit[max(0, m.start() - 24):m.start()]):
                continue
            # Round 20261213-035815 (SPX): "based on NFCI reading –0.422 with positive Brier skill" read the index reading,
            # written with an en dash, as a Brier score. A decimal introduced as a reading or an index level is that reading.
            if _READING.search(unit[max(0, m.start() - 30):m.start()]):
                continue
            # Round 20261211-054157 (SPX): "11.4% probability (model, NFCI reading -0.422, Brier skill +0.109)" read the NFCI
            # reading as a Brier score because "Brier" came later in the sentence. A score follows its name, or is named after
            # it within the same clause ("scored 0.196 on RPS"); a decimal with its score's name only after a comma, a
            # semicolon or a bracket belongs to something else.
            before = unit[:m.start()]
            after = re.split(r"[;,()]", unit[m.end():], maxsplit=1)[0]
            if not any(w.search(before) or w.search(after) for w in _SCORE_WORDS.values()):
                continue
            shown = ", ".join(f"{v:.3f}" for v in sorted(set(round(v, 3) for v in values))[:10])
            return [_check("answer_scores_match", False,
                           f"the answer gives {token} as a {'/'.join(n.upper() if n == 'rps' else n.title() for n in names)} "
                           f"score ({unit.strip()[:160]}), but no call in this mission stored that score; the stored scores are "
                           f"{shown}. Give a stored score, or leave the figure out")]
    return []


MAE_WORD = re.compile(r"\bMAE\b", re.I)


def _metric_named(text: str, obs: list) -> dict | None:
    """Scores called MAE when the backtests scored MASE. Blocks unless an analysis step printed an MAE of its own.

    Live electricity rep12 (measured, 2026-11-23): the answer's table headed "Overall MAE" listed panel_backtest's MASE scores
    (1.47 and so on). MAE is in the data's own units; MASE is scaled by the series' typical step change, so the two are not
    interchangeable and a reader would misjudge the error by orders of magnitude."""
    if not MAE_WORD.search(text):
        return None
    scored = any(isinstance(_ok_result(h, t), dict) for h in with_delegated(obs) for t in ("backtest_series", "panel_backtest"))
    if not scored:
        return None
    own = any(MAE_WORD.search(json.dumps(h.get("result"), default=str)) for h in with_delegated(obs)
              if isinstance(h, dict) and h.get("tool") == "sandbox_python")
    if own:
        return None
    return _check("answer_metric_named", False,
                  "the answer calls the scores MAE, but the backtests scored MASE (mean absolute scaled error: the error divided "
                  "by the series' typical step change, 1 meaning as good as the naive rule); name the metric MASE")


AVERAGE_GOAL = re.compile(r"\baverage\b|\bmean\b", re.I)


def _average_range(text: str, obs: list, goal: str) -> dict | None:
    """A goal that asks for the average over the horizon gets the average's own 80% range in the answer: the per-step average
    of the measured total range. Blocks when the answer gives neither edge of it.

    Live wti_budget rep3 (measured, 2026-11-23), "what will crude cost on average next month": the answer gave the average,
    $90.76, with "80% range: $77-$110 by month-end", one day's band; the measured range of the month's average was 78.86 to
    102.65 and appeared only in the computed paragraph below."""
    if not AVERAGE_GOAL.search(goal or ""):
        return None
    mr = measured_total_range(obs)
    if not mr or not all(isinstance(mr.get(k), (int, float)) for k in ("mean", "mean_q10", "mean_q90")):
        return None
    vals = grounding._sentence_values(text)
    has = lambda t: any(abs(v - t) <= 0.01 * abs(t) for v in vals)
    if has(mr["mean_q10"]) and has(mr["mean_q90"]):
        return _check("answer_average_range", True, "the answer gives the measured 80% range of the average")
    return _check("answer_average_range", False,
                  f"the goal asks for an average over the horizon; the measured 80% range of that average is "
                  f"{mr['mean_q10']:,.2f} to {mr['mean_q90']:,.2f} around {mr['mean']:,.2f}. Give that range for the average; "
                  "one step's band is wider and answers a different question")


def _misnamed_bound(text: str, obs: list) -> dict | None:
    """A bound of the horizon total (or the panel total) stated as the range without saying what it assumes. Blocks.

    Live retail_biz rep7 (measured, 2026-11-23) opened with "an 80% range of £1,257,168 to £2,610,558", the bound if every day
    misses the same way at once, while the measured range appended below it read 1,358,450 to 2,142,805; the run passed as
    verified. Electricity rep10 called the sum of the clients' bounds "the likely range" and said it assumed independence."""
    pack = next((r for h in reversed(obs) if isinstance(r := _ok_result(h, "forecast_report"), dict)), None)
    if pack is None:
        return None
    if pack.get("n_series"):
        tr, keys, what = pack.get("panel_total"), ("if_entities_miss_together", "if_entities_miss_independently"), "series"
    else:
        tr, keys, what = pack.get("total_range_80"), ("if_days_miss_together", "if_days_miss_independently"), "days"
    if not isinstance(tr, dict):
        return None
    measured = measured_total_range(obs) if not pack.get("n_series") else None
    # Both bounds, each with its assumption, in the words the answer must use. Live Beijing 97ab893f (2026-11-23): the rewrite
    # was told only "give both bounds", kept the wide bound under "if stations vary independently", and was blocked twice.
    words = (f"if every one of the {what} misses the same way at once", f"if the {what} miss independently")
    both = "; ".join(f"{w}: {b['q10']:,.0f} to {b['q90']:,.0f}" for w, k in zip(words, keys)
                     if isinstance(b := tr.get(k), dict) and all(isinstance(b.get(x), (int, float)) for x in ("q10", "q90")))
    ranges = {k: (v["q10"], v["q90"]) for k in keys
              if isinstance(v := tr.get(k), dict) and all(isinstance(v.get(x), (int, float)) for x in ("q10", "q90"))}
    if measured and all(isinstance(measured.get(x), (int, float)) for x in ("q10", "q90")):
        ranges["measured"] = (measured["q10"], measured["q90"])
    for key, together in zip(keys, (True, False)):
        b = tr.get(key)
        if not isinstance(b, dict) or not all(isinstance(b.get(k), (int, float)) for k in ("q10", "q90")):
            continue
        others = tuple(r for k, r in ranges.items() if k != key)
        s = grounding.bound_misnamed(text, b["q10"], b["q90"], together, others)
        if s:
            assumes = f"every one of the {what} misses the same way at once" if together else f"the {what} miss independently"
            fix = (f"; the measured 80% range is {measured['q10']:,.0f} to {measured['q90']:,.0f}: give that as the range"
                   if measured else f"; give both bounds, each with its own assumption: {both}")
            return _check("answer_total_range_named", False,
                          f"the answer gives {b['q10']:,.0f} to {b['q90']:,.0f} as the total's range ({s[:160]}), but that is the "
                          f"bound if {assumes}{fix}")
    return None


# The pooled blend is one equal-weight blend of the pooled model and TimesFM, the same for every client. A per-client blend
# (TimesFM with each client's best simple rule) is another method. Live electricity rep13 (2026-11-23) wrote the pooled blend
# as "TimesFM combined with the best simple rule per client", which sends the reader to the wrong method.
PER_CLIENT_BLEND = re.compile(
    r"\bblend\b[^.\n|]{0,90}?\bper[- ](?:client|series|entity|station|sku)s?\b"
    r"|\bper[- ](?:client|series|entity|station|sku)s?\b[^.\n|]{0,30}?\bblend\b", re.I)


def _blend_misdescribed(text: str, obs: list) -> dict | None:
    """A block when the panel's centre is the pooled blend and the answer calls it a per-client blend. None otherwise."""
    found = next(((h, r) for h in reversed(obs) if isinstance(r := _ok_result(h, "forecast_report"), dict) and r.get("n_series")),
                 None)
    if found is None or set(_panel_rules(*found)) != {"global_blend"}:
        return None
    m = PER_CLIENT_BLEND.search(text)
    if m is None:
        return None
    return _check("answer_blend_described_right", False,
                  f"the panel's centre is the equal-weight blend of the pooled model and TimesFM, the same for every client, but "
                  f"the answer describes it as a per-client blend ({m.group()[:160]}); describe it as that blend")


_NAMED_IMAGE = re.compile(r"(?<![\w./:-])((?:[\w-]+/)*[\w.-]+\.(?:png|svg|jpe?g|gif|webp))(?![\w-])", re.I)


def _made_files(history) -> set[str]:
    """Lower-case base names of every file a tool call in this mission (or a sub-agent's) listed as written."""
    names: set[str] = set()
    for h in with_delegated(history):
        if not (isinstance(h, dict) and h.get("kind") == "tool") or h.get("error"):
            continue
        # The stored full result as well as the planner's view: round 20261129-232627 (EPL) cut simulate_season's file
        # list from the view to fit the named clubs, and the check said league_forecast.png was never made.
        for res in (h.get("result"), h.get("full")):
            if not isinstance(res, dict):
                continue
            for o in [*(res.get("outputs") or []), *(res.get("files") or [])]:
                path = o.split(" (")[0] if isinstance(o, str) else o.get("path") if isinstance(o, dict) else None
                if isinstance(path, str) and path:
                    names.add(Path(path).name.lower())
    return names


def check_answer_files(answer, history) -> dict | None:
    """An image the answer names must be a file a run made, so the person sees it.

    Live NVDA diagram (2026-11-25): three sandbox_python cells failed with a SyntaxError and wrote nothing, and the answer
    said "The diagram has been created and saved as nvda_forecast_pipeline_diagram.png". Nothing was shown. Web addresses are
    not read as file names. None when the answer names no image."""
    text = answer if isinstance(answer, str) else ""
    named = list(dict.fromkeys(Path(m.group(1)).name for m in _NAMED_IMAGE.finditer(text)))
    if not named:
        return None
    made = _made_files(history)
    missing = [n for n in named if n.lower() not in made]
    if not missing:
        return _check("answer_file_exists", True, "every image the answer names is a file a run made")
    return _check("answer_file_exists", False,
                  f"the answer names {', '.join(missing[:4])}, but no run made that file (no tool result lists it). Make "
                  "it in sandbox_python and save it under out/, or take the file name out and say the image was not made")


_LABELLING = re.compile(r"\b(?:label+ed|labell?ing|kept (?:apart|separate)|separate from)\b", re.I)


# Round 20261204-073847 (EPL): "simulation already blends market prices that reflect this uncertainty" is the season simulator taking
# real market prices as an input; "simulation ... prices" read as invented prices. A simulation that blends, uses, weights or starts
# from prices is the model acting on its inputs, not a series made up in place of the real one.
_SIM_ACTS = re.compile(r"\bsimulations?\s+(?:\w+\s+)?(?:blends?|uses?|used|takes?|combines?|weights?|draws? on|anchors?|starts? from|"
                       r"reads?|incorporates?|is built on|are built on|rests? on)\b", re.I)
# Round 20261211-162152 (EPL f860191a): "`out/series.json` — per-club simulation series (points, position, probabilities over
# time)" lists a file the season simulator wrote; a file-list line describing a simulation's own output claims no invented data.
_SIM_OUTPUT_FILE = re.compile(r"`?\bout/[\w./-]+`?\s*(?:[—–:-]|\()[^.\n]{0,40}\bsimulat", re.I)
# Round 20261213-121020 (EPL): "Arsenal +4.2 goals vs xG ... (simulation xG table, 140 matches to 31 Oct 2026) | ... | Researched
# (simulation data)" labels the xG the season simulator read from the 140 played matches; a simulation figure counted over played
# matches is the simulator's observed input, not a series made up in place of the real one.
_SIM_PLAYED_INPUT = re.compile(r"\bsimulat\w*\b[^|\n]{0,40}?\b\d{1,4}\s+(?:played\s+)?(?:matches|games|fixtures)\b", re.I)
_REAL_SOURCE_USE = re.compile(r"\b(?:uses?|used|from|taken from|drawn from|sourced from)\b[^.;\n]{0,80}\b[\w-]+\.(?:co\.uk|com|org|gov|net|edu)\b", re.I)


def check_answer_real_series(answer, goal: str = "") -> dict | None:
    """The answer may not say it used approximate or synthetic data in place of a requested real series.

    Motivation vs Logic
    Motivation (task 2, 2026-11-26): a planner that cannot find the real series can fall back on invented numbers and still write
    "completed". The person asked for NVDA prices; a forecast of simulated prices is not the answer to that question.
    Logic: a sentence that offers invented, simulated or approximate data (questions.invented_data_phrase) blocks the finish. A
    sentence that negates it is not a claim of use. A goal that itself asks for a synthetic or simulated series (a twin, a test)
    is left alone, because then the synthetic data is the test the person asked for. None when the answer makes no such claim.
    """
    if SYNTHETIC_GOAL.search(goal or ""):
        return None
    # Round 20261201-233308 (EPL): "simulated figures are labelled as such" blocked an answer that kept the played results
    # apart from the season simulation. A sentence about how simulated figures are labelled or kept apart claims no use of them.
    # Round 20261202-095821 (EPL): "The simulation history uses earlier Premier League seasons from football-data.co.uk" names the
    # real public files the simulator's history comes from; "simulation history" there is the model's input, not made-up data.
    kept = "\n".join(u for u in re.split(r"(?<=[.!?;])\s+|\n+", answer if isinstance(answer, str) else "")
                     if not _LABELLING.search(u) and not _REAL_SOURCE_USE.search(u) and not _SIM_ACTS.search(u)
                     and not _SIM_OUTPUT_FILE.search(u) and not _SIM_PLAYED_INPUT.search(u))
    made_up = made_up_data_phrase(kept)
    phrase = made_up or invented_data_phrase(kept)
    if phrase is None:
        return None
    return _check("answer_real_series", False,
                  f"the answer says it used {phrase!r}, which stands in for a real series the person asked for. Do not "
                  "present invented or approximate data as the series: find the real series in public sources, or state that "
                  "it could not be found and finish as partial", "block" if made_up else "note")


# Same-point figures: an answer that states two different centre figures for one month. The tolerance is the owner's
# (2026-12-19): figures within 0.5 percent of each other are not a disagreement.
SAME_POINT_TOLERANCE = 0.005
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December"]
_MONTH_YEAR_RE = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December|"
                            r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?\s+((?:19|20)\d{2})\b", re.IGNORECASE)
_CENTRE_WORD_RE = re.compile(r"\b(centre|centres|centred|center|centers|centered|median|point forecast)\b", re.IGNORECASE)
_FIGURE_RE = re.compile(r"(?<![\w.,\-\u2013])\$?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w%]|\.\d|,\d|\s*%|\s*[\-\u2013]\s*\d)")


def _month_name(token: str) -> str:
    return next(m for m in _MONTHS if m.lower().startswith(token.lower()[:3]))


def same_point_disagreements(text: str) -> list[dict]:
    """The months an answer gives two different centre figures for, each with its distinct values. A centre figure is the first
    number after a centre word in the same sentence; the month it belongs to is the month-year nearest that number. Sentences
    with no centre word, no month or no number give nothing. Two figures agree when they are within SAME_POINT_TOLERANCE."""
    by_month: dict[str, list[float]] = {}
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        if "|" in sentence or "`" in sentence:
            continue  # table rows and code-formatted paths are not prose claims
        months = [(m.start(), m.end(), f"{_month_name(m.group(1))} {m.group(2)}") for m in _MONTH_YEAR_RE.finditer(sentence)]
        if not months:
            continue
        masked = list(sentence)
        for s, e, _ in months:
            for i in range(s, e):
                masked[i] = " "
        masked_text = "".join(masked)
        for cw in _CENTRE_WORD_RE.finditer(masked_text):
            fig = _FIGURE_RE.search(masked_text, cw.end(), min(len(masked_text), cw.end() + 80))
            if fig is None:
                continue
            value = float(fig.group(1).replace(",", ""))
            referent = min(months, key=lambda mo: min(abs(mo[0] - fig.start()), abs(mo[1] - fig.start())))[2]
            values = by_month.setdefault(referent, [])
            if not any(abs(value - v) <= SAME_POINT_TOLERANCE * max(abs(value), abs(v)) for v in values):
                values.append(value)
    out = []
    for referent, values in by_month.items():
        if len(values) > 1:
            out.append({"referent": referent, "values": sorted(values)})
    return out


# Backtest coverage of a band, paired only within one horizon. A figure is a coverage only in a sentence that names a backtest
# or coverage and a band; its referent is the horizon the sentence names. Figures with no horizon are not paired.
_COVERAGE_FIGURE_RE = re.compile(r"(?:(?<![\w.])(\d{1,2}(?:\.\d+)?)\s?%\s+(?:of\s+(?:outcomes|actuals|steps|windows)|coverage))"
                                 r"|(?:\b(?:held|covered|captured|contained|covers)\s+(\d{1,2}(?:\.\d+)?)\s?%)"
                                 r"|(?:\bcoverage\s+(?:was\s+|is\s+|of\s+|at\s+)?(\d{1,2}(?:\.\d+)?)\s?%)", re.IGNORECASE)
_HORIZON_RE = re.compile(r"\b(\d{1,3})[- ](?:steps?|months?|periods?)\b|\bhorizon\s+(\d{1,3})\b", re.IGNORECASE)
_BAND_WORD_RE = re.compile(r"\b(band|range|interval|80\s?%|10\s?[-\u2013]\s?90)", re.IGNORECASE)


def coverage_disagreements(text: str) -> list[dict]:
    """Backtest coverage figures that one horizon is stated with two different values for. Same tolerance as the centre figures."""
    by_horizon: dict[str, list[float]] = {}
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        if "|" in sentence or "`" in sentence:
            continue
        if not re.search(r"\bbacktests?\b", sentence, re.IGNORECASE):
            continue
        if not (re.search(r"\bcoverage\b", sentence, re.IGNORECASE) or _BAND_WORD_RE.search(sentence)):
            continue
        hz = _HORIZON_RE.search(sentence)
        figures = list(_COVERAGE_FIGURE_RE.finditer(sentence))
        if hz is None or len(figures) != 1:
            continue  # a sentence with several figures lists models or series, not one figure stated twice
        horizon = hz.group(1) or hz.group(2)
        for m in figures:
            raw = m.group(1) or m.group(2) or m.group(3)
            if raw is None:
                continue
            v = float(raw)
            values = by_horizon.setdefault(horizon, [])
            if not any(abs(v - w) <= SAME_POINT_TOLERANCE * max(abs(v), abs(w)) for w in values):
                values.append(v)
    return [{"referent": f"{h} steps", "values": sorted(vs)} for h, vs in by_horizon.items() if len(vs) > 1]


# Probabilities of a named event stated twice in one answer. The event is the words just before the probability (up to four
# non-filler words). Only a sentence with exactly one probability is paired, so a list of scenarios is not read as one event.
_PROB_BEFORE_RE = re.compile(r"(?<![\w.])(\d{1,2}(?:\.\d+)?)\s?%\s+probability\b", re.IGNORECASE)
_PROB_AFTER_RE = re.compile(r"\bprobability\s+(?:of\s+|is\s+|was\s+|at\s+|=\s*|:\s*)?(\d{1,2}(?:\.\d+)?)\s?%", re.IGNORECASE)
_PROB_FILLER = {"a", "an", "the", "of", "that", "is", "has", "have", "had", "for", "at", "on", "in", "by", "and", "with", "to",
                "be", "was", "carries", "carry", "stated", "its", "their", "this", "that's", "as", "it"}


def _event_before(sentence: str, pos: int) -> str:
    words = re.findall(r"[A-Za-z][A-Za-z\-]*", sentence[:pos])
    keep: list[str] = []
    for w in reversed(words):
        if w.lower() in _PROB_FILLER:
            if keep:
                break
            continue
        keep.append(w.lower())
        if len(keep) == 4:
            break
    return " ".join(reversed(keep))


def probability_disagreements(text: str) -> list[dict]:
    """Probabilities of one named event that an answer states with two different values. A sentence with several probabilities
    lists events, so it is not paired. Same tolerance as the centre figures."""
    by_event: dict[str, list[float]] = {}
    mentions: dict[str, int] = {}
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        if "|" in sentence or "`" in sentence:
            continue
        figures = [(m, float(m.group(1))) for m in _PROB_BEFORE_RE.finditer(sentence)]
        figures += [(m, float(m.group(1))) for m in _PROB_AFTER_RE.finditer(sentence)]
        if len(figures) != 1:
            continue
        m, v = figures[0]
        event = _event_before(sentence, m.start())
        if not event:
            continue
        mentions[event] = mentions.get(event, 0) + 1
        values = by_event.setdefault(event, [])
        if not any(abs(v - w) <= SAME_POINT_TOLERANCE * max(abs(v), abs(w)) for w in values):
            values.append(v)
    # An event named in more than two sentences is a template for a list of items, not one event stated twice.
    return [{"referent": e, "values": sorted(vs)} for e, vs in by_event.items()
            if len(vs) > 1 and mentions[e] <= 2]


def check_answer(answer, history, *, run_root=None, goal: str = "") -> list[dict]:
    """Checks on what the written answer says against the stored output. A check is returned only for a claim the answer
    makes, so an answer with no such claim adds nothing.

    Motivation (audit round 3, A6-09): the answer is written by a model and the figures in it are matched, but its plain
    claims were not. Live retail rep4 said "weekly (7-day) confirmed" with a health period of 5; live WTI said "naive is the
    appropriate benchmark" with a backtest that ranked mean_last_season ahead. Those two reach the person, so they block.
    Logic: the claims are read by grounding.py. A cycle must equal the measured health period, and a named best rule must be
    the backtest's best or within RULE_TOLERANCE of it. A level-shift count and a cause with no citation are warnings.
    """
    text = answer if isinstance(answer, str) else ""
    obs = [h for h in with_pack(history) if isinstance(h, dict)]
    checks: list[dict] = []

    probability = probability_disagreements(text)
    if probability:
        worst = probability[0]
        checks.append(_check("answer_probability_figures_agree", False,
                             f"the answer gives the probability of {worst['referent']} as "
                             f"{' and '.join(f'{v:g}%' for v in worst['values'])}; state one figure for that event",
                             severity="warn"))

    coverage = coverage_disagreements(text)
    if coverage:
        worst = coverage[0]
        checks.append(_check("answer_coverage_figures_agree", False,
                             f"the answer states different backtest coverage figures for {worst['referent']} "
                             f"({' and '.join(f'{v:g}%' for v in worst['values'])}); state one figure for that horizon",
                             severity="warn"))

    same = same_point_disagreements(text)
    if same:
        worst = same[0]
        figures = " and ".join(f"{v:,.0f}" if float(v).is_integer() else f"{v:,}" for v in worst["values"])
        checks.append(_check("answer_same_point_figures", False,
                             f"the answer gives different centre figures for {worst['referent']} ({figures}); state one "
                             "figure for that month, or say why the two differ", severity="warn"))

    periods = grounding.claimed_periods(text)
    if periods:
        stored = {p for h in obs if (rec := _forecast_record(h)) is not None and (p := _health_period(rec)) is not None}
        if stored:
            # A long cycle is read within 1 percent: "365 days" against a measured 364 is the same annual cycle (CO2 live).
            wrong = [(n, s) for n, s in periods if not any(abs(n - p) <= p // 100 for p in stored)]
            if wrong:
                n, s = wrong[0]
                # Live (retail business user, 2026-11-23): the rewrite was asked to "state the measured period" and kept the
                # backtest's 3 steps. Name the number to write, and why the other figure is not the cycle.
                measured = " or ".join(f"{p} steps" for p in sorted(stored))
                checks.append(_check("answer_cycle_matches_health", False,
                                     f"the answer states a cycle of {n} steps ({s[:160]}), but the health record measured "
                                     f"{measured}; write {measured} as the cycle, and do not use the backtest's season check "
                                     f"for it"))
            else:
                checks.append(_check("answer_cycle_matches_health", True,
                                     "every cycle the answer states is the period the health record measured"))

    checks.extend(_annual_word(text, obs))
    checks.extend(_team_probabilities(text, obs))
    checks.extend(_scores_match(text, obs))
    checks.extend(_sports_settings_match(text, obs))
    checks.extend(_market_quotes(text, obs))
    checks.extend(_delivered_band_coverage_claims(text, obs))
    applied = grounding.unapplied_treatments(text, obs)
    if applied:
        checks.append(_check("answer_treatment_applied", False,
                             f"the answer says outliers were treated ({applied[0][:150]}), but no analysis code or forecast call "
                             "applied that treatment (control_lab only tests it); say the outliers were kept, or apply it"))

    forecast_claims = grounding.claimed_forecast_results(text)
    if forecast_claims and not _forecast_on_record(obs):
        checks.append(_check(
            "answer_forecast_stored", False,
            "the answer states a forecast result, but no forecast tool result is stored "
            f"({forecast_claims[0][:160]}); run the forecast, or take the result out"))
    band_status = _sports_band_expansion_status(obs)
    if band_status is not None and band_status["required"]:
        checks.append(_check("sports_band_expansion_applied", band_status["applied"], band_status["detail"]))
    claims = grounding.claimed_best_baselines(text)
    bt = _newest_backtest(obs)
    models = bt["models"] if bt is not None else {}
    best = bt.get("best_baseline") if bt is not None else None
    bm = _finite(models[best].get("mase")) if isinstance(best, str) and isinstance(models.get(best), dict) else None
    if claims and bm is None:
        # Audit round 6l: with no backtest, or a backtest that names no usable best baseline, nothing verifies the claim,
        # so it must not pass. The check blocks and asks for the backtest's best rule, or for the claim to be dropped.
        name, sentence = claims[0]
        why = "no backtest is stored" if bt is None else "the stored backtest records no usable best baseline"
        checks.append(_check("answer_benchmark_matches", False,
                             f"the answer calls {name} the best benchmark, but {why}, so the claim is not verified "
                             f"({sentence[:160]}); run the backtest and name the rule it ranks best, or drop the claim"))
    elif claims:
        # Audit round 6m: a rule the backtest never ranked (no MASE for it) cannot be verified as the best benchmark, so it blocks.
        # Before, its MASE read as None and the claim passed as "the one the backtest ranked best".
        unranked = [(n, s) for n, s in claims
                    if not isinstance(models.get(n), dict) or _finite(models[n].get("mase")) is None]
        wrong_rules = []
        for name, sentence in claims:
            nm = _finite(models[name].get("mase")) if isinstance(models.get(name), dict) else None
            if name != best and nm is not None and bm is not None and nm > bm * (1 + RULE_TOLERANCE):
                wrong_rules.append((name, nm, sentence))
        if unranked:
            name, sentence = unranked[0]
            checks.append(_check("answer_benchmark_matches", False,
                                 f"the answer calls {name} the best benchmark, but the stored backtest does not rank {name} "
                                 f"(no MASE for it), so the claim is not verified ({sentence[:160]}); name the rule the backtest "
                                 f"ranks best ({best}), or drop the claim"))
        elif wrong_rules:
            name, nm, sentence = wrong_rules[0]
            checks.append(_check("answer_benchmark_matches", False,
                                 f"the answer calls {name} the best benchmark (MASE {nm:.3f}), but the backtest ranked {best} "
                                 f"best (MASE {bm:.3f}) ({sentence[:160]}); name {best}, or say why it was not used"))
        else:
            checks.append(_check("answer_benchmark_matches", True,
                                 "the benchmark the answer names is the one the backtest ranked best, or within tolerance of it"))

    counts = grounding.claimed_shift_counts(text)
    stored_counts = _scan_shift_counts(obs, run_root) if counts else None
    if counts and stored_counts is not None:
        allowed = set(stored_counts) | {sum(stored_counts)}
        wrong_counts = [(n, s) for n, s in counts if n not in allowed]
        if wrong_counts:
            n, s = wrong_counts[0]
            # Round 9 audit (GISTEMP "7 level shifts" against 4, SPX "one level shift" against 5): a warning did not stop
            # either answer. One series has one count, so a different number is wrong and blocks; a panel stays a warning.
            checks.append(_check("answer_shift_count_matches", False,
                                 f"the answer counts {n} level shifts ({s[:160]}), but the saved scan reports "
                                 f"{', '.join(str(c) for c in stored_counts)}; state the scan's count",
                                 "block" if len(stored_counts) == 1 else "warn"))
        else:
            checks.append(_check("answer_shift_count_matches", True,
                                 "the level-shift count the answer states is the scan's count", "warn"))

    checks.extend(_scan_contradictions(text, obs, run_root))
    checks.extend(_latest_and_end(text, obs))
    checks.extend(_named_measures(text, obs, run_root))

    # Blocks since panel round 11: as a warning, causes from memory (COVID, recessions, "Pacific regime shift") reached
    # four answers the audit marked not clean. The composer rewrite removes the cause or cites the passage that gives it.
    causes = grounding.uncited_causes(text)
    if causes:
        checks.append(_check("answer_causes_cited", False,
                             f"the answer attributes a shift to a cause with no research source id or test ({causes[0][:160]}); "
                             "cite the S-id of a research passage or the control_lab test, or say the shift is unexplained"))

    reconciled = check_ledger_answer(text, obs, run_root)
    if reconciled is not None:
        checks.append(reconciled)

    if (bound := _misnamed_bound(text, obs)) is not None:
        checks.append(bound)
    if (avg := _average_range(text, obs, goal)) is not None:
        checks.append(avg)
    if (metric := _metric_named(text, obs)) is not None:
        checks.append(metric)
    if (health := _series_health_named(text, obs)) is not None:
        checks.append(health)
    if (summed := _level_summed(text, obs)) is not None:
        checks.append(summed)

    withheld = _withheld_totals(obs)
    if withheld:
        named = [n for n in withheld if n]               # panel entities; a single series is keyed ""
        totals = [s for s in grounding.claimed_totals(text) if not named or any(n.lower() in s.lower() for n in named)]
        if not named and (floor := _pack_floor(obs)):
            totals = [s for s in totals if any(abs(v) >= floor for v in grounding._sentence_values(s))]
        why = "; ".join(f"{n}: {r}" if n else r for n, r in list(withheld.items())[:2])
        if totals:
            checks.append(_check("answer_total_withheld", False,
                                 f"the pack withheld the total ({why[:200]}), but the answer states one ({totals[0][:160]}); "
                                 "give the reason first and quote the daily table or the range, not a total"))
        elif not grounding.explains_withheld(text):
            checks.append(_check("answer_total_withheld", False,
                                 f"the pack withheld the total ({why[:200]}); the answer does not say so. State the reason", "warn"))
        else:
            checks.append(_check("answer_total_withheld", True, "the answer gives no total the pack withheld, and says why"))

    # Audit 2026-12-09 (A2/A3): a figure in a clause that names its source (Kalshi, futures, a tool) must be one that source's
    # results print. Measured first as a warning; on the audit's four answers it found exactly SPX's "2.8% (Kalshi)" and
    # AURATE's futures path, and nothing else.
    cited = grounding.source_clause_mismatches(text, obs)
    if cited:
        fig, clause, tools = cited[0]
        checks.append(_check("answer_figures_match_cited_source", False,
                             f"{len(cited)} figure(s) are cited to a source whose results do not print them: {fig} in "
                             f"\"{clause[:140]}\" (no {' or '.join(tools)} result prints it). Quote the figure that source "
                             "printed, name the source the figure came from, or take the claim out", CITED_SOURCE_SEVERITY))
    methods = grounding.unsupported_method_claims(text, obs)
    if methods:
        checks.append(_check("answer_methods_run", False,
                             f"the answer says a method was tested or computed, but no tool call runs it ({methods[0][:160]}); "
                             "run the treatment, or take the claim out", "warn"))
    if (blend := _blend_misdescribed(text, obs)) is not None:
        checks.append(blend)
    if (centre := _centre_named_wrong(text, obs)) is not None:
        checks.append(centre)
    if (table := _table_matches_panel(text, obs)) is not None:
        checks.append(table)
    if (short := _series_shorter_than_file(obs)) is not None:
        checks.append(short)
    if (logged := _forecast_in_logs(goal, obs)) is not None:
        checks.append(logged)
    if (level := _flat_expected_level_sentence(text, obs)) is not None:
        checks.append(level)
    if (tilted := _flat_claim_after_tilt(text, obs)) is not None:
        checks.append(tilted)
    if (named := check_answer_files(text, obs)) is not None:
        checks.append(named)
    if (real := check_answer_real_series(text, goal)) is not None:
        checks.append(real)
    if (periods := answer_facts.yearly_totals_reported_shorter(text, obs)):
        checks.append(_check("answer_period_matches_source", False,
                             f"the sources give these as a year's total, and the answer states them for a shorter period: "
                             f"{'; '.join(periods[:4])}", "note"))
    if (unread := answer_facts.unread_links(text, obs, goal)):
        checks.append(_check("answer_links_were_read", False,
                             f"no call in this mission returned these addresses: {', '.join(unread[:5])}", "note"))
    if (month_end := answer_facts.month_end_given_as_average(goal, history)):
        checks.append(_check("answer_series_is_the_average_asked_for", False, month_end, "note"))
    return checks


_LEVEL_LINE = re.compile(r"centre line is a level|center line is a level", re.I)


_COVARIATE_ARG = re.compile(r'"(?:past|future)_covariates":\s*[\[{"]')


def _signal_searched(obs: list) -> bool:
    """True when some call tested a driver beyond the series itself: a control_lab run that scored with_covariates, or any call
    that passed past or future covariates (null or empty ones do not count)."""
    for h in obs if isinstance(obs, list) else []:
        if not isinstance(h, dict):
            continue
        if h.get("tool") == "control_lab" and "with_covariates" in json.dumps(h, default=str):
            return True
        # driver_scan (round 20261128-110827): each scored driver is a control_lab with_covariates run against the target.
        res = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
        if h.get("tool") == "driver_scan" and not h.get("error") and isinstance(res, dict) and res.get("drivers"):
            return True
        if _COVARIATE_ARG.search(json.dumps(h.get("args") or {}, default=str)):
            return True
    return False


def _signal_search_missing(obs: list) -> dict | None:
    """The newest pack drew a flat centre because the history gave no direction, and no driver beyond the series was ever
    tested. Blocks (owner review of the round 14 charts, 2026-11-27: a flat line is not accepted until the signal search ran).
    Passes when the pack drew a trend rule, when it was not flat, or when a covariate test was made."""
    pack = next((h for h in reversed(obs if isinstance(obs, list) else []) if isinstance(h, dict)
                 and isinstance(_ok_result(h, "forecast_report"), dict)), None)
    if pack is None or _ok_result(pack, "forecast_report").get("n_series"):
        return None
    tc = _ok_result(pack, "forecast_report").get("tilt_check")
    if not isinstance(tc, dict) or tc.get("adopt") is not False:
        return None
    if _signal_searched(obs):
        return None
    return _check("answer_signal_search", False,
                  "the pack's centre line is flat (the history alone gives no direction) and no driver beyond the series was "
                  "tested. The usual route is a signal search: a related series (a peer, the index, rates, a leading indicator), weather or the "
                  "calendar, saved with the series as covariates and scored with control_lab (with_covariates); then rebuild the "
                  "pack. If a test shows nothing helps, say what was tested and that the range is the forecast")


_FLAT_CLAIM = re.compile(r"(?:centre|center|forecast|median)\s+line\s+is\s+(?:a\s+)?(?:level|flat)\b|\bflat\s+(?:centre|center|median|forecast)\b|"
                         r"\bthe\s+median\s+is\s+(?:close\s+to\s+)?flat\b", re.I)


def _flat_claim_after_tilt(text: str, obs: list) -> dict | None:
    """The answer calls the centre line flat or a level, but the newest pack drew a trend rule its own tilt chose (owner review
    of round 14 charts, 2026-11-27: flat lines are not accepted when the history gives a direction). Blocks."""
    drawn = _delivered_centre(obs)
    from prophet_agent.forecast.direction import TILT_RULES
    tilted = drawn in TILT_RULES
    moves = _drawn_line_moves(obs)
    if not tilted and not (moves and moves[0]):
        return None
    for unit in grounding.sentences(text):
        if _FLAT_CLAIM.search(unit) and not re.search(
                r"\bnot\b|\bwould\b|\bwithout\b|\bif\b|\bwas\b|\bwere\b|timesfm|\bmodel\b|\braw\b|\btilt|\btrend\b", unit, re.I):
            if tilted:
                why = (f"the pack drew {str(drawn).replace('_', ' ')} after finding a direction in the history; describe that "
                       "line and say it is a tilt chosen on the backtest windows, not a validated gain")
            else:
                why = (f"the drawn line moves {moves[1]:+.4g} from the first step to the last; describe its direction and shape "
                       "(a trend, a cycle) and give those two values")
            return _check("answer_flat_claim_after_tilt", False,
                          f"the answer calls the centre line flat ({unit.strip()[:140]}), but {why}")
    return None


_FLAT_EXEMPT = re.compile(r"\bnot\b|\bwould\b|\bwithout\b|\bif\b|\bwas\b|\bwere\b|timesfm|\bmodel\b|\braw\b|\btilt|\btrend\b",
                          re.I)


def replace_flat_claims(text: str, obs: list) -> str:
    """The answer with each sentence that calls a moving centre line flat replaced by what the line does.

    Round 20261128-151151: SPX ("the history shows no repeating pattern, so the centre line is a level (the drift
    baseline)") and AUUNEMP ("The centre line is a flat level") ended partial on this claim after both rewrites kept it;
    the composer reads the flat_expected health verdict and repeats it although the drawn line moves (+955 index points,
    +0.38 points). The correct sentence follows from the stored pack alone, like a snapped figure: its first and last
    centre values. Only when the drawn line moves visibly; the claim is left alone otherwise."""
    moves = _drawn_line_moves(obs)
    if not text or not moves or not moves[0]:
        return text
    point = None
    for h in reversed(obs if isinstance(obs, list) else []):
        if isinstance(h, dict) and isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            point = ((full.get("forecast") or {}) if isinstance(full.get("forecast"), dict) else {}).get("point")
            break
    if not point:
        return text
    first, last = float(point[0]), float(point[-1])
    way = "rises" if last > first else "falls"
    fixed = f"The centre line is not flat: it {way} from {first:,.4g} at the first forecast step to {last:,.4g} at the last."
    out = text
    for unit in grounding.sentences(text):
        if _FLAT_CLAIM.search(unit) and not _FLAT_EXEMPT.search(unit):
            out = out.replace(unit.strip(), fixed, 1)
    return out


def _latest_health_verdict(obs: list) -> str | None:
    return delivered_verdict(obs)


TRENDING_CENTRES = ("drift", "damped_trend", "recent_drift", "momentum", "mean_reversion")   # drawn lines that move


def _delivered_band(obs: list) -> dict | None:
    """How the newest single-series pack's delivered band did in its own backtest: coverage, tail shares, the share above the
    centre, whether its sides were widened. None when the pack carries no scored band."""
    for h in reversed(obs if isinstance(obs, list) else []):
        res = _ok_result(h, "forecast_report") if isinstance(h, dict) else None
        if res is None:
            continue
        for src in (h.get("full"), res):
            fc = src.get("forecast") if isinstance(src, dict) else None
            centre = fc.get("centre") if isinstance(fc, dict) else None
            band = centre.get("band") if isinstance(centre, dict) else None
            if isinstance(band, dict) and isinstance(band.get("coverage_scored"), (int, float)):
                cal = band.get("calibration") if isinstance(band.get("calibration"), dict) else {}
                return {"coverage": float(band["coverage_scored"]), "windows": cal.get("windows") or "the",
                        "below": cal.get("below_p10"), "above": cal.get("above_p90"), "above_median": cal.get("above_median"),
                        "widened": bool(band.get("widened"))}
        return None
    return None


def _driver_members(obs: list) -> list[tuple[str, float]]:
    """(name, weight) of the structural members of the newest combination centre: models built on named drivers.

    Audit 2026-12-09 (B6, GOLD): a real-yield and dollar model held 18.4% of the centre while the answer said drivers do not
    move the centre. driver_scan tests TimesFM with a driver as a covariate; a structural member is scored on its own."""
    for h in reversed(obs if isinstance(obs, list) else []):
        res = _ok_result(h, "forecast_report") if isinstance(h, dict) else None
        if res is None:
            continue
        for src in (h.get("full"), res):
            fc = src.get("forecast") if isinstance(src, dict) else None
            centre = fc.get("centre") if isinstance(fc, dict) else None
            ws = centre.get("weights") if isinstance(centre, dict) else None
            if isinstance(ws, list):
                # A member at under 1% does not set the centre; climatology is structural but reads no driver.
                return [(str(w.get("name")), float(w["weight"])) for w in ws
                        if isinstance(w, dict) and w.get("kind") == "structural" and w.get("name") != "climatology"
                        and isinstance(w.get("weight"), (int, float)) and w["weight"] >= 0.01]
        return []
    return []


def _delivered_centre(obs: list) -> str | None:
    """The centre named on the newest forecast_report (timesfm when none was named); None when no pack was built."""
    for h in reversed(obs if isinstance(obs, list) else []):
        if isinstance(h, dict) and _ok_result(h, "forecast_report") is not None:
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            drawn = ((full.get("forecast") or {}).get("centre") or {}).get("rule") if isinstance(full.get("forecast"), dict) else None
            if drawn in TRENDING_CENTRES:               # a trend rule chosen by the pack's own tilt, not named in the call
                return drawn
            centre = (h.get("args") or {}).get("centre", "timesfm")
            return centre if isinstance(centre, str) else None
    return None


def _drawn_line_moves(obs: list) -> tuple[bool, float] | None:
    """(moves, change) for the newest single-series pack: whether the drawn centre line moves visibly against its band, and by
    how much from the first step to the last. None when no pack or no stored forecast. Round 16 AUUNEMP: the line rose from
    4.89 to 5.04 and the answer called it a flat level because the health verdict said flat_expected."""
    from prophet_agent.forecast.direction import is_flat
    for h in reversed(obs if isinstance(obs, list) else []):
        if isinstance(h, dict) and isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else None
            q = (fc or {}).get("quantiles") or {}
            point = (fc or {}).get("point")
            if not point or "0.1" not in q or "0.9" not in q or len(point) < 2:
                return None
            return (not is_flat(point, q["0.1"], q["0.9"]), float(point[-1]) - float(point[0]))
    return None


def _level_line_applies(obs: list) -> bool:
    """flat_expected, and the delivered centre is not a trending rule. Panel round 3 SPX (2026-11-26): the pack's centre was
    drift, the sentence "the centre line is a level" was added, and the evaluator rightly called the answer wrong."""
    moves = _drawn_line_moves(obs)
    if moves is not None and moves[0]:            # the drawn line rises or falls visibly: it is not a level
        return False
    return _latest_health_verdict(obs) == "flat_expected" and _delivered_centre(obs) not in TRENDING_CENTRES


def _flat_expected_level_sentence(text: str, obs: list) -> dict | None:
    """The level sentence is required on the written answer only for flat_expected.

    SciRes-20261124-124543 stored check. The evaluator demanded the sentence anyway. A check verdict
    adds no check. A flat_expected verdict blocks until the answer says the centre line is a level.
    """
    if not _level_line_applies(obs):
        return None
    if _LEVEL_LINE.search(text or ""):
        return _check("answer_level_sentence", True, "the answer says the centre line is a level")
    return _check("answer_level_sentence", False,
                  "the health verdict is flat_expected, so the answer must say the centre line is a level because "
                  "the history shows no repeating pattern. A check verdict does not require this sentence.")


_HELDOUT_CLAIM = re.compile(r"\bheld[- ]out\b|\bcoverage\b|\b(?:held|captured|contained)\s+\d+(?:\.\d+)?\s*%", re.I)
_OPTIMISTIC = re.compile(r"\boptimistic|same (?:\d+ )?windows|in-sample|chosen on (?:the|these) (?:same )?windows", re.I)


def add_calibration_caveat(text: str, obs: list) -> str:
    """The answer with one sentence added when it quotes held-out coverage that calibrate_intervals marked optimistic.

    Motivation: panel round 12 audit: CO2, CPI and GISTEMP each quoted held-out coverage ("held 80% on held-out windows")
    without the tool's caveat that the method and level were chosen on those same windows. The caveat follows from the
    stored selection flag, like the level sentence, so it is added rather than argued over.
    """
    cal = next((r for h in reversed(obs) if isinstance(h, dict) and isinstance(r := _ok_result(h, "calibrate_intervals"), dict)
                and "heldout_coverage_raw" in r), None)
    sel = cal.get("selection") if isinstance(cal, dict) else None
    if not (isinstance(sel, dict) and sel.get("optimistic")) or not text or not _HELDOUT_CLAIM.search(text) \
            or _OPTIMISTIC.search(text):
        return text
    n = cal.get("heldout_windows")
    windows = f"the same {n} windows" if _is_int(n) else "the same windows"
    return (text.rstrip() + "\n\nThe held-out coverage figures are optimistic: the calibration method and level were chosen on "
            f"{windows} they are measured on.")


def finishing_sentences(text: str, obs: list) -> str:
    """The sentences that follow from stored results alone: the level sentence and the calibration caveat."""
    return add_calibration_caveat(add_level_sentence(text, obs), obs)


LEVEL_SENTENCE = ("The centre line is a level: the history shows no repeating pattern, so the line carries no directional "
                  "view and the range is the forecast.")


def add_level_sentence(text: str, obs: list) -> str:
    """The answer with the level sentence added when the delivered verdict is flat_expected and the answer lacks it.

    Motivation: panel runs NVDA (round 1) and SPX (baseline), 2026-11-26: the composer was told to add the sentence and
    the answer still missed it, so a price forecast that was right to be flat ended partial. The sentence follows from
    the stored verdict alone, like a snapped figure. Logic: only for flat_expected, only when _LEVEL_LINE is absent.
    """
    if not _level_line_applies(obs) or _LEVEL_LINE.search(text or ""):
        return text
    return (text or "").rstrip() + "\n\n" + LEVEL_SENTENCE


def _series_read_from_download(obs: list, paths: list[str]) -> bool:
    """True when the forecast's source file was written by sandbox code that read a downloaded file, directly or through
    files that earlier cells derived from it. Such a series is a filter of the file (one region of a long table), not a paste.

    Panel NEM (2026-11-26): the download held 604 rows for several regions; the run kept the 120 NSW rows in code and was
    blocked as if it had pasted a preview."""
    names = {p.rsplit("/", 1)[-1] for p in paths if p}
    if not names:
        return False
    source_run = None
    for h in reversed(obs):
        if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") in ("forecast_report", "timesfm_forecast"):
            src = (h.get("args") or {}).get("source")
            if isinstance(src, dict) and src.get("run_id"):
                source_run = str(src["run_id"])
                break
    if source_run is None:
        return False
    derived = set(names)
    for h in obs:
        res = _ok_result(h, "sandbox_python")
        if res is None:      # a cell that wrote its outputs and then failed still made them (GOLD 58e0f576, step 784)
            raw = h.get("result") if isinstance(h, dict) and h.get("tool") == "sandbox_python" else None
            res = raw if isinstance(raw, dict) and raw.get("outputs") else None
        if not isinstance(res, dict):
            continue
        code = str((h.get("args") or {}).get("code") or "")
        reads = any(n in code for n in derived)
        if reads:
            # Round 20261209-174751 (GOLD 58e0f576): outputs are {path, bytes, sha256} records; their text was taken as a
            # name, so gold_raw.json and gold_prepared.json never joined the chain and a filtered read was refused as a paste.
            for out in res.get("outputs") or []:
                derived.add(_output_path(out).rsplit("/", 1)[-1])
        if str(res.get("run_id")) == source_run:
            return reads
    return False


_AGGREGATES = re.compile(r"\.resample\(|\.asfreq\(|\.to_period\(")


def _aggregated_in_sandbox(obs: list) -> bool:
    """True when a successful sandbox_python call changed a series' frequency (resample, asfreq, to_period)."""
    for h in obs:
        # Round 20261209-105307 (SPX 2ab20e21): the call resampled 2,608 daily closes to 121 months and saved them, then failed on
        # a second save, so it counted as no aggregation. A call that wrote its outputs before failing still made them.
        res = _ok_result(h, "sandbox_python")
        if res is None:
            raw = h.get("result") if isinstance(h, dict) and h.get("tool") == "sandbox_python" else None
            res = raw if isinstance(raw, dict) and raw.get("outputs") else None
        if res is None:
            continue
        code = str((h.get("args") or {}).get("code") or "")
        if _AGGREGATES.search(code):
            return True
    return False


_SPAN_COUNT = re.compile(r"\((\d[\d,]*) (?:months|quarters|weeks|days|years|points)\)")


def _official_series_in_hand(obs: list) -> list[tuple[int, str]]:
    """(points, how to pass it) of each series official_series saved. The planner's view of the result carries the count
    only in its span ("1871-01-01 to 2026-12-01 (1872 months)"), not as points, so both are read."""
    out: list[tuple[int, str]] = []
    for h in obs:
        res = _ok_result(h, "official_series")
        if not isinstance(res, dict):
            continue
        n = res.get("points")
        if not isinstance(n, int) and (m := _SPAN_COUNT.search(str(res.get("span") or ""))):
            n = int(m.group(1).replace(",", ""))
        if not isinstance(n, int):
            continue
        src = res.get("source") if isinstance(res.get("source"), dict) else {}
        name = (h.get("args") or {}).get("series") or src.get("name") or "official_series"
        where = (f"source={{run_id: {src['run_id']}, file: {src['file']}}}"
                 if src.get("run_id") and src.get("file") else "its source")
        out.append((n, f"official_series {name} ({n} points, {where})"))
    return out


CITED_SOURCE_SEVERITY = "warn"      # measured on a live round before it blocks


def _forecast_in_logs(goal: str, obs: list) -> dict | None:
    """A price forecast run on a log-transformed copy of the series, so every figure in the pack is in log points.

    Round 20261209-144720 (SPX a6da1c1d): the lead saved series_log.json and forecast it. The answer led with "9.006" for an
    index near 7,400, and every scenario shift_pct (per cent of the base median) was applied to a median of about 8.9: a
    -8 per cent shift read as -0.7 log points, the AI-disappointment scenario diverged 340 nats from the base, and all three
    judgement scenarios were dropped at the budget. The tools already build a price band in logs from the level series, so
    nothing is gained by logging first. Domains whose levels are never below 30 (an equity index, gold) make the test sound."""
    from prophet_agent.research import driver_families as dfam
    if dfam.detect(goal or "") not in ("equity_index", "precious_metal"):
        return None
    from prophet_agent.runtime.prediction_quality import _pack_input
    for h in reversed(obs):
        res = _ok_result(h, "forecast_report")
        run_id = res.get("run_id") if isinstance(res, dict) else None
        if not run_id and isinstance(res, dict) and isinstance(res.get("manifest"), str):
            run_id = res["manifest"].rstrip("/").split("/")[-2] if "/" in res["manifest"] else None
        d = _pack_input(run_id)
        hist = d.get("history") if isinstance(d, dict) else None
        if not isinstance(hist, list) or not hist:
            continue
        try:
            last = float(hist[-1])
        except (TypeError, ValueError):
            return None
        if 0 < last < 30:
            import math
            # Code review 2026-12-09: a value under 30 alone also fits an index rebased to 1 or a volatility index. A log is
            # named only when the source says so or a level printed in the mission is e^x or 10^x of the last value.
            src = (h.get("args") or {}).get("source")
            named_log = isinstance(src, dict) and "log" in str(src.get("file") or "").lower()
            from prophet_agent.runtime import grounding
            pool = [v for v in grounding._evidence_pool(obs, goal) if v > 30]
            base = next((b for b, lvl in (("natural", math.exp(last)), ("base-10", 10 ** last)) if lvl < 1e12
                         and any(abs(v / lvl - 1) < 0.03 for v in pool)), None)
            if not named_log and base is None:
                return None
            level = math.exp(last) if base != "base-10" else 10 ** last
            return _check("forecast_in_level_units", False,
                          f"the forecast was run on a log-transformed series (its latest value is {last:.3f}, which is the "
                          f"{base or 'natural'} log of about {level:,.0f}), so the centre, the range and every scenario shift are in "
                          "log points: a shift_pct is read as per cent of that log value, not of the index. Forecast the level "
                          "series itself (the tools build the band in logs for a price); rebuild backtest_series, "
                          "calibrate_intervals, forecast_report and scenario_forecast from the level series, and report levels")
        return _check("forecast_in_level_units", True, "the forecast was run on the level series")
    return None


def _series_shorter_than_file(obs: list) -> dict | None:
    """The forecast used a small paste of a file the mission already downloaded.

    FinRes-20261124-111851 forecast 228 points ending 2017-10-10. SciRes re-run pasted 13 rows from 1974 out of the
    NOAA file. The file's row count is on the download or on the fetch that landed it."""
    files: list[tuple[int, str]] = []
    for h in obs:
        for tool in ("web_fetch", "download_web_data", "download_open_data"):
            res = _ok_result(h, tool)
            if isinstance(res, dict) and isinstance(res.get("row_count"), int) and res["row_count"] >= 30:
                files.append((res["row_count"], str(res.get("sandbox_file") or "")))
    if not files:
        return None
    used = None
    for h in reversed(obs):
        # forecast_report nests the same config. FinRes called that tool, not timesfm_forecast,
        # so a 228-point sample of a downloaded file never reached this check.
        rec = _forecast_record(h)
        if not isinstance(rec, dict):
            continue
        cfg = rec.get("config") if isinstance(rec.get("config"), dict) else None
        if cfg and isinstance(cfg.get("history_points"), int):
            used = cfg["history_points"]
            break
    # A mission can download two series. The forecast covers the file it actually used when its history
    # is at least half of that file. Block only when the history is a short paste of every downloaded file.
    if used is None or any(used >= rows * 0.5 for rows, _path in files):
        return None
    official = _official_series_in_hand(obs)
    # Round 20261209-105307 (SPX 2ab20e21): the forecast used FRED's 121 months while official_series had saved 1,872 months
    # of the same index, and the refusal named the FRED file. The longer official series is the one to forecast.
    longer = [how for n, how in official if n >= 2 * used]
    if longer and not any(used >= 0.5 * n for n, _how in official):
        return _check("series_covers_download", False,
                      f"the forecast used {used} points, but {longer[-1]} holds the same series over a far longer span. "
                      "The usual route is to pass that source to backtest_series, calibrate_intervals and forecast_report, then rebuild the pack")
    # Round 20261207-172038 (SPX 8b981423): 2609 daily FRED rows were resampled to 121 monthly points, about ten years, and the
    # check compared months with days and blocked a full forecast. Aggregating a download is not pasting it: an aggregated
    # history of at least two years of periods is the file's own series. A short paste of the file is still blocked.
    if used >= 24 and _aggregated_in_sandbox(obs):
        return None
    # Round 20261129-203444 (VNUNEMP): the forecast used the statistics office's 27 quarters from official_series, and the
    # mission had also downloaded ILOSTAT's 56 quarters of another measure (the ILO 15-and-over rate, ending 2024-Q4). The
    # official series is not a paste of that file.
    if any(used >= 0.5 * n for n, _how in official):
        return None
    if _series_read_from_download(obs, [p for _r, p in files if p]):
        return None
    rows, path = max(files)
    where = f" at {path}" if path else ""
    return _check("series_covers_download", False,
                  f"the forecast used {used} points, but the downloaded file{where} has {rows} rows. "
                  "Read that file in sandbox_python and forecast the series it holds, not a pasted preview")
