"""Checks one stored forecast against the actuals that have arrived in its source run since it was made.

Motivation: the drift check needed actuals typed in by hand. A forecast built from a source run can be checked by itself:
the run is re-read on each request, so no one has to copy the new values across.
Logic: only a single-series forecast with a source run is tracked. Inline values have nothing to re-read, and a
multi-series result is not tracked yet; each says why. A source that cannot be read is reported, not raised.
"""
from __future__ import annotations

from typing import Any

from ..forecast.drift import band_drift, checkability
from ..forecast.tracking import aligned_actuals, unread_words
from ..tools.series_io import resolve_series


def track_forecast(step: int, args: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    base: dict[str, Any] = {"step": step, "horizon": len(res.get("point") or []), "tracked": False,
                            "reason": None, "new_steps": 0, "drift": None}
    ok, why = checkability(res)
    if not ok:
        return {**base, "reason": why}
    if "series" in res:
        return {**base, "reason": "a multi-series forecast is not tracked yet; check it from the typed actuals"}
    if not isinstance(args.get("source"), dict):
        return {**base, "reason": "typed in: there is no source run to re-read, so new actuals cannot arrive by themselves"}
    try:
        named = resolve_series(args)
    except ValueError as exc:
        return {**base, "reason": f"the source run's series could not be read: {unread_words(exc)}"}
    al = aligned_actuals(res, named[0][1].tolist())
    if not al["trackable"]:
        return {**base, "reason": al["reason"]}
    drift = band_drift(al["actuals"], res["quantiles"]["0.1"], res["quantiles"]["0.9"]) if al["new_steps"] > 0 else None
    return {**base, "tracked": True, "new_steps": al["new_steps"], "drift": drift}
