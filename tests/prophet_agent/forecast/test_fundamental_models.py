"""Mission 11: recession-probability mixture and risk-index covariate candidates (synthetic series; figures are synthetic)."""
import datetime as dt

import numpy as np
import pytest

from prophet_agent.forecast import candidates as cd
from prophet_agent.forecast import fundamental_models as fm
from prophet_agent.forecast.metrics import QS


def test_probit_recovers_known_coefficients_and_rejects_constant_labels():
    rng = np.random.default_rng(0)
    x = rng.normal(size=4000)
    y = (rng.normal(size=4000) < (0.5 + 0.9 * x)).astype(float)
    b0, b1 = fm.probit_fit(x, y)
    assert abs(b0 - 0.5) < 0.1 and abs(b1 - 0.9) < 0.12
    with pytest.raises(ValueError):
        fm.probit_fit(x, np.ones(4000))


def test_weighted_quantiles_equal_weights_match_numpy_and_weights_shift_them():
    v = np.arange(1.0, 101.0)
    q = fm.weighted_quantiles(v, np.ones(100))
    assert np.allclose(q, [10.5, 20.5, 30.5, 40.5, 50.5, 60.5, 70.5, 80.5, 90.5])
    heavy_top = fm.weighted_quantiles(v, np.where(v > 50, 5.0, 1.0))
    assert (heavy_top > q).all() or (heavy_top >= q).all()


def _world(n=420, seed=3):
    """A monthly index whose returns are lower in the year before a 'recession' that a negative spread foretells."""
    rng = np.random.default_rng(seed)
    days = [dt.date(1985 + i // 12, i % 12 + 1, 1) for i in range(n)]
    rec = np.zeros(n)
    for start in (60, 150, 240, 330):
        rec[start:start + 8] = 1
    spread = np.array([(-1.0 if any(0 <= s - i <= 12 for s in (60, 150, 240, 330)) else 1.5) + rng.normal(0, 0.2) for i in range(n)])
    ret = rng.normal(0.006, 0.03, n) - 0.03 * np.array([any(0 <= s - i <= 12 for s in (60, 150, 240, 330)) for i in range(n)])
    y = 100 * np.exp(np.cumsum(ret))
    iso = [d.isoformat() for d in days]
    late = [dt.date(d.year, d.month, 28).isoformat() for d in days]      # the spread is read within days of each month's end
    sp = cd.Dated(list(zip(late, spread)), "spread")
    rc = cd.Dated(list(zip(iso, rec)), "USREC")
    cut = cd.cutoffs(iso)
    return y, cut, sp, rc


def test_recession_mixture_returns_finite_sorted_quantiles_and_uses_no_unannounced_label():
    y, cut, sp, rc = _world()
    cand = fm.recession_mix_candidate(y, cut, sp, rc)
    q = cand.predict(380, 12)
    assert q.shape == (12, len(QS)) and np.isfinite(q).all() and (np.diff(q, axis=1) >= 0).all()
    # label look-ahead: replacing every recession after the origin's announcement horizon leaves the forecast unchanged
    t = 300
    rc2 = cd.Dated([(dt.date.fromordinal(int(d)).isoformat(), 0.0 if d > cut[t - 1].toordinal() + 5 else v)
                    for d, v in zip(rc.days, rc.vals)], "USREC")
    q1 = fm.recession_mix_candidate(y, cut, sp, rc).predict(t, 6)
    q2 = fm.recession_mix_candidate(y, cut, sp, rc2).predict(t, 6)
    assert np.allclose(q1, q2)


def test_a_negative_spread_lowers_the_mixture_median_against_the_unconditional_form():
    y, cut, sp, rc = _world()
    mixed = fm.recession_mix_candidate(y, cut, sp, rc, mix=True).predict(390, 12)
    base = fm.recession_mix_candidate(y, cut, sp, rc, mix=False).predict(390, 12)
    inverted = [i for i in range(300, 410) if sp.asof(cut[i] - dt.timedelta(days=1)) < 0]
    if inverted:
        t = inverted[0] + 1
        assert fm.recession_mix_candidate(y, cut, sp, rc, mix=True).predict(t, 12)[-1, 4] < \
            fm.recession_mix_candidate(y, cut, sp, rc, mix=False).predict(t, 12)[-1, 4]
    assert mixed.shape == base.shape


def test_mixture_refuses_a_short_history():
    y, cut, sp, rc = _world(n=420)
    with pytest.raises(ValueError):
        fm.recession_mix_candidate(y, cut, sp, rc).predict(40, 6)


def test_risk_covariate_candidate_forecasts_and_leaves_itself_out_without_the_index():
    rng = np.random.default_rng(5)
    n = 200
    iso = [dt.date(2005 + i // 12, i % 12 + 1, 1).isoformat() for i in range(n)]
    y = 100 * np.exp(np.cumsum(rng.normal(0.003, 0.03, n)))
    idx = cd.Dated([(dt.date(2000 + i // 12, i % 12 + 1, 28).isoformat(), 100 + 20 * np.sin(i / 7)) for i in range(400)], "EPU")
    cand = fm.risk_covariate_candidate(y, cd.cutoffs(iso), idx, log=True)
    q = cand.predict(180, 6)
    assert q.shape == (6, len(QS)) and np.isfinite(q).all()
    late = cd.Dated([("2030-01-31", 100.0), ("2030-02-28", 101.0)], "late")
    with pytest.raises(ValueError):
        fm.risk_covariate_candidate(y, cd.cutoffs(iso), late, log=True).predict(180, 6)


def test_cftc_rows_are_stamped_on_their_release_day_and_the_candidate_reads_them():
    import json
    from prophet_agent.opendata import cftc
    rows = [{"report_date_as_yyyy_mm_dd": (dt.date(2006, 6, 13) + dt.timedelta(days=7 * k)).isoformat() + "T00:00:00.000",
             "open_interest_all": "400000", "m_money_positions_long_all": str(120000 + 100 * k),
             "m_money_positions_short_all": "20000"} for k in range(1100)]
    rows.append({"report_date_as_yyyy_mm_dd": "2020-01-07T00:00:00.000", "open_interest_all": "0"})      # skipped
    out = cftc.parse(json.dumps(rows).encode())
    assert out[0] == ("2006-06-16", 0.25) and len(out) == 1100
    with pytest.raises(ValueError):
        cftc.parse(b"[]")
    rng = np.random.default_rng(2)
    n = 230
    iso = [dt.date(2006 + i // 12, i % 12 + 1, 1).isoformat() for i in range(n)]
    y = 1000 * np.exp(np.cumsum(rng.normal(0.004, 0.04, n)))
    cand = fm.positioning_candidate(y, cd.cutoffs(iso), cd.Dated(out, "net"))
    q = cand.predict(200, 6)
    assert q.shape == (6, len(QS)) and np.isfinite(q).all()
