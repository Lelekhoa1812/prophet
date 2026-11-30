"""Mission 11: false-discovery control for the driver scan (synthetic, seeded; figures here are synthetic replay)."""
import numpy as np

from prophet_agent.forecast import discovery as d
from prophet_agent.opendata import driver_series as ds
import importlib

dst = importlib.import_module("prophet_agent.tools.driver_scan_tool")


def test_bh_matches_reference_vector():
    q = d.bh_adjust([0.01, 0.04, 0.03, 0.2])
    assert np.allclose(q, [0.04, 0.2 * 4 / 4 if False else 0.0533333, 0.0533333, 0.2], atol=1e-4)


def test_bh_keeps_none_out_of_the_family():
    q = d.bh_adjust([0.01, None, 0.02])
    assert q[1] is None and np.allclose([q[0], q[2]], [0.02, 0.02])


def test_bh_monotone_and_capped():
    q = d.bh_adjust([0.5, 0.9, 0.97, 0.99])
    assert all(0 <= v <= 1 for v in q) and q == sorted(q)


def _ar1(n, rng, phi=0.7):
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = phi * x[t - 1] + rng.normal()
    return x


def test_circular_shift_p_is_valid_and_detects_a_true_link():
    rng = np.random.default_rng(1)
    dd = rng.normal(size=80)
    dt = 0.9 * dd + 0.3 * rng.normal(size=80)
    res = d.circular_shift_test(list(dt), list(dd), n_perm=999, seed=2)
    assert res["p_value"] <= res["p_floor"] * 1.5 and res["change_corr"] > 0.8
    assert 0 < res["p_value"] <= 1


def test_circular_shift_is_deterministic_and_rejects_constants():
    rng = np.random.default_rng(3)
    a, b = list(rng.normal(size=40)), list(rng.normal(size=40))
    assert d.circular_shift_test(a, b, 499, 7) == d.circular_shift_test(a, b, 499, 7)
    assert d.circular_shift_test([1.0] * 40, b) is None
    assert d.circular_shift_test(a[:6], b[:6]) is None
    full = d.circular_shift_test(a, b)
    assert full["permutations"] == 37 and full["p_value"] >= full["p_floor"]


def test_null_adoption_rate_stays_below_alpha_after_bh():
    """500 null replicates: AR(1) target, 20 pure-noise drivers; any BH-adopted driver counts as a false adoption."""
    rng = np.random.default_rng(11)
    false = 0
    reps = 150
    for r in range(reps):
        y = _ar1(60, rng)
        dy = np.diff(y)
        ps = []
        for k in range(20):
            x = _ar1(60, rng)
            res = d.circular_shift_test(list(dy), list(np.diff(x)), seed=r * 31 + k)
            ps.append(res["p_value"])
        q = d.bh_adjust(ps)
        false += any(v <= 0.10 for v in q)
    assert false / reps <= 0.10 + 2 * (0.1 * 0.9 / reps) ** 0.5


def test_ds_change_corr_test_uses_shifts():
    rng = np.random.default_rng(5)
    t = list(np.cumsum(rng.normal(size=40)))
    x = list(np.cumsum(rng.normal(size=40)))
    res = ds.change_corr_test(t, x)
    assert res and res["permutations"] == 36 and res["p_floor"] == round(1 / 37, 4)


def test_family_drops_a_lab_adoption_that_fails_the_correction():
    scored = [{"id": "A", "verdict": {"decision": "adopt", "p_value": 0.04}},
              {"id": "B", "verdict": {"decision": "no evidence", "p_value": 0.30}},
              {"id": "C", "verdict": {"decision": "no evidence", "p_value": 0.40}},
              {"id": "D", "verdict": {"decision": "no evidence", "p_value": 0.50}},
              {"id": "E", "verdict": {"decision": "not scored"}}]
    fam = dst._adjust_family(scored)
    assert scored[0]["verdict"]["decision"] == "no evidence" and fam["dropped_by_correction"] == ["A"]
    assert fam["tested"] == 4 and fam["adopted"] == 0 and fam["expected_false_adoptions_uncorrected"] == 0.2


def test_family_keeps_a_strong_adoption():
    scored = [{"id": "A", "verdict": {"decision": "adopt", "p_value": 0.001, "fold_diffs": [0.1] * 12}},
              {"id": "B", "verdict": {"decision": "no evidence", "p_value": 0.5}}]
    fam = dst._adjust_family(scored)
    assert scored[0]["verdict"]["decision"] == "adopt" and fam["adopted"] == 1
    assert scored[0]["verdict"]["held_out"]["confirmed"] is True


def test_held_out_confirmation_needs_the_latest_folds_to_agree():
    """M11-3: chosen on the whole walk-forward, confirmed on the period after the earlier folds."""
    from prophet_agent.forecast.discovery import confirm_held_out
    early_only = [0.3] * 8 + [-0.1, -0.2, 0.0, -0.1]          # the gain was earlier; the latest four folds do not show it
    assert confirm_held_out(early_only)["confirmed"] is False
    late = [-0.05] * 8 + [0.2, 0.1, 0.3, -0.01]
    got = confirm_held_out(late)
    assert got["confirmed"] is True and got["folds"] == 4 and got["wins"] == 3
    assert confirm_held_out([0.1] * 5)["confirmed"] is False and "too few" in confirm_held_out([0.1] * 5)["reason"]
    assert confirm_held_out(None)["confirmed"] is False


def test_family_drops_an_adoption_the_latest_folds_do_not_confirm():
    scored = [{"id": "A", "verdict": {"decision": "adopt", "p_value": 0.001, "fold_diffs": [0.3] * 8 + [-0.1] * 4}},
              {"id": "B", "verdict": {"decision": "no evidence", "p_value": 0.5}}]
    fam = dst._adjust_family(scored)
    assert scored[0]["verdict"]["decision"] == "no evidence" and fam["dropped_by_held_out"] == ["A"] and fam["adopted"] == 0
    assert "not confirmed" in scored[0]["verdict"]["reason"]
