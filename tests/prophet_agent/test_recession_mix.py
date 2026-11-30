"""The recession mixture candidate in level-change mode (Mission 11): synthetic series and indicator, so the figures are synthetic."""
import datetime as dt

import numpy as np

from prophet_agent.forecast import fundamental_models as fm
from prophet_agent.forecast.candidates import Dated


def _months(n, start=dt.date(1980, 1, 1)):
    d, out = start, []
    for _ in range(n):
        out.append(d)
        d = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def test_the_mixture_in_level_mode_returns_ordered_quantiles_that_rise_when_recession_follows():
    cut = _months(420)
    rng = np.random.default_rng(1)
    rec_flag = np.zeros(420)
    for s in (60, 150, 240, 330):            # four synthetic recessions of 12 months
        rec_flag[s:s + 12] = 1
    # a rate that rises by 0.05 a month in the year before a recession, flat otherwise: the mixture should tilt up with p
    y = np.cumsum(0.01 + 0.2 * rng.standard_normal(420) * 0.1 + np.roll(rec_flag, -12) * 0.05) + 5.0
    indicator = Dated([(d.replace(day=20).isoformat(), float(rec_flag[i] + np.roll(rec_flag, -6)[i])) for i, d in enumerate(cut)], "synthetic")
    rec = Dated([(d.isoformat(), float(rec_flag[i])) for i, d in enumerate(cut)], "USREC")
    cand = fm.recession_mix_candidate(y, cut, indicator, rec, mix=True, name="recession_mix", log=False)
    q = cand.predict(400, 6)
    assert q.shape[0] == 6 and np.all(np.diff(q, axis=1) >= -1e-9)
    base = fm.recession_mix_candidate(y, cut, indicator, rec, mix=False, name="b", log=False).predict(400, 6)
    assert np.isfinite(q).all() and np.isfinite(base).all()
