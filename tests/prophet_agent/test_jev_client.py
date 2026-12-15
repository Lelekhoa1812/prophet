"""The Jev client: the egress guard, the pinned model, the budget, retries, cooling, key hygiene and local answer checking.

Every test runs on a fake transport; nothing here reaches the vendor (conftest sets PROPHET_JEV_TOOLS=0 and tests switch it on).
"""
from __future__ import annotations

import json
import random

import pytest

from prophet_agent.jev import client as jev
from prophet_agent.jev import JevError, choice, noul, score

KEY = "jev-test-key-not-real-0123456789"
STATE = "The policy rate is 4.85% after five rises this year. Inflation is 4.9%."


@pytest.fixture()
def wire(monkeypatch, tmp_path):
    """Jev switched on with a fake transport. ``calls`` records (url, headers, body); ``script`` is a list of responses consumed in
    order, each a (status, headers, body) tuple or an exception to raise; the last one repeats."""
    monkeypatch.setenv("PROPHET_JEV_TOOLS", "1")
    monkeypatch.setenv("JEV_TYPESAFE_API_KEY", KEY)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("PROPHET_JEV_MODEL", raising=False)
    monkeypatch.delenv("PROPHET_JEV_PER_DAY", raising=False)
    monkeypatch.setattr(jev, "budget_path", lambda: tmp_path / "budget.json")
    monkeypatch.setattr(jev, "load_dotenv_values", lambda *a, **k: {})
    jev.reset()
    calls: list = []
    script: list = []

    def transport(url, headers, body, timeout):
        calls.append((url, headers, body))
        item = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(item, BaseException):
            raise item
        return item

    class W:
        pass

    w = W()
    w.calls, w.script, w.transport = calls, script, transport
    w.sleeps = []
    w.sleep = w.sleeps.append
    yield w
    jev.reset()


def ok(answers, model="jev-1.14.0", headers=None):
    body = {"model": model, "answers": answers, "usage": {"input_tokens": 120, "output_tokens": 9}}
    return 200, headers or {"x-typesafe-request-id": "req_test"}, json.dumps(body).encode()


def err(status, detail, headers=None):
    return status, headers or {}, json.dumps({"detail": detail}).encode()


QUESTIONS = {
    "cut": noul("The central bank will cut at the next meeting."),
    "move": choice("What will it do?", {"hike": "raise", "hold": "hold", "cut": "lower"}),
    "stance": score("How hawkish?", ["dovish", "neutral", "hawkish"]),
}
GOOD = {
    "cut": {"type": "noul", "noul": 0.07},
    "move": {"type": "choice", "choice": "hold", "confidence": 0.8, "probabilities": {"hike": 0.1, "hold": 0.85, "cut": 0.05}},
    "stance": {"type": "score", "score": 1.3, "confidence": 0.5, "legend": {"0": "dovish", "1": "neutral", "2": "hawkish"},
               "probabilities": {"0": 0.05, "1": 0.6, "2": 0.35}},
}


def ask(w, **kw):
    kw.setdefault("data_class", "synthetic")
    kw.setdefault("transport", w.transport)
    kw.setdefault("sleep", w.sleep)
    return jev.ask(STATE, QUESTIONS, **kw)


def test_all_three_question_types_are_parsed_and_the_request_is_exactly_what_the_api_takes(wire):
    wire.script.append(ok(GOOD))
    got = ask(wire)
    assert got.model == "jev-1.14.0" and got.attempts == 1 and got.request_id == "req_test"
    assert got.answers["cut"].value == 0.07 and got.answers["cut"].kind == "noul"
    assert got.answers["move"].value == "hold" and got.answers["move"].probabilities["hold"] == 0.85
    assert got.answers["stance"].value == 1.3 and got.answers["stance"].confidence == 0.5
    url, headers, body = wire.calls[0]
    assert url == "https://api.typesafe.ai/v1/systemone"
    assert headers["Authorization"] == f"Bearer {KEY}"
    sent = json.loads(body)
    assert set(sent) == {"model", "state", "questions"}
    assert sent["model"] == "jev-1.14.0"            # pinned: the default is a version, never an alias
    assert sent["questions"]["move"]["criteria"] == {"hike": "raise", "hold": "hold", "cut": "lower"}
    assert got.to_dict()["answers"]["cut"]["value"] == 0.07


def test_only_public_or_synthetic_data_may_be_sent(wire):
    wire.script.append(ok(GOOD))
    for bad in ("", "private", "upload", None, "PUBLIC"):
        with pytest.raises(JevError) as caught:
            ask(wire, data_class=bad)
        assert caught.value.code == "egress_refused"
    assert wire.calls == []
    ask(wire, data_class="public")
    assert len(wire.calls) == 1


def test_it_is_off_without_a_key_and_when_switched_off(wire, monkeypatch):
    monkeypatch.delenv("JEV_TYPESAFE_API_KEY")
    with pytest.raises(JevError) as caught:
        ask(wire)
    assert caught.value.code == "not_configured" and wire.calls == []
    monkeypatch.setenv("TYPESAFE_API_KEY", KEY)           # the vendor's own variable name works too
    wire.script.append(ok(GOOD))
    ask(wire)
    monkeypatch.setenv("PROPHET_JEV_TOOLS", "0")
    with pytest.raises(JevError) as caught:
        ask(wire)
    assert caught.value.code == "not_configured"


def test_the_key_and_the_request_text_never_reach_an_error(wire):
    wire.script.append(err(401, {"error_type": "authentication_error", "message": f"bad key {KEY}"}))
    with pytest.raises(JevError) as caught:
        ask(wire)
    assert KEY not in str(caught.value) and caught.value.code == "auth"
    jev.reset()
    echoed = [{"type": "missing", "loc": ["body", "questions"], "msg": "Field required",
               "input": json.dumps({"state": STATE, "secret": "do not leak"})}]
    wire.script[:] = [err(422, echoed)]
    with pytest.raises(JevError) as caught:
        ask(wire)
    text = str(caught.value)
    assert "do not leak" not in text and STATE not in text
    assert "body.questions" in text and "Field required" in text


def test_a_rate_limit_is_retried_after_the_wait_it_asked_for_and_every_attempt_is_counted(wire):
    wire.script[:] = [err(429, {"error_type": "rate_limit"}, {"Retry-After": "3"}), ok(GOOD)]
    got = ask(wire, retries=1)
    assert got.attempts == 2 and wire.sleeps == [3.0]
    assert jev.usage()["calls"] == 2 and jev.usage()["input_tokens"] == 120


def test_a_failure_after_the_retries_rests_the_client_and_the_next_call_never_reaches_the_vendor(wire):
    wire.script[:] = [err(529, {"error_type": "overloaded"})]
    with pytest.raises(JevError) as caught:
        ask(wire, retries=1)
    assert caught.value.code == "overloaded" and len(wire.calls) == 2
    with pytest.raises(JevError) as caught:
        ask(wire)
    assert caught.value.code == "cooling" and len(wire.calls) == 2


def test_a_refused_key_rests_for_an_hour_and_is_never_retried(wire):
    wire.script[:] = [err(401, {"error_type": "authentication_error", "message": "no"})]
    with pytest.raises(JevError):
        ask(wire, retries=3)
    assert len(wire.calls) == 1 and jev.cooling_left() > 3500


def test_the_daily_budget_stops_calls_before_they_are_sent(wire, monkeypatch):
    monkeypatch.setenv("PROPHET_JEV_PER_DAY", "2")
    wire.script.append(ok(GOOD))
    ask(wire)
    ask(wire)
    with pytest.raises(JevError) as caught:
        ask(wire)
    assert caught.value.code == "budget_spent" and len(wire.calls) == 2


def test_a_bad_request_is_not_retried_and_does_not_rest_the_client(wire):
    wire.script[:] = [err(400, {"error_type": "api_usage_error", "message": "Unknown model: x"})]
    with pytest.raises(JevError) as caught:
        ask(wire, retries=3)
    assert caught.value.code == "bad_request" and len(wire.calls) == 1 and jev.cooling_left() == 0


@pytest.mark.parametrize("fault", [
    RuntimeError("boom"), TimeoutError("slow"), ConnectionResetError("reset"), json.JSONDecodeError("x", "y", 0),
])
def test_any_fault_in_the_transport_is_a_network_error_and_never_a_crash(wire, fault):
    wire.script[:] = [fault]
    with pytest.raises(JevError) as caught:
        ask(wire, retries=0)
    assert caught.value.code == "network" and "boom" not in str(caught.value)


@pytest.mark.parametrize("status,code", [(500, "server"), (502, "server"), (413, "too_large"), (404, "bad_request")])
def test_status_codes_map_to_stable_error_codes(wire, status, code):
    wire.script[:] = [(status, {}, b"<html>nope</html>")]
    with pytest.raises(JevError) as caught:
        ask(wire, retries=0)
    assert caught.value.code == code and caught.value.status == status


def test_a_200_that_is_not_json_is_bad_body(wire):
    wire.script[:] = [(200, {}, b"<html>maintenance</html>")]
    with pytest.raises(JevError) as caught:
        ask(wire, retries=0)
    assert caught.value.code == "bad_body"


def _mutations():
    def with_(path, value):
        def apply(a):
            node = a
            for step in path[:-1]:
                node = node[step]
            node[path[-1]] = value
            return a
        return apply
    return {
        "noul above 1": with_(("cut", "noul"), 1.2),
        "noul negative": with_(("cut", "noul"), -0.1),
        "noul text": with_(("cut", "noul"), "0.07"),
        "noul bool": with_(("cut", "noul"), True),
        "noul nan": with_(("cut", "noul"), float("nan")),
        "wrong type tag": with_(("cut", "type"), "score"),
        "choice not offered": with_(("move", "choice"), "panic"),
        "probabilities not summing": with_(("move", "probabilities"), {"hike": 0.1, "hold": 0.2, "cut": 0.1}),
        "probability for an unknown option": with_(("move", "probabilities"), {"hike": 0.5, "hold": 0.4, "panic": 0.1}),
        "no probabilities": with_(("move", "probabilities"), {}),
        "confidence above 1": with_(("move", "confidence"), 1.5),
        "score outside levels": with_(("stance", "score"), 7.0),
        "score not its own mean": with_(("stance", "score"), 0.2),
        "score probabilities for a missing level": with_(("stance", "probabilities"), {"0": 0.5, "1": 0.3, "9": 0.2}),
        "answer is not an object": with_(("stance",), "high"),
    }


@pytest.mark.parametrize("name", sorted(_mutations()))
def test_a_malformed_answer_is_bad_shape_and_never_a_usable_number(wire, name):
    answers = json.loads(json.dumps(GOOD))
    answers = _mutations()[name](answers)
    wire.script[:] = [ok(answers)]
    with pytest.raises(JevError) as caught:
        ask(wire, retries=0)
    assert caught.value.code == "bad_shape"


def test_the_response_must_answer_exactly_the_questions_asked(wire):
    missing = {k: v for k, v in GOOD.items() if k != "move"}
    extra = {**GOOD, "surprise": {"type": "noul", "noul": 0.5}}
    for answers in (missing, extra):
        wire.script[:] = [ok(answers)]
        with pytest.raises(JevError) as caught:
            ask(wire, retries=0)
        assert caught.value.code == "bad_shape"
    wire.script[:] = [(200, {}, json.dumps({"answers": GOOD, "usage": {}}).encode())]   # no model named
    with pytest.raises(JevError) as caught:
        ask(wire, retries=0)
    assert caught.value.code == "bad_shape"
    wire.script[:] = [(200, {}, b"[1, 2]")]
    with pytest.raises(JevError) as caught:
        ask(wire, retries=0)
    assert caught.value.code == "bad_shape"


def test_the_model_is_the_pinned_default_unless_the_caller_or_the_environment_says_otherwise(wire, monkeypatch):
    wire.script.append(ok(GOOD, model="jev-1.13.0"))
    ask(wire, model="jev-1.13.0")
    assert json.loads(wire.calls[-1][2])["model"] == "jev-1.13.0"
    monkeypatch.setenv("PROPHET_JEV_MODEL", "jev-preview")
    ask(wire)
    assert json.loads(wire.calls[-1][2])["model"] == "jev-preview"
    assert jev.DEFAULT_MODEL not in ("jev-latest", "jev-preview")      # an alias would move under a replay


def test_question_builders_refuse_what_the_api_would_refuse():
    with pytest.raises(JevError):
        choice("x", {})
    with pytest.raises(JevError):
        choice("x", {"": "blank name"})
    with pytest.raises(JevError):
        choice("x", {f"o{i}": "d" for i in range(256)})
    with pytest.raises(JevError):
        score("x", [])
    with pytest.raises(JevError):
        score("x", [f"l{i}" for i in range(11)])
    with pytest.raises(JevError):
        noul("   ")
    assert noul("x", true="a", false="b")["criteria"] == {"true": "a", "false": "b"}
    assert choice("x", {f"o{i}": "d" for i in range(255)})["type"] == "choice"


def test_a_bad_call_is_refused_before_it_is_sent(wire):
    wire.script.append(ok(GOOD))
    with pytest.raises(JevError) as caught:
        jev.ask(STATE, {}, data_class="synthetic", transport=wire.transport)
    assert caught.value.code == "bad_request"
    with pytest.raises(JevError):
        jev.ask(STATE, {"bad name!": noul("x")}, data_class="synthetic", transport=wire.transport)
    with pytest.raises(JevError):
        jev.ask(STATE, {"q": {"type": "box"}}, data_class="synthetic", transport=wire.transport)
    with pytest.raises(JevError) as caught:
        jev.ask("x" * (jev.MAX_STATE_CHARS + 1), {"q": noul("x")}, data_class="synthetic", transport=wire.transport)
    assert caught.value.code == "too_large"
    with pytest.raises(JevError):
        jev.ask({"set": {1, 2}}, {"q": noul("x")}, data_class="synthetic", transport=wire.transport)
    assert wire.calls == []


def test_the_request_hash_is_stable_and_changes_with_anything_that_was_asked():
    q = {"q": noul("x")}
    a = jev.request_hash("jev-1.14.0", "s", q)
    assert a == jev.request_hash("jev-1.14.0", "s", {"q": noul("x")})
    assert a != jev.request_hash("jev-1.13.0", "s", q)
    assert a != jev.request_hash("jev-1.14.0", "s2", q)
    assert a != jev.request_hash("jev-1.14.0", "s", {"q": noul("y")})


def _random_valid(rng):
    """A valid choice or score answer with probabilities rounded to two places, as the vendor returns them."""
    n = rng.randint(1, 8)
    raw = [rng.random() ** rng.choice((1, 3)) for _ in range(n)]
    total = sum(raw)
    probs = [round(x / total, 2) for x in raw]
    probs[probs.index(max(probs))] = round(probs[probs.index(max(probs))] + (1.0 - sum(probs)), 2)
    return probs


def test_random_valid_answers_are_accepted_and_random_corruptions_never_escape_as_other_errors(wire):
    rng = random.Random(20261215)
    garbage = [None, "x", -1, 2.5, [], {}, float("inf"), True, {"a": 1}]
    for _ in range(300):
        probs = _random_valid(rng)
        options = {f"o{i}": f"option {i}" for i in range(len(probs))}
        questions = {"c": choice("pick", options), "s": score("rate", [f"l{i}" for i in range(len(probs))])}
        chosen = max(range(len(probs)), key=lambda i: probs[i])
        mean = sum(i * p for i, p in enumerate(probs))
        answers = {"c": {"type": "choice", "choice": f"o{chosen}", "confidence": round(rng.random(), 2),
                         "probabilities": {f"o{i}": p for i, p in enumerate(probs)}},
                   "s": {"type": "score", "score": round(mean, 2), "confidence": round(rng.random(), 2),
                         "probabilities": {str(i): p for i, p in enumerate(probs)}}}
        wire.script[:] = [ok(answers)]
        jev.reset()
        got = jev.ask("state", questions, data_class="synthetic", transport=wire.transport, retries=0, sleep=wire.sleep)
        assert got.answers["c"].value == f"o{chosen}"
        corrupted = json.loads(json.dumps(answers))
        target = rng.choice(("c", "s"))
        field = rng.choice(sorted(corrupted[target]))
        corrupted[target][field] = rng.choice(garbage)
        wire.script[:] = [ok(corrupted)]
        jev.reset()
        try:
            jev.ask("state", questions, data_class="synthetic", transport=wire.transport, retries=0, sleep=wire.sleep)
        except JevError as exc:
            assert exc.code == "bad_shape"


def test_owner_approved_data_needs_its_switch(wire, monkeypatch):
    wire.script.append(ok(GOOD))
    with pytest.raises(JevError) as caught:
        ask(wire, data_class="owner_approved")
    assert caught.value.code == "egress_refused" and wire.calls == []
    monkeypatch.setenv("PROPHET_JEV_ALLOW_INTERNAL", "1")
    ask(wire, data_class="owner_approved")
    assert len(wire.calls) == 1


def test_keys_tokens_and_email_addresses_are_replaced_before_anything_is_sent_whatever_the_class(wire):
    wire.script.append(ok(GOOD))
    state = {"note": f"contact liam.le@example.com about nvapi-AbCdEf0123456789xyz and sk-fr-abcdef0123456789",
             "auth": f"Authorization: Bearer abcdefghijklmnop0123456789", "own": f"the key {KEY} itself",
             "nested": ["a@b.co", {"deep": "fine text"}]}
    got = jev.ask(state, QUESTIONS, data_class="public", transport=wire.transport, sleep=wire.sleep)
    sent = wire.calls[0][2].decode()
    for secret in ("liam.le@example.com", "nvapi-AbCdEf0123456789xyz", "sk-fr-abcdef0123456789", "abcdefghijklmnop0123456789", KEY, "a@b.co"):
        assert secret not in sent, secret
    assert "fine text" in sent and sent.count("<redacted>") == got.scrubbed == 6


def test_the_hash_is_of_what_was_sent_so_two_secrets_do_not_make_two_requests(wire):
    wire.script.append(ok(GOOD))
    a = jev.ask("mail a@b.co now", QUESTIONS, data_class="public", transport=wire.transport, sleep=wire.sleep)
    b = jev.ask("mail c@d.co now", QUESTIONS, data_class="public", transport=wire.transport, sleep=wire.sleep)
    assert a.request_hash == b.request_hash


def test_scrub_leaves_ordinary_text_numbers_and_structure_alone():
    value = {"a": ["The rate is 4.85% and sk-short is not a key", 3, None, True], "b": {"c": "ok"}}
    got, n = jev.scrub(value)
    assert got == value and n == 0
