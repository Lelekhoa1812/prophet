"""One rule for "is this a count or sales measure that cannot go below zero". Every baseline band, the intermittent-demand
test and the TimesFM floor use this predicate, so one series gets one answer in every module.

Motivation vs Logic
Motivation (2026-12-23 audit): three modules each had their own rule. The baseline bands needed every point to be
non-negative, so one refund day (-1) in a Poisson count history switched the floor off and the band went below zero.
tsb.is_intermittent refused any negative point. TimesFM tolerated up to 2 percent below zero (live retail: two refund days in
about 1,000 days were not a signed series). The same count history could therefore be floored in one place and not in another.
Logic: a series is a non-negative measure when it is finite and no more than NEG_SHARE_MAX of its points are below zero. A
signed series (a balance, a temperature, a return) has far more negative points and is left unclipped, as before.
"""
from __future__ import annotations

import numpy as np

NEG_SHARE_MAX = 0.02     # the share of points below zero a count or sales history may carry and still be non-negative


def is_count_demand(x) -> bool:
    """True when the series is a non-negative measure: finite, and at most NEG_SHARE_MAX of its points below zero.

    An empty series is not a count. A series with a missing value is not judged here: callers that accept gaps drop them
    first (tsb.is_intermittent does), and callers that refuse gaps refuse them before they ask.
    """
    a = np.asarray(x, dtype=float).reshape(-1)
    if a.size == 0 or not np.isfinite(a).all():
        return False
    return float(np.mean(a < 0)) <= NEG_SHARE_MAX
