"""The per-window rows of a stored single-series backtest, for the console's window view.

Motivation: a backtest reports one win count and one MASE, so a person cannot see whether TimesFM's lead came from one
window or was steady. The rolling backtest now keeps one row per window (``per_origin``).
Logic: read a stored ``backtest_series`` result. One series gives one block; a panel gives one block per series that
ran, and a series that failed is skipped. A result from before the rows existed gives no block rather than a guess.
"""
from __future__ import annotations

from typing import Any


def _window(row: dict) -> dict:
    return {"origin": row.get("origin"), "window_end": row.get("window_end"),
            "window_end_date": row.get("window_end_date"), "timesfm_mase": row.get("timesfm_mase"),
            "best_baseline_mase": row.get("best_baseline_mase"), "timesfm_wins": row.get("timesfm_wins"),
            "coverage_80": row.get("coverage_80")}


def _block(step: int, name: str | None, result: dict) -> dict:
    windows = [_window(r) for r in result.get("per_origin") or [] if isinstance(r, dict)]
    scored = [w for w in windows if w["timesfm_wins"] is not None]
    return {"step": step, "series": name, "horizon": result.get("horizon"), "best_baseline": result.get("best_baseline"),
            "windows": windows, "windows_total": len(scored),
            "wins": sum(1 for w in scored if w["timesfm_wins"]),
            "coverage_80": result.get("timesfm_range_coverage_80"), "verdict": result.get("verdict")}


def backtest_windows(step: int, result: Any) -> list[dict]:
    """The window blocks of one stored backtest_series result, or [] when it has none."""
    if not isinstance(result, dict):
        return []
    if "per_origin" in result:
        return [_block(step, None, result)]
    series = result.get("series")
    if not isinstance(series, dict):
        return []
    return [_block(step, name, res) for name, res in series.items()
            if isinstance(res, dict) and isinstance(res.get("per_origin"), list)]
