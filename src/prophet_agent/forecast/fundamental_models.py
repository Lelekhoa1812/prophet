"""Fundamentals candidates added in Mission 11: a recession-probability mixture and a risk-index covariate model.

Motivation vs Logic
Motivation (Mission 11, owner decisions 2026-11-30): political, geopolitical and economic stress reached the forecasts only as a
wider band, and every scenario probability was judgement. The owner chose a measured scenario mix (probabilities from a model)
and risk indices tested as inputs to the centre, both earning their weight on the same rolling backtest as every other candidate.
Logic: (1) ``recession_mix_candidate``: a probit of "a recession starts within twelve months" on the 10-year minus 3-month
Treasury spread (the New York Fed's recession-probability model, refitted at each origin on labels that were public by then)
gives p. The k-step log return distribution is the mixture of the returns that followed past origins with a recession ahead
(weight p) and without (weight 1 - p), read as weighted empirical quantiles. With ``mix=False`` p is the sample base rate, which
is the unconditional distribution, so the gain of the mixture over it is measurable. (2) ``risk_covariate_candidate``: the direct
regression of the target's change on the registered risk index's level, its 3-month change and the target's own momentum.
Both leave themselves out where history is too short; neither is a default until the backtest weights say so.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import numpy as np
from scipy.special import ndtr

from prophet_agent.forecast.candidates import Candidate, Dated, _asof, direct_candidate
from prophet_agent.forecast.metrics import QS

LABEL_HORIZON_DAYS = 365          # a recession "ahead" starts within a year of the origin
ANNOUNCE_LAG_DAYS = 540           # the NBER dates a turning point about six to twenty-one months late; use eighteen
MIN_EVENT_ORIGINS = 8             # origins with a recession ahead needed before the mixture is fitted
MIN_ORIGINS = 60


def probit_fit(x: np.ndarray, y: np.ndarray, ridge: float = 1e-3, iters: int = 50) -> tuple[float, float]:
    """Intercept and slope of Pr(y=1) = Phi(b0 + b1 x), by Newton steps with a small ridge on the slope; raises when y is constant."""
    if y.min() == y.max():
        raise ValueError("the labels are constant, so no probit can be fitted")
    sd = x.std()
    z = (x - x.mean()) / (sd if sd > 0 else 1.0)
    X = np.column_stack([np.ones(len(z)), z])
    b = np.zeros(2)
    for _ in range(iters):
        eta = X @ b
        p = np.clip(ndtr(eta), 1e-9, 1 - 1e-9)
        phi = np.exp(-0.5 * eta ** 2) / np.sqrt(2 * np.pi)
        g = X.T @ (phi * (y - p) / (p * (1 - p))) - ridge * np.array([0.0, b[1]])
        wt = phi ** 2 / (p * (1 - p))
        H = X.T @ (X * wt[:, None]) + ridge * np.diag([0.0, 1.0])
        step = np.linalg.solve(H, g)
        b = b + step
        if np.abs(step).max() < 1e-8:
            break
    slope = b[1] / (sd if sd > 0 else 1.0)
    return float(b[0] - slope * x.mean()), float(slope)


def weighted_quantiles(values: np.ndarray, weights: np.ndarray, qs: np.ndarray = QS) -> np.ndarray:
    """Quantiles of a weighted empirical distribution (midpoint interpolation); weights need not sum to one."""
    order = np.argsort(values)
    v, w = values[order], weights[order]
    c = (np.cumsum(w) - 0.5 * w) / w.sum()
    return np.interp(qs, c, v)


def recession_labels(spread: Dated, rec: Dated, cut: list[dt.date]) -> tuple[list[float | None], list[int | None]]:
    """Per value: the spread read the day before its cutoff, and 1 / 0 for a recession starting within a year of the cutoff,
    known only once the year plus ANNOUNCE_LAG_DAYS has passed (None until then)."""
    starts = []
    prev = 0.0
    for d, v in zip(rec.days, rec.vals):
        if v >= 0.5 and prev < 0.5:
            starts.append(int(d))
        prev = float(v)
    starts = np.array(starts)
    xs: list[float | None] = []
    lab: list[int | None] = []
    for i, c in enumerate(cut):
        day = c - dt.timedelta(days=1)
        s = _asof(spread, day) if spread.lag_days(day) < 15 else None
        xs.append(s)
        in_rec = rec.asof(c) >= 0.5 if len(rec.days) and rec.days[0] <= c.toordinal() else False
        ahead = bool(len(starts) and np.any((starts > c.toordinal()) & (starts <= c.toordinal() + LABEL_HORIZON_DAYS)))
        known_by = c.toordinal() + LABEL_HORIZON_DAYS + ANNOUNCE_LAG_DAYS
        lab.append(None if s is None else (int(ahead or in_rec) if known_by <= int(rec.days[-1]) else None))
    return xs, lab


def recession_mix_candidate(y: np.ndarray, cut: list[dt.date], spread: Dated, rec: Dated, *, mix: bool = True,
                            name: str = "recession_mix", log: bool = True) -> Candidate:
    n = len(y)
    xs, lab = recession_labels(spread, rec, cut)

    def predict(t: int, h: int) -> np.ndarray:
        x0 = xs[t - 1]
        if x0 is None:
            raise ValueError(f"{name}: the spread is unknown at this origin")
        # labels public by this origin: those whose year plus the announcement lag ended by the origin's cutoff
        now = cut[t - 1].toordinal()
        idx = [i for i in range(t - 1) if lab[i] is not None and xs[i] is not None
               and cut[i].toordinal() + LABEL_HORIZON_DAYS + ANNOUNCE_LAG_DAYS <= now]
        if len(idx) < MIN_ORIGINS:
            raise ValueError(f"{name}: too few labelled origins ({len(idx)})")
        L = np.array([lab[i] for i in idx], float)
        if L.sum() < MIN_EVENT_ORIGINS or (1 - L).sum() < MIN_EVENT_ORIGINS:
            raise ValueError(f"{name}: too few origins with and without a recession ahead")
        if mix:
            b0, b1 = probit_fit(np.array([xs[i] for i in idx]), L)
            p = float(ndtr(b0 + b1 * x0))
        else:
            p = float(L.mean())
        p = min(max(p, 0.02), 0.98)
        out = np.empty((h, len(QS)))
        for k in range(1, h + 1):
            rows = [(i, lb) for i, lb in zip(idx, L) if i + k <= t - 1]
            if len(rows) < MIN_ORIGINS:
                raise ValueError(f"{name}: too few windows at step {k}")
            r = np.array([np.log(y[i + k] / y[i]) if log else y[i + k] - y[i] for i, _ in rows])
            lb = np.array([lb for _, lb in rows])
            n1, n0 = lb.sum(), (1 - lb).sum()
            if n1 < MIN_EVENT_ORIGINS or n0 < MIN_EVENT_ORIGINS:
                raise ValueError(f"{name}: too few recession-ahead windows at step {k}")
            w = np.where(lb > 0, p / n1, (1 - p) / n0)
            q = weighted_quantiles(r, w)
            out[k - 1] = y[t - 1] * np.exp(q) if log else y[t - 1] + q
        return out

    note = ("mixture of the returns that followed past origins with a recession ahead (probability from a probit on the "
            "10-year minus 3-month spread, refitted at each origin on labels public by then) and without"
            if mix else "the unconditional distribution of past returns (the mixture's base-rate form)")
    return Candidate(name, "structural", predict, note=note)


def risk_covariate_candidate(y: np.ndarray, cut: list[dt.date], idx: Dated, *, log: bool, name: str = "risk_index_model") -> Candidate:
    """The target's change over k steps on the risk index's log level, its 3-month change and the target's 12-month momentum
    (read as of the day before each cutoff; the index is dated at its month's end, so a month is known after it ends)."""
    n = len(y)
    F: list[np.ndarray | None] = []
    for i in range(n):
        day = cut[i] - dt.timedelta(days=1)
        va, vb = _asof(idx, day), _asof(idx, day - dt.timedelta(days=91))
        if va is None or vb is None:
            F.append(None)
            continue
        a, b = np.log(max(va, 1e-9)), np.log(max(vb, 1e-9))
        ok = i >= 12 and idx.lag_days(day) < 62
        mom = float(np.log(y[i] / y[i - 12])) if log and i >= 12 else (float(y[i] - y[i - 12]) if i >= 12 else 0.0)
        F.append(np.array([1.0, a, a - b, mom]) if ok else None)
    return direct_candidate(name, y, F, log=log,
                            note=f"direct regression of the target's change on {idx.label} (level and 3-month change) and the "
                                 "target's 12-month momentum")


def positioning_candidate(y: np.ndarray, cut: list[dt.date], net: Dated, *, name: str = "positioning_model") -> Candidate:
    """Gold's log change over k steps on managed-money net length (share of open interest), its 13-week change and the target's
    12-month momentum, read as of the day before each cutoff (the series is stamped on its release day)."""
    n = len(y)
    F: list[np.ndarray | None] = []
    for i in range(n):
        day = cut[i] - dt.timedelta(days=1)
        a, b = _asof(net, day), _asof(net, day - dt.timedelta(days=91))
        ok = i >= 12 and a is not None and b is not None and net.lag_days(day) < 14
        F.append(np.array([1.0, a, a - b, float(np.log(y[i] / y[i - 12]))]) if ok else None)
    return direct_candidate(name, y, F, log=True,
                            note="direct regression of gold's log change on COMEX managed-money net length as a share of open "
                                 "interest, its 13-week change and 12-month momentum (CFTC Commitments of Traders)")


SCORE_SPLIT = dt.date(2010, 1, 1)


def recession_probability(x: Dated, rec: Dated, as_of: dt.date, *, series: str, first: dt.date = dt.date(1980, 1, 1),
                          score_from: dt.date = dt.date(1995, 1, 1)) -> dict:
    """Probability that a US recession starts within a year of as_of (or is under way), from a probit on one indicator fitted
    on labels public by as_of, with its own walk-forward record.

    Motivation (Mission 11, M11-4): scenario probabilities were the agent's judgement where no market prices the event. A
    recession probability is a model output with a measurable record, so it can label a scenario 'model' when the record is
    positive. Logic: month-start origins from `first`; the label at an origin is public once its year plus ANNOUNCE_LAG_DAYS
    has passed; the model is refitted at each scored origin from `score_from` on the labels public then and scored against the
    base rate by Brier skill (1 minus model Brier over the base-rate Brier), in two halves split at SCORE_SPLIT. `usable` is
    true only when both halves have positive skill. Raises ValueError when too few labels are public."""
    cut: list[dt.date] = []
    d = first
    while d <= as_of:
        cut.append(d)
        d = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    xs, lab = recession_labels(x, rec, cut)
    day0 = as_of - dt.timedelta(days=1)
    now_x = _asof(x, day0) if x.lag_days(day0) < 15 else None
    if now_x is None:
        raise ValueError(f"{series} is not current at as_of")

    def fit_at(origin: dt.date):
        idx = [i for i, c in enumerate(cut) if lab[i] is not None and xs[i] is not None
               and c.toordinal() + LABEL_HORIZON_DAYS + ANNOUNCE_LAG_DAYS <= origin.toordinal()]
        if len(idx) < MIN_ORIGINS:
            raise ValueError(f"too few labelled origins ({len(idx)})")
        L = np.array([lab[i] for i in idx], float)
        if L.sum() < MIN_EVENT_ORIGINS or (1 - L).sum() < MIN_EVENT_ORIGINS:
            raise ValueError("too few origins with and without a recession ahead")
        b0, b1 = probit_fit(np.array([xs[i] for i in idx]), L)
        return b0, b1, float(L.mean()), len(idx), int(L.sum())

    b0, b1, base, n_lab, n_pos = fit_at(as_of)
    p_now = min(max(float(ndtr(b0 + b1 * now_x)), 0.02), 0.98)
    rows: list[tuple[dt.date, float, float, float]] = []
    for i, c in enumerate(cut):
        if c < score_from or lab[i] is None or xs[i] is None:
            continue
        try:
            f0, f1, fb, _, _ = fit_at(c)
        except ValueError:
            continue
        rows.append((c, min(max(float(ndtr(f0 + f1 * xs[i])), 0.02), 0.98), fb, float(lab[i])))

    def skill(sel: list[tuple[dt.date, float, float, float]]) -> dict | None:
        if len(sel) < 60:
            return None
        pm, pb, yo = (np.array([r[k] for r in sel]) for k in (1, 2, 3))
        bm, bb = float(np.mean((pm - yo) ** 2)), float(np.mean((pb - yo) ** 2))
        return {"brier_model": round(bm, 4), "brier_base_rate": round(bb, 4), "brier_skill": round(1 - bm / bb, 3),
                "origins": len(sel)}
    early, late = skill([r for r in rows if r[0] < SCORE_SPLIT]), skill([r for r in rows if r[0] >= SCORE_SPLIT])
    whole = skill(rows)
    usable = bool(early and late and early["brier_skill"] > 0 and late["brier_skill"] > 0)
    return {"as_of": as_of.isoformat(), "series": series, "reading": round(now_x, 3), "probability": round(p_now, 3),
            "horizon_months": 12, "labels_used": n_lab, "recessions_in_labels": n_pos, "base_rate": round(base, 3),
            "intercept": round(b0, 4), "slope": round(b1, 4),
            "walk_forward": {"scored_from": score_from.isoformat(), "split": SCORE_SPLIT.isoformat(), "all": whole,
                             "early": early, "late": late},
            "usable": usable}
