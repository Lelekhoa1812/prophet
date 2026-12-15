"""jev_check_claims and jev_rank_passages: off by default, validated arguments, advisory results, a vendor fault is not a failure."""
from __future__ import annotations

import pytest

from prophet_agent import jev
from prophet_agent.jev import slots
from prophet_agent.runtime.runner import ArgumentRejected
from prophet_agent.tools import default_tools, jev_tools

PASSAGE = "The cash rate target was held at 3.60% on 4 November. Inflation was 3.8% in the year to September."


def fake_ask(scores=None, fail_on=None):
    calls = []

    def ask(state, questions, *, data_class, **_):
        calls.append((state, questions, data_class))
        if fail_on is not None and len(calls) == fail_on:
            raise jev.JevError("down", code="overloaded")
        out = {}
        for name, q in questions.items():
            value = (scores or {}).get(name, 0.9 if "3.60%" in q["instructions"] or "cash rate" in state else 0.1)
            out[name] = jev.Answer("noul", value)
        return jev.JevResult("jev-1.14.0", out, 10, 1, "rid", 5, 1, f"h{len(calls)}")
    ask.calls = calls
    return ask


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("PROPHET_JEV_TOOLS", "1")
    monkeypatch.setenv("JEV_TYPESAFE_API_KEY", "test-key-not-real")


def test_off_by_default_even_with_a_key(monkeypatch):
    monkeypatch.delenv("PROPHET_JEV_TOOLS", raising=False)
    monkeypatch.setenv("JEV_TYPESAFE_API_KEY", "test-key-not-real")
    monkeypatch.setattr(jev.client, "load_dotenv_values", lambda: {})
    assert not jev_tools.enabled() and jev_tools.jev_tool_pairs() == []
    assert "jev_check_claims" not in default_tools() and "jev_rank_passages" not in default_tools()


def test_on_only_with_the_switch_and_a_key(on, monkeypatch):
    assert jev_tools.enabled()
    tools = default_tools()
    assert {"jev_check_claims", "jev_rank_passages"} <= set(tools)
    assert tools["jev_check_claims"].idempotent and "Arguments (use these names only)" in tools["jev_check_claims"].doc
    monkeypatch.setattr(jev.client, "load_dotenv_values", lambda: {})
    monkeypatch.delenv("JEV_TYPESAFE_API_KEY")
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert not jev_tools.enabled()


@pytest.mark.parametrize("args", [
    "text", {}, {"passage": "short", "claims": ["The cash rate was held at 3.60%."]},
    {"passage": PASSAGE, "claims": []}, {"passage": PASSAGE, "claims": ["x"]}, {"passage": PASSAGE, "claims": [1]},
    {"passage": PASSAGE, "claims": ["a claim long enough"] * 21}, {"passage": PASSAGE, "claims": ["a claim long enough"], "x": 1},
    {"passage": "p" * 90_000, "claims": ["a claim long enough"]},
])
def test_check_claims_rejects_bad_arguments(args):
    with pytest.raises(ArgumentRejected):
        jev_tools._check_claims(args, "k")


@pytest.mark.parametrize("args", [
    "q", {}, {"question": "short", "passages": [PASSAGE, PASSAGE]}, {"question": "What is the cash rate target?", "passages": [PASSAGE]},
    {"question": "What is the cash rate target?", "passages": [PASSAGE] * 26},
    {"question": "What is the cash rate target?", "passages": [PASSAGE, "q" * 7000]},
    {"question": "What is the cash rate target?", "passages": [PASSAGE, 5]}, {"question": "What is the cash rate target?", "passages": [PASSAGE, PASSAGE], "k": 3},
])
def test_rank_passages_rejects_bad_arguments(args):
    with pytest.raises(ArgumentRejected):
        jev_tools._rank_passages(args, "k")


def test_check_claims_returns_one_probability_per_claim_and_the_advice(monkeypatch):
    ask = fake_ask(scores={"c0": 0.9, "c1": 0.1})
    monkeypatch.setattr(jev.client, "ask", ask)
    out = jev_tools._check_claims({"passage": PASSAGE, "claims": ["The cash rate target was held at 3.60%.", "Inflation was 9.9% last year."]}, "k")
    assert out["available"] and out["scores"] == [0.9, 0.1] and out["model"] == "jev-1.14.0" and "advisory only" in out["advice"]
    assert ask.calls[0][2] == "public" and list(ask.calls[0][1]) == ["c0", "c1"]
    assert ask.calls[0][1]["c0"]["instructions"] == slots.SUPPORT.format(claim="The cash rate target was held at 3.60%.")


def test_rank_passages_orders_best_first_with_stable_ties_and_one_request_per_passage(monkeypatch):
    ask = fake_ask(); monkeypatch.setattr(jev.client, "ask", ask)
    ps = ["Football results from the weekend and weather in the north of England today, nothing else.", PASSAGE,
          "More football results from the weekend and weather in the north of England today, nothing more."]
    out = jev_tools._rank_passages({"question": "What is the cash rate target?", "passages": ps}, "k")
    assert out["available"] and out["order"][0] == 1 and out["order"][1:] == [0, 2] and len(ask.calls) == 3


def test_a_vendor_fault_is_a_result_not_a_failure_and_a_partial_ranking_is_withheld(monkeypatch):
    monkeypatch.setattr(jev.client, "ask", fake_ask(fail_on=1))
    out = jev_tools._check_claims({"passage": PASSAGE, "claims": ["The cash rate target was held at 3.60%."]}, "k")
    assert out == {**out, "available": False, "reason": "overloaded", "scores": None}
    monkeypatch.setattr(jev.client, "ask", fake_ask(fail_on=2))
    out = jev_tools._rank_passages({"question": "What is the cash rate target?", "passages": [PASSAGE] * 3}, "k")
    assert out["available"] is False and out["order"] is None and out["failed"] >= 1


def test_results_are_json_plain_so_the_ledger_can_store_and_replay_them(monkeypatch):
    import json
    monkeypatch.setattr(jev.client, "ask", fake_ask())
    from prophet_agent.runtime.runner import to_json_value
    out = jev_tools._check_claims({"passage": PASSAGE, "claims": ["The cash rate target was held at 3.60%."]}, "k")
    assert json.loads(json.dumps(to_json_value(out))) == to_json_value(out)


def test_only_the_exact_value_one_switches_the_tools_on(monkeypatch):
    monkeypatch.setenv("JEV_TYPESAFE_API_KEY", "test-key-not-real")
    monkeypatch.setattr(jev.client, "load_dotenv_values", lambda: {})
    for value in ("true", "yes", "2", "on", ""):
        monkeypatch.setenv("PROPHET_JEV_TOOLS", value)
        assert not jev_tools.enabled(), value


def test_the_measured_question_wording_is_pinned_because_changing_it_voids_the_experiments():
    assert slots.SUPPORT == 'The passage states: "{claim}"'
    assert slots.RELEVANCE == "The passage contains a figure that directly answers this question: {question}"


def test_seeded_fuzz_ranking_is_always_a_permutation_sorted_by_score_with_input_order_on_ties(monkeypatch):
    import random
    rng = random.Random(20261215)
    for _ in range(60):
        n = rng.randint(2, slots.MAX_PASSAGES)
        values = [rng.choice([0.0, 0.1, 0.5, 0.5, 0.9, 1.0]) for _ in range(n)]
        passages = [f"passage number {i} " + "x" * 40 for i in range(n)]

        def ask(state, questions, *, data_class, **_):
            i = int(state.split()[2])
            return jev.JevResult("m", {"q": jev.Answer("noul", values[i])}, 1, 1, "r", 1, 1, "h")
        out = slots.rank_passages("What is the figure?", passages, ask=ask)
        order = out["order"]
        assert sorted(order) == list(range(n)) and out["scores"] == values
        assert all((values[a], -a) >= (values[b], -b) for a, b in zip(order, order[1:]))


def test_seeded_fuzz_nothing_secret_shaped_reaches_the_wire_in_any_nested_position():
    import random
    rng = random.Random(7)
    secrets = ["nvapi-AbCdEf0123456789xyz", "sk-fr-abcdef0123456789", "person@example.org", "Bearer abcdefghijklmnop0123456789"]
    for _ in range(80):
        depth = [rng.choice(secrets) + " tail", {"k": [rng.choice(secrets), {"z": "ok " + rng.choice(secrets)}]}, "plain"]
        got, n = jev.client.scrub({"a": depth, rng.choice(secrets): "v"})
        text = repr(got)
        assert not any(s.split()[-1] in text for s in secrets) and n >= 3
