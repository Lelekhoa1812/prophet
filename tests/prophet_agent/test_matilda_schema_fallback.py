"""Matilda, 2026-12-04: a schema its decoder could not build came back as {"error": {"message": "upstream error"}} inside a 200
stream, on every key. The call ended as HTTP 502 and the mission checkpointed. These tests pin the three consequences: the
vendor's message is kept, strict decoding falls back to plain JSON mode for that call, and the fallback is remembered."""
from __future__ import annotations

import json
import logging

import httpx
import pytest

from prophet_agent.nim import NimClient
from prophet_agent.nim.errors import Exhausted
from prophet_agent.nim.providers import PROVIDERS
from prophet_agent.nim.transport import DEGRADED_S, _vendor_message

import random

KEYS = ("mc_live_AAAA1111", "mc_live_BBBB2222", "mc_live_CCCC3333")


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class NoShuffle(random.Random):
    def shuffle(self, x) -> None:
        return None


def raw_sse(*events: object) -> httpx.Response:
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


def answer(text: str = "served") -> httpx.Response:
    return raw_sse({"choices": [{"delta": {"content": text}, "finish_reason": None}]},
                   {"choices": [{"delta": {}, "finish_reason": "stop"}]})

SCHEMA = {"type": "object", "required": ["action"], "additionalProperties": False,
          "properties": {"action": {"type": "string", "enum": ["finish"]}}}
MSGS = [{"role": "user", "content": "plan"}]
UPSTREAM = {"error": {"message": "upstream error", "type": "server_error", "param": None, "code": None}}


def make(handler, provider="matilda"):
    clock = FakeClock()
    client = NimClient(list(KEYS), provider=PROVIDERS[provider], transport=httpx.MockTransport(handler), clock=clock,
                       sleep=clock.sleep, rng=NoShuffle())
    return client, clock


def strict_fails(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body.get("response_format", {}).get("type"))
        if body.get("response_format", {}).get("type") == "json_schema":
            return raw_sse(UPSTREAM)
        return answer('{"action": "finish"}')
    return handler


def test_unexplained_server_errors_on_strict_decoding_fall_back_to_plain_json():
    seen: list = []
    client, _ = make(strict_fails(seen))
    reply = client.complete(["matilda"], MSGS, schema=SCHEMA, schema_name="plan")
    assert json.loads(reply.text) == {"action": "finish"}
    assert seen == ["json_schema", "json_schema", "json_object"]


def test_the_fallback_is_remembered_so_the_next_call_skips_strict_decoding():
    seen: list = []
    client, clock = make(strict_fails(seen))
    client.complete(["matilda"], MSGS, schema=SCHEMA, schema_name="plan")
    seen.clear()
    client.complete(["matilda"], MSGS, schema=SCHEMA, schema_name="plan")
    assert seen == ["json_object"], "the second call goes straight to plain JSON mode"
    seen.clear()
    client.complete(["matilda"], MSGS, schema=SCHEMA, schema_name="other")
    assert seen[0] == "json_schema", "another schema is still tried strictly"
    clock.t += DEGRADED_S + 1
    seen.clear()
    client.complete(["matilda"], MSGS, schema=SCHEMA, schema_name="plan")
    assert seen[0] == "json_schema", "the memory expires and strict decoding is tried again"


def test_a_real_outage_still_ends_the_call_and_names_the_vendor_message():
    def handler(request: httpx.Request) -> httpx.Response:
        return raw_sse(UPSTREAM)
    client, _ = make(handler)
    with pytest.raises(Exhausted) as exc:
        client.complete(["matilda"], MSGS, schema=SCHEMA, schema_name="plan")
    assert "HTTP 502 (upstream error)" in str(exc.value)
    assert not client.degraded, "nothing is remembered when the plain request failed too"


def test_a_plain_http_502_is_also_kept_and_logged(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"error": {"message": "bad gateway from upstream"}})
    client, _ = make(handler)
    with caplog.at_level(logging.WARNING, logger="prophet.nim"), pytest.raises(Exhausted) as exc:
        client.complete(["matilda"], MSGS)
    assert "HTTP 502 (bad gateway from upstream)" in str(exc.value)
    assert any("server error body" in r.getMessage() for r in caplog.records)


def test_a_single_unexplained_error_does_not_change_the_shape():
    seen: list = []
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        seen.append(json.loads(request.content).get("response_format", {}).get("type"))
        return raw_sse(UPSTREAM) if calls["n"] == 1 else answer('{"action": "finish"}')
    client, _ = make(handler)
    client.complete(["matilda"], MSGS, schema=SCHEMA, schema_name="plan")
    assert seen == ["json_schema", "json_schema"], "one blip is a blip: strict decoding stays"
    assert not client.degraded


def test_a_prompt_mode_provider_and_tool_calls_are_untouched():
    # openrouter already asks for JSON in the prompt; tool calls never carry a response format.
    seen: list = []
    client, _ = make(lambda r: (seen.append("x"), httpx.Response(502, json=UPSTREAM))[1], provider="openrouter")
    with pytest.raises(Exhausted):
        client.complete(["nvidia/nemotron-3.5-super-vl:free"], MSGS, schema=SCHEMA, schema_name="plan")
    assert not client.degraded


@pytest.mark.parametrize("raw,expected", [
    ('{"error": {"message": "upstream error"}}', "upstream error"),
    ('{"error": "plain string"}', "plain string"),
    ('{"message": "top level"}', "top level"),
    ("Bad   gateway", "Bad gateway"),
    ("<html>502</html>", ""),
    ("", ""),
    (None, ""),
    ('{"error": {"code": 5}}', ""),
])
def test_vendor_message_reads_the_short_text_only(raw, expected):
    assert _vendor_message(raw) == expected


def test_vendor_message_never_carries_a_key():
    assert "nvapi-" not in _vendor_message('{"error": {"message": "bad key nvapi-ABCDEFGHIJKLMNOPQRSTUVWX1234"}}')


def test_matilda_declares_its_measured_allowance_cap():
    assert PROVIDERS["matilda"].max_tokens_cap == 32768


# -- the live schema probe (offline here: a mock server) -------------------------------------------------------------------

def test_probe_schemas_reports_a_schema_that_needed_the_fallback():
    from prophet_agent.nim.probe import probe_schemas

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        schema = body.get("response_format", {}).get("json_schema", {}).get("schema", {})
        if body.get("response_format", {}).get("type") == "json_schema" and "bad" in schema.get("properties", {}):
            return raw_sse(UPSTREAM)
        wants_bad = "bad" in schema.get("properties", {}) or "bad" in json.dumps(body["messages"])   # json_object: schema is in the prompt
        return answer('{"bad": "x"}' if wants_bad else '{"action": "finish"}')

    ok_schema = SCHEMA
    bad_schema = {"type": "object", "required": ["bad"], "additionalProperties": False,
                  "properties": {"bad": {"type": "string"}}}
    client, _ = make(handler)
    rows = probe_schemas(client, schemas={"fine": ok_schema, "refused": bad_schema})
    by = {r["schema"]: r for r in rows}
    assert by["fine"]["ok"] and by["fine"]["fell_back"] is False
    assert by["refused"]["ok"] and by["refused"]["fell_back"] is True and by["refused"]["schema_valid"] is True


def test_the_probe_knows_every_schema_the_platform_sends():
    from prophet_agent.nim.probe import platform_schemas
    names = set(platform_schemas())
    assert {"plan", "plan_nested", "eval", "sub_eval", "questions", "text_figures", "chart_axes"} <= names
