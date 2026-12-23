"""Aligning a source run's current series with the history a stored forecast started from.

Motivation: a forecast says where its history ends, but nothing said whether later values in the same source are the
actuals for its steps. The source run is re-read; the values after the history become the actuals, in step order.
Logic: a forecast stored before its history was recorded (length and digest) cannot be aligned. A source shorter than that
history means the history was cut, and a history whose digest no longer matches what the forecast saw means it was revised
somewhere, not only at its end.
Each of those is refused with the reason, never aligned by guess. Values that are not finite are unknown actuals.
"""
from __future__ import annotations

import hashlib
import math
from typing import Any, Sequence

import numpy as np


def history_digest(values: Sequence[float]) -> str:
    """A sha256 of the history's values as float64, recorded when a forecast is made. Any change to any value changes it."""
    return hashlib.sha256(np.asarray(values, dtype=np.float64).tobytes()).hexdigest()


def _refuse(reason: str) -> dict[str, Any]:
    return {"trackable": False, "reason": reason, "new_steps": 0, "actuals": None}


def aligned_actuals(stored: dict[str, Any], current: Sequence[float]) -> dict[str, Any]:
    h = len(stored.get("point") or [])
    n0 = stored.get("history_length")
    digest = stored.get("history_sha256")
    if not isinstance(n0, int) or n0 <= 0 or not isinstance(digest, str):
        return _refuse("this forecast was stored before tracking began: its history is not recorded")
    if len(current) < n0:
        return _refuse("the source is shorter than the history this forecast used, so the history was cut")
    cur = [float(x) for x in current]
    if history_digest(cur[:n0]) != digest:
        return _refuse("the observations this forecast started from have changed since it was made, so the band "
                       "cannot be checked against these actuals")
    new = cur[n0:n0 + h]
    actuals: list[float | None] = [v if math.isfinite(v) else None for v in new]
    # A step counts as arrived only when it has a known actual, so the count matches what the drift check can score.
    arrived = sum(1 for v in actuals if v is not None)
    actuals += [None] * (h - len(actuals))
    return {"trackable": True, "reason": None, "new_steps": arrived, "actuals": actuals}


def unread_words(exc: Exception) -> str:
    """Why a source run could not be read, for a person. The reader's own message tells the planner how to name a run; a person
    whose run has been cleaned away needs only to know that."""
    text = str(exc)
    return "its data is no longer stored" if text.startswith("no run ") else text[:160]
