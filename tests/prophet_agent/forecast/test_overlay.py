"""Mission 11: the bounded analyst overlay (synthetic values)."""
import numpy as np
import pytest

from prophet_agent.forecast import overlay as ov


def sig(direction="up", size=0.6):
    return ov.Signal("budget surprise", direction, size, "https://example.org/x", "2026-11-30", "fiscal_policy")


def test_cap_is_a_quarter_until_thirty_scored_and_can_never_rise_early():
    assert ov.cap_fraction(0, 0) == 0.25
    assert ov.cap_fraction(19, 19) == 0.25          # n < 30: cannot rise, however many wins
    assert ov.cap_fraction(29, 29) == 0.25


def test_cap_rises_on_a_long_winning_record_to_the_ceiling_and_never_beyond():
    c = ov.cap_fraction(60, 60)
    assert 0.25 < c <= ov.CAP_MAX
    assert ov.cap_fraction(400, 400) == pytest.approx(ov.CAP_MAX)


def test_cap_is_suspended_after_a_losing_record():
    assert ov.cap_fraction(2, 25) == 0.0
    assert ov.cap_fraction(8, 20) == 0.25 or ov.cap_fraction(8, 20) == 0.0   # borderline, never above base


def test_apply_is_bounded_by_cap_and_by_shrunk_size_and_labelled_judgement():
    centre = np.array([5.0, 5.0, 5.0]); hw = np.array([1.0, 2.0, 4.0])
    out = ov.apply(centre, hw, [sig("up", 1.0)])
    shift = np.array(out["shift"])
    assert out["label"] == "judgement" and out["cap"] == 0.25
    assert (shift <= 0.25 * hw + 1e-12).all() and (shift <= 0.5 * 1.0 * hw + 1e-12).all() and (shift > 0).all()
    small = ov.apply(centre, hw, [sig("up", 0.1)])
    assert np.allclose(small["shift"], 0.5 * 0.1 * hw)
    down = ov.apply(centre, hw, [sig("down", 1.0)])
    assert (np.array(down["adjusted"]) < centre).all()


def test_opposite_signals_net_out_and_a_suspended_cap_applies_nothing():
    out = ov.apply(np.array([1.0]), np.array([1.0]), [sig("up", 0.4), sig("down", 0.4)])
    assert out["direction"] == "none" and out["shift"] == [0.0]
    sus = ov.apply(np.array([1.0]), np.array([1.0]), [sig("up", 0.6)], record={"up": (2, 25)})
    assert sus["cap"] == 0.0 and sus["shift"] == [0.0]


def test_validation_rejects_bad_signals():
    for bad in (ov.Signal("", "up", 0.5, "https://x", "2026-11-30"), ov.Signal("s", "sideways", 0.5, "https://x", "2026-11-30"),
                ov.Signal("s", "up", 0.0, "https://x", "2026-11-30"), ov.Signal("s", "up", 1.5, "https://x", "2026-11-30"),
                ov.Signal("s", "up", 0.5, "no source", "2026-11-30"), ov.Signal("s", "up", 0.5, "https://x", "")):
        with pytest.raises(ValueError):
            ov.apply(np.array([1.0]), np.array([1.0]), [bad])
    with pytest.raises(ValueError):
        ov.apply(np.array([1.0, 2.0]), np.array([1.0]), [sig()])


def test_ledger_scores_only_passed_observed_adjustments_once_and_feeds_the_cap(tmp_path):
    led = ov.Ledger(tmp_path / "ledger.jsonl")
    adj = ov.apply(np.array([5.0, 5.0]), np.array([1.0, 1.0]), [sig("up", 1.0)])
    row = led.add("AURATE", "2026-11-30", ["2026-12-31", "2027-01-31"], adj)
    assert led.score("AURATE", {"2026-12-31": 5.2}, "2027-02-15") == []            # one outcome missing
    assert led.score("AURATE", {"2026-12-31": 5.2, "2027-01-31": 5.3}, "2027-01-15") == []   # not yet passed
    out = led.score("AURATE", {"2026-12-31": 5.2, "2027-01-31": 5.3}, "2027-02-15")
    assert len(out) == 1 and out[0]["helped"] is True and out[0]["adjustment_id"] == row["id"]
    assert led.score("AURATE", {"2026-12-31": 5.2, "2027-01-31": 5.3}, "2027-02-15") == []   # scored once
    assert led.scored("AURATE") == {"up": (1, 1), "down": (0, 0)}
    worse = led.add("AURATE", "2027-02-01", ["2027-03-31"], ov.apply(np.array([5.0]), np.array([1.0]), [sig("up", 1.0)]))
    led.score("AURATE", {"2027-03-31": 4.0}, "2027-04-10")
    assert led.scored("AURATE")["up"] == (1, 2) and worse["id"] != row["id"]


def test_ledger_refuses_a_date_count_that_does_not_match():
    import tempfile, pathlib
    led = ov.Ledger(pathlib.Path(tempfile.mkdtemp()) / "l.jsonl")
    with pytest.raises(ValueError):
        led.add("X", "2026-11-30", ["2026-12-31"], ov.apply(np.array([1.0, 2.0]), np.array([1.0, 1.0]), [sig()]))
