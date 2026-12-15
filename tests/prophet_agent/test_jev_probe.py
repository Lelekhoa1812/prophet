"""The Jev probe's measures and verdicts, on a fake model (nothing here reaches the vendor)."""
from __future__ import annotations

from prophet_agent.jev import client as jev
from prophet_agent.jev import probe


def _result(answers, model="m", ms=100):
    return jev.JevResult(model, answers, 10, 1, "req", ms, 1, "h")


def fake_model(*, noul_bias=0.0, noul_sum=1.0, bias_first=0.0, favour_a=0.0, noise=0.0, version_shift=0.0, negation_gap=0.0, insensitive=False):
    """A fake asker whose yes-probability follows the state, with knobs to inject each fault the probe looks for."""
    counter = {"n": 0}

    def level(state):
        if insensitive:
            return 0.4
        return {"hawkish": 0.7, "dovish": 0.05, "split": 0.4, "irrelevant": 0.25}.get(
            next((k for k, v in probe.STATES.items() if v == state), ""), 0.38)

    def asker(model, state, questions):
        counter["n"] += 1
        if len(questions) == 3 and all("wins the final" in q["instructions"] for q in questions.values()):
            vals = {n: round(noul_sum / 3 + (noul_bias if "Team A" in q["instructions"] else -noul_bias / 2), 3)
                    for n, q in questions.items()}
            return _result({n: jev.Answer("noul", v) for n, v in vals.items()})
        (name, q), = questions.items()
        if q["type"] == "noul":
            p = level(state) + (version_shift if model == "jev-1.13.0" else 0.0) + noise * ((counter["n"] % 3) - 1)
            if "not raise" in q["instructions"]:
                p = 1.0 - level(state) + negation_gap
            return _result({name: jev.Answer("noul", round(min(max(p, 0.0), 1.0), 3))})
        keys = list(q["criteria"])
        probs = {k: 1 / 3 for k in keys}
        probs[keys[0]] += bias_first                  # a favoured place in the list
        for k in keys[1:]:
            probs[k] -= bias_first / 2
        probs["a"] += favour_a                        # a favoured option name, wherever it is listed
        for k in ("b", "c"):
            probs[k] -= favour_a / 2
        return _result({name: jev.Answer("choice", keys[0], 0.5, probs)})
    return asker


def test_an_unbiased_stable_model_passes_every_verdict():
    got = probe.measure(fake_model())
    assert all(got["verdicts"].values()), got["verdicts"]
    assert got["order_bias"]["max_team_deviation"] == 0.0 and got["repeat"]["sd"] == 0.0


def test_each_injected_fault_trips_its_own_verdict():
    cases = {
        "position_unbiased": fake_model(bias_first=0.3),
        "label_unbiased": fake_model(favour_a=0.3),
        "per_outcome_noul_unbiased": fake_model(noul_bias=0.3),
        "per_outcome_noul_sums_near_one": fake_model(noul_sum=1.6),
        "repeat_stable": fake_model(noise=0.2),
        "versions_agree": fake_model(version_shift=0.2),
        "negation_consistent": fake_model(negation_gap=0.3),
        "state_sensitive": fake_model(insensitive=True),
    }
    for name, asker in cases.items():
        verdicts = probe.measure(asker)["verdicts"]
        assert verdicts[name] is False, name


def test_the_thresholds_are_fixed_numbers_in_the_record():
    got = probe.measure(fake_model())
    assert got["limits"] == probe.LIMITS and got["model"] == jev.DEFAULT_MODEL
    assert got["versions"]["jev-1.13.0"] is not None


def test_dry_run_says_what_it_would_do_and_calls_nothing(capsys):
    assert probe.main(["x", "--dry-run"]) == 0
    assert "synthetic only" in capsys.readouterr().out


def test_it_refuses_to_run_unconfigured(capsys):
    assert probe.main(["x"]) == 2          # conftest switches Jev off
