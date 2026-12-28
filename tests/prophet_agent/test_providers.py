"""Provider registry: key variables, endpoints, request shapes per provider, settings persistence and planner gating.

Offline only. No test calls a real provider; the HTTP layer is an httpx MockTransport.
"""
from __future__ import annotations

import json
import random

import httpx
import pytest

from prophet_agent.nim import NimClient
from prophet_agent.nim.providers import PROVIDERS, active_provider_name, load_provider_keys, planner_problem
from prophet_agent.nim.transport import _Opts, _Shape, build_body
from prophet_agent.settings import Settings, mask


def _sse(text: str) -> bytes:
    chunks = [{"choices": [{"delta": {"content": text}, "finish_reason": None}]},
              {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}]
    return ("".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n").encode()


def _clock():
    now = [0.0]
    return (lambda: now[0]), (lambda s: now.__setitem__(0, now[0] + s))


def test_key_variables_follow_the_brief():
    env = {"GOOGLE_API_KEY": "AIza-one,AIza-two", "GOOGLE_API_KEY_3": "AIza-three", "GOOGLE_API_KEY_1": "AIza-two",
           "ANTHROPIC_API_KEY": "sk-ant-1234567890", "ANTHROPIC_API_KEY_2": "sk-ant-NOT-READ",
           "MATILDA_API_KEY_1": "mat-key-111111", "OPENAI_API_KEY": "sk-openai-0000000"}
    assert load_provider_keys(PROVIDERS["gemini"], env) == ["AIza-one", "AIza-two", "AIza-three"]
    assert load_provider_keys(PROVIDERS["gemini"], {"GEMINI_API_KEY_2": "AIza-alias"}) == ["AIza-alias"], \
        "GEMINI_API_KEY_n is read too, the name the working .env and free-router use"
    assert load_provider_keys(PROVIDERS["claude"], env) == ["sk-ant-1234567890"], "Claude is a single key"
    assert load_provider_keys(PROVIDERS["matilda"], env) == ["mat-key-111111"]
    assert load_provider_keys(PROVIDERS["openai"], env) == ["sk-openai-0000000"]
    assert load_provider_keys(PROVIDERS["grok"], env) == []


def test_gemini_uses_the_openai_compatible_endpoint_and_the_verified_chain():
    gemini = PROVIDERS["gemini"]
    assert gemini.resolve_base_url({}) == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert gemini.models({}) == ("gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash",
                                 "gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
    assert not any(m.startswith("gemini-2.5") for m in gemini.models({})), "2.5 models were retired on 3 Nov 2026"
    assert gemini.probe_target({}) == "gemini-3.5-flash-lite", "a model that verified, so a 403 means the key"


def test_gemini_request_shape_uses_max_tokens_and_leaves_the_schema_to_the_prompt():
    schema = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
    opts = _Opts(thinking=False, max_tokens=500, schema=schema, schema_name="plan", tools=None)
    body = build_body("gemini-3.6-flash", [{"role": "user", "content": "hi"}], opts, _Shape("strict"),
                      PROVIDERS["gemini"])
    assert body["model"] == "gemini-3.6-flash" and body["stream"] is True
    assert body["max_tokens"] == 500 and "max_completion_tokens" not in body
    assert body["temperature"] == 0.2
    assert "chat_template_kwargs" not in body and "reasoning_effort" not in body, "NIM-only fields stay out"
    assert "response_format" not in body, "the schema travels in the prompt (see the free-form object test below)"


def test_gemini_client_sends_one_bearer_key_and_fails_over_past_a_rejected_key():
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization")
        seen.append((str(request.url), auth))
        if auth == "Bearer AIza-rejected-0000":
            return httpx.Response(403, json={"error": {"status": "PERMISSION_DENIED"}})
        return httpx.Response(200, content=_sse("pong"), headers={"content-type": "text/event-stream"})

    clock, sleep = _clock()
    client = NimClient(["AIza-rejected-0000", "AIza-good-1111"], provider=PROVIDERS["gemini"],
                       transport=httpx.MockTransport(handler), clock=clock, sleep=sleep)
    reply = client.complete(["gemini-3.6-flash"], [{"role": "user", "content": "hi"}])
    assert reply.text == "pong" and reply.key_slot in (1, 2)
    assert {url for url, _ in seen} == {"https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"}
    assert all(auth and auth.startswith("Bearer ") for _, auth in seen), "Gemini's OpenAI layer takes a Bearer key"
    assert ("Bearer AIza-good-1111") in {auth for _, auth in seen}, "the good key answered after the rejection"
    assert "AIza-" not in repr(client), "the client never shows key material"


def test_gemini_and_matilda_are_multi_key_and_the_others_are_not():
    assert PROVIDERS["gemini"].multi_key and PROVIDERS["matilda"].multi_key and PROVIDERS["nim"].multi_key
    for name in ("claude", "openai", "grok"):
        assert not PROVIDERS[name].multi_key


def test_request_shape_differs_only_where_the_vendor_differs():
    opts = _Opts(thinking=False, max_tokens=500, schema={"type": "object"}, schema_name="plan", tools=None)
    openai = build_body("gpt-5", [{"role": "user", "content": "hi"}], opts, _Shape("strict"), PROVIDERS["openai"])
    assert openai["max_completion_tokens"] == 500 and "max_tokens" not in openai
    assert "temperature" not in openai and "chat_template_kwargs" not in openai
    assert openai["response_format"]["type"] == "json_schema"

    claude = build_body("claude-sonnet-5-5", [{"role": "user", "content": "hi"}], opts, _Shape("strict"),
                        PROVIDERS["claude"])
    assert "response_format" not in claude, "Claude gets the schema in the prompt, checked locally"

    nim = build_body("nvidia/nemotron-3-ultra-550b-a55b", [{"role": "user", "content": "hi"}], opts,
                     _Shape("strict"), PROVIDERS["nim"])
    assert nim["chat_template_kwargs"] == {"enable_thinking": False}
    assert nim["max_tokens"] == 500 and nim["temperature"] == 0.2


def test_claude_and_openai_send_no_temperature_and_grok_keeps_the_default_shape():
    # Claude Sonnet 5.5 and later return 400 for any temperature below 1; GPT-6 pages say to omit it.
    opts = _Opts(thinking=False, max_tokens=300, schema=None, schema_name="x", tools=None)
    claude = build_body("claude-sonnet-5-5", [{"role": "user", "content": "hi"}], opts, _Shape("strict"),
                        PROVIDERS["claude"])
    assert "temperature" not in claude and claude["max_tokens"] == 300
    openai = build_body("gpt-6.2-astra", [{"role": "user", "content": "hi"}], opts, _Shape("strict"),
                        PROVIDERS["openai"])
    assert "temperature" not in openai and openai["max_completion_tokens"] == 300
    grok = build_body("grok-4.7", [{"role": "user", "content": "hi"}], opts, _Shape("strict"), PROVIDERS["grok"])
    assert grok["temperature"] == 0.2 and grok["stream"] is True


def test_verified_chains_match_the_current_model_ids():
    assert PROVIDERS["claude"].default_models == ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2")
    assert PROVIDERS["openai"].default_models == ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-astra")
    assert PROVIDERS["grok"].default_models == ("grok-4.7", "grok-4.6", "grok-4.3")
    assert PROVIDERS["claude"].probe_target({}) == "claude-haiku-5-5", "the probe stays on the cheapest Claude"
    assert PROVIDERS["openai"].probe_target({}) == "gpt-6-luna"
    assert PROVIDERS["grok"].base_url == "https://api.x.ai/v1"
    assert PROVIDERS["claude"].base_url == "https://api.anthropic.com/v1"


def test_grok_endpoint_and_bearer_header(monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, content=_sse("ok"), headers={"content-type": "text/event-stream"})

    clock, sleep = _clock()
    client = NimClient(["xai-000000000"], provider=PROVIDERS["grok"], transport=httpx.MockTransport(handler),
                       clock=clock, sleep=sleep)
    assert client.complete(["grok-4.7"], [{"role": "user", "content": "hi"}]).text == "ok"
    assert seen["url"] == "https://api.x.ai/v1/chat/completions"
    assert seen["auth"] == "Bearer xai-000000000"


def test_client_sends_bearer_key_to_the_vendor_endpoint_and_returns_the_answer():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, content=_sse("hello"), headers={"content-type": "text/event-stream"})

    clock, sleep = _clock()
    client = NimClient(["sk-openai-0000000"], provider=PROVIDERS["openai"], transport=httpx.MockTransport(handler),
                       clock=clock, sleep=sleep)
    reply = client.complete(["gpt-5"], [{"role": "user", "content": "hi"}])
    assert reply.text == "hello" and reply.model == "gpt-5"
    assert seen["url"] == "https://api.openai.com/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-openai-0000000"
    assert "sk-openai" not in repr(client), "the client never shows key material"


def test_matilda_defaults_to_the_verified_endpoint_and_model(monkeypatch):
    # Source: FreeRouter docs/API_CONTRACTS.md; live-verified 2026-11-21 (model id "matilda", OpenAI-compatible).
    monkeypatch.delenv("MATILDA_BASE_URL", raising=False)
    assert PROVIDERS["matilda"].resolve_base_url() == "https://matilda.maincode.com/api/v1"
    assert PROVIDERS["matilda"].models({}) == ("matilda",)
    assert PROVIDERS["matilda"].probe_target({}) == "matilda"
    assert PROVIDERS["matilda"].usable({})


def test_matilda_wire_schema_has_no_allof_but_local_validation_keeps_the_rules():
    # Regression (live, 2026-12-04): Matilda answered "upstream error" (HTTP 502 after classification) to every planner call
    # because PLAN_SCHEMA carries two if/then rules under "allOf". The wire body must not carry the keyword; NIM still gets it.
    from prophet_agent.nim.schema import validate
    from prophet_agent.nim.transport import _Opts, _Shape, build_body
    from prophet_agent.runtime.goal import PLAN_SCHEMA
    assert len(PLAN_SCHEMA["allOf"]) >= 2
    opts = _Opts(thinking=False, max_tokens=1000, schema=PLAN_SCHEMA, schema_name="plan", tools=None)
    msgs = [{"role": "user", "content": "hi"}]
    mat = build_body("matilda", msgs, opts, _Shape("strict", PROVIDERS["matilda"].schema_drop), PROVIDERS["matilda"])
    wire = mat["response_format"]["json_schema"]["schema"]
    assert "allOf" not in wire
    # The call_tool rule is not lost on the wire: it is decoded as anyOf branches, one of which requires args (10 of 10 valid
    # live, against 5 of 10 when the rule was only dropped).
    branches = wire["anyOf"]
    assert any(b["properties"]["action"] == {"const": "call_tool"} and "args" in b["required"] for b in branches)
    # Providers that neither drop nor expand (the hosted vendors that enforce if/then) still receive the rule untouched.
    assert "allOf" in build_body("gpt-6-luna", msgs, opts, _Shape("strict", PROVIDERS["openai"].schema_drop),
                                 PROVIDERS["openai"])["response_format"]["json_schema"]["schema"]
    # The dropped rule is still enforced on the reply: a call_tool plan with no args is refused locally.
    assert validate({"action": "call_tool", "tool": "x", "rationale": "r"}, PLAN_SCHEMA)


def test_matilda_endpoint_can_be_overridden(monkeypatch):
    monkeypatch.setenv("MATILDA_BASE_URL", "https://matilda.example.test/api/v1/")
    assert PROVIDERS["matilda"].resolve_base_url() == "https://matilda.example.test/api/v1"


def test_matilda_request_shape_and_auth_follow_the_openai_wire_format(monkeypatch):
    monkeypatch.delenv("MATILDA_BASE_URL", raising=False)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=_sse('{"status": "ok"}'), headers={"content-type": "text/event-stream"})

    schema = {"type": "object", "properties": {"status": {"type": "string", "enum": ["ok"]}},
              "required": ["status"], "additionalProperties": False}
    clock, sleep = _clock()
    client = NimClient(["mat-key-111111"], provider=PROVIDERS["matilda"], transport=httpx.MockTransport(handler),
                       clock=clock, sleep=sleep)
    reply = client.complete(["matilda"], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=50,
                            schema=schema, schema_name="status_reply")
    assert reply.model == "matilda" and reply.text == '{"status": "ok"}'
    assert seen["url"] == "https://matilda.maincode.com/api/v1/chat/completions"
    assert seen["auth"] == "Bearer mat-key-111111"
    body = seen["body"]
    assert body["model"] == "matilda" and body["stream"] is True and body["max_tokens"] == 50
    assert body["stream_options"] == {"include_usage": True}
    for banned in ("temperature", "top_p", "stop", "reasoning_effort", "chat_template_kwargs", "max_completion_tokens"):
        assert banned not in body, f"Matilda rejects or ignores {banned}"
    assert body["response_format"]["type"] == "json_schema" and body["response_format"]["json_schema"]["strict"] is True
    assert "mat-key-111111" not in repr(client), "the client never shows key material"


def test_matilda_rotates_to_the_next_key_after_a_rate_limit(monkeypatch):
    monkeypatch.delenv("MATILDA_BASE_URL", raising=False)
    used: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"].removeprefix("Bearer ")
        used.append(key)
        if key == "mat-key-111111":
            return httpx.Response(429, headers={"retry-after": "30"}, content=b'{"error": "rate limited"}')
        return httpx.Response(200, content=_sse("READY"), headers={"content-type": "text/event-stream"})

    class _InOrder(random.Random):                  # keep key order so the first attempt is always key 1
        def shuffle(self, x):
            return None

    clock, sleep = _clock()
    client = NimClient(["mat-key-111111", "mat-key-222222"], provider=PROVIDERS["matilda"],
                       transport=httpx.MockTransport(handler), clock=clock, sleep=sleep, rng=_InOrder())
    reply = client.complete(["matilda"], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=20)
    assert reply.text == "READY" and reply.key_slot == 2
    assert used[0] == "mat-key-111111" and used[-1] == "mat-key-222222"


def test_active_provider_persists_across_limit_updates(tmp_path):
    settings = Settings(data_root=tmp_path, dotenv=tmp_path / ".env")
    settings.update({"llm": {"provider": "grok"}})
    settings.update({"agent": {"part_steps": 300}})
    assert active_provider_name(tmp_path, environ={}) == "grok", "no usable grok key, but it is the only one switched on"
    assert settings.values()["agent"]["part_steps"] == 300
    with pytest.raises(ValueError, match="unknown provider"):
        settings.update({"llm": {"provider": "bogus"}})


def test_keys_are_written_per_provider_and_never_shown_whole(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("OTHER=1\nGEMINI_API_KEY_2=AIza-old-0000\nGOOGLE_API_KEY_2=AIza-old-1111\nOPENAI_API_KEY=sk-openai-OLD0000\n")
    settings = Settings(data_root=tmp_path, dotenv=dotenv)
    settings.set_keys(["AIza-new-1111aaaa", "AIza-new-2222bbbb"], provider="gemini")
    text = dotenv.read_text()
    assert "GOOGLE_API_KEY=AIza-new-1111aaaa,AIza-new-2222bbbb" in text
    assert "GOOGLE_API_KEY_2" not in text and "GEMINI_API_KEY_2" not in text, \
        "indexed Gemini keys under either name are replaced, not kept beside the new list"
    assert "OPENAI_API_KEY=sk-openai-OLD0000" in text, "other providers' lines are left alone"
    assert "OTHER=1" in text
    masked = settings.masked_keys("gemini")
    assert [m["masked"] for m in masked] == [mask("AIza-new-1111aaaa"), mask("AIza-new-2222bbbb")]
    assert "AIza-new-1111aaaa" not in json.dumps(masked)


def test_single_key_providers_refuse_a_list(tmp_path):
    settings = Settings(data_root=tmp_path, dotenv=tmp_path / ".env")
    with pytest.raises(ValueError, match="takes one key"):
        settings.set_keys(["sk-ant-aaaaaaaa1", "sk-ant-bbbbbbbb2"], provider="claude")


def test_planner_names_the_active_provider_when_it_cannot_run(tmp_path, monkeypatch):
    for var in ("NVIDIA_NIM_API_KEYS", "NVIDIA_NIM_API_KEY_1", "XAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings(data_root=tmp_path, dotenv=tmp_path / ".env")
    settings.update({"llm": {"provider": "grok"}})
    problem = planner_problem(tmp_path, environ={})
    assert problem == "Grok keys are not configured; the planner cannot run"
    assert planner_problem(tmp_path, environ={"XAI_API_KEY": "xai-123456789"}) is None


def test_gemini_sends_the_schema_in_the_prompt_because_strict_mode_drops_free_form_objects():
    # Live, 3 of 3 calls: with response_format json_schema the plan's free-form `args` came back as {} every time, so the
    # planner called sandbox_python with no code. With the schema in the prompt the code arrives.
    from prophet_agent.nim.providers import PROVIDERS
    from prophet_agent.nim.transport import _Opts, _Shape, build_body
    gemini = PROVIDERS["gemini"]
    assert gemini.schema_mode == "prompt"
    body = build_body("gemini-3.5-flash", [{"role": "user", "content": "x"}],
                      _Opts(False, 256, {"type": "object"}, "plan", None), _Shape("strict"), gemini)
    assert "response_format" not in body


# -- FreeRouter (free-router-olive.vercel.app): one key, OpenAI wire format, errors can arrive inside a 200 stream ----------

FR_KEY = "sk-fr-test-111111111"


def _sse_error(code: str, message: str = "refused") -> bytes:
    """A FreeRouter stream that opens with HTTP 200 and then fails: an error frame and no [DONE] (free-router route.ts)."""
    return f'data: {json.dumps({"error": {"code": code, "message": message}})}\n\n'.encode()


def _sse_text(*pieces: str, finish: bool = True) -> bytes:
    frames = [{"choices": [{"delta": {"content": p}, "finish_reason": None}]} for p in pieces]
    if finish:
        frames.append({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}})
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in frames)
    return (body + "data: [DONE]\n\n" if finish else body).encode()    # a failing stream never reaches [DONE]


class _InOrder(random.Random):
    def shuffle(self, x):
        return None


def _no_dotenv(monkeypatch):
    # resolve_base_url reads the git-ignored .env when the process env has no override. A local FREEROUTE_BASE_URL
    # must not change the default-endpoint assertion.
    monkeypatch.delenv("FREEROUTE_BASE_URL", raising=False)
    monkeypatch.setattr("prophet_agent.nim.providers.load_dotenv_values", lambda path=None: {})


def test_freerouter_is_one_key_at_the_verified_endpoint_with_four_text_aliases(monkeypatch):
    _no_dotenv(monkeypatch)
    spec = PROVIDERS["freerouter"]
    assert spec.label == "FreeRouter" and spec.key_list_var == "FREEROUTE_API_KEY" and not spec.multi_key
    assert spec.resolve_base_url() == "https://free-router-olive.vercel.app/v1"
    assert spec.models({}) == ("fr-auto", "fr-fast", "fr-quality", "fr-code")
    assert spec.probe_target({}) == "fr-fast" and spec.usable({})
    assert load_provider_keys(spec, {"FREEROUTE_API_KEY": FR_KEY, "OPENAI_API_KEY": "sk-openai-0000000"}) == [FR_KEY]


def test_freerouter_endpoint_can_be_overridden(monkeypatch):
    monkeypatch.setenv("FREEROUTE_BASE_URL", "https://fr.example.test/v1/")
    assert PROVIDERS["freerouter"].resolve_base_url() == "https://fr.example.test/v1"


def test_freerouter_request_sends_only_fields_the_gateway_accepts(monkeypatch):
    _no_dotenv(monkeypatch)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers.get("authorization"), json.loads(request.content)
        return httpx.Response(200, content=_sse_text('{"status": "ok"}'), headers={"content-type": "text/event-stream"})

    schema = {"type": "object", "properties": {"status": {"type": "string", "enum": ["ok"]}},
              "required": ["status"], "additionalProperties": False}
    clock, sleep = _clock()
    client = NimClient([FR_KEY], provider=PROVIDERS["freerouter"], transport=httpx.MockTransport(handler), clock=clock, sleep=sleep)
    reply = client.complete(["fr-auto"], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=50,
                            schema=schema, schema_name="status_reply")
    assert reply.model == "fr-auto" and reply.text == '{"status": "ok"}'
    assert seen["url"] == "https://free-router-olive.vercel.app/v1/chat/completions"
    assert seen["auth"] == f"Bearer {FR_KEY}"
    body = seen["body"]
    assert body["model"] == "fr-auto" and body["stream"] is True and body["max_tokens"] == 50
    assert body["stream_options"] == {"include_usage": True}
    assert body["response_format"]["type"] == "json_schema" and body["response_format"]["json_schema"]["strict"] is True
    # The gateway answers 400 to any field outside its list (validation.ts), so none of these may be sent.
    for banned in ("reasoning_effort", "chat_template_kwargs", "max_completion_tokens", "enable_thinking"):
        assert banned not in body, f"FreeRouter rejects {banned}"
    assert FR_KEY not in repr(client), "the client never shows key material"


def test_freerouter_error_frame_after_http_200_fails_over_on_a_rate_limit(monkeypatch):
    monkeypatch.delenv("FREEROUTE_BASE_URL", raising=False)
    keys = ["sk-fr-slot-one-111", "sk-fr-slot-two-222"]
    used: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"].removeprefix("Bearer ")
        used.append(key)
        if key == keys[0]:
            return httpx.Response(200, content=_sse_error("rate_limit_exceeded", "slow down"),
                                  headers={"content-type": "text/event-stream"})
        return httpx.Response(200, content=_sse_text("READY"), headers={"content-type": "text/event-stream"})

    clock, sleep = _clock()
    client = NimClient(keys, provider=PROVIDERS["freerouter"], transport=httpx.MockTransport(handler), clock=clock,
                       sleep=sleep, rng=_InOrder())
    reply = client.complete(["fr-auto"], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=20)
    assert reply.text == "READY" and reply.key_slot == 2, "the error frame is a refusal, not an empty reply"
    assert used[0] == keys[0] and used[-1] == keys[1]


def test_freerouter_error_frame_with_a_bad_key_retires_that_key(monkeypatch):
    monkeypatch.delenv("FREEROUTE_BASE_URL", raising=False)
    keys = ["sk-fr-slot-one-111", "sk-fr-slot-two-222"]
    used: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"].removeprefix("Bearer ")
        used.append(key)
        if key == keys[0]:
            return httpx.Response(200, content=_sse_error("invalid_api_key", "bad key"),
                                  headers={"content-type": "text/event-stream"})
        return httpx.Response(200, content=_sse_text("OK"), headers={"content-type": "text/event-stream"})

    clock, sleep = _clock()
    client = NimClient(keys, provider=PROVIDERS["freerouter"], transport=httpx.MockTransport(handler), clock=clock,
                       sleep=sleep, rng=_InOrder())
    reply = client.complete(["fr-auto"], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=20)
    assert reply.text == "OK" and reply.key_slot == 2
    assert keys[0] in client.bad and used.count(keys[0]) == 1, "a 401-class frame retires the key for good measure"


def test_freerouter_error_frame_after_text_was_released_continues_instead_of_failing_over(monkeypatch):
    monkeypatch.delenv("FREEROUTE_BASE_URL", raising=False)
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, content=_sse_text("Hello ", finish=False) + _sse_error("upstream_unavailable"),
                                  headers={"content-type": "text/event-stream"})
        return httpx.Response(200, content=_sse_text("world"), headers={"content-type": "text/event-stream"})

    clock, sleep = _clock()
    client = NimClient([FR_KEY], provider=PROVIDERS["freerouter"], transport=httpx.MockTransport(handler), clock=clock, sleep=sleep)
    reply = client.complete(["fr-auto"], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=20)
    assert calls["n"] == 2, "the cut attempt is continued on the same model, not abandoned"
    assert "Hello" in reply.text and "world" in reply.text


def test_freerouter_alias_can_be_pinned_for_the_planner_and_is_not_the_default(tmp_path):
    settings = Settings(data_root=tmp_path, dotenv=tmp_path / ".env")
    env = {"FREEROUTE_API_KEY": FR_KEY}
    provider, chain = settings.planner_choice(model="fr-auto", environ=env)
    # The pinned model is tried first; the rest of the chain stays inside FreeRouter, never another provider.
    assert provider == "freerouter" and chain[0] == "fr-auto"
    assert set(chain) <= set(PROVIDERS["freerouter"].models({})), "failover never leaves the provider the person chose"
    # FreeRouter is last in catalog order, so with NIM also ready the planner still defaults to NIM.
    both = {**env, "NVIDIA_NIM_API_KEYS": "nvapi-test-0000000000"}
    assert planner_problem(tmp_path, environ=both) is None
    assert settings.planner_choice(environ=both)[0] == "nim"


# --- OpenRouter ----------------------------------------------------------------------------------------------------------

OR_KEY_1, OR_KEY_2 = "sk-or-v1-test-111111", "sk-or-v1-test-222222"


def test_openrouter_is_six_live_free_models_at_the_verified_endpoint_with_multi_key_pacing():
    spec = PROVIDERS["openrouter"]
    assert spec.label == "OpenRouter" and spec.key_list_var == "OPEN_ROUTER_API_KEY" and spec.multi_key
    assert spec.resolve_base_url() == "https://openrouter.ai/api/v1"
    # Live-checked 2026-11-21 through NimClient. Dots 3 Note Preview, North Mini Code and Xing 4.0 return 404 and
    # Nemotron 3.5 Lightning returns reasoning-only output, so they are not listed.
    assert spec.models({}) == ("nvidia/nemotron-3.5-super-vl:free", "nvidia/nemotron-3-ultra-550b-a55b:free",
                               "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
                               "google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free",
                               "recursive/flint-v1.0:free")
    assert all(m.endswith(":free") for m in spec.models({}))
    assert spec.rpm == 20, "free-router's documented per-key limit"
    assert spec.schema_mode == "prompt", "free-router records JSON Schema as unavailable on these models"
    assert spec.extra_headers == (("X-Title", "Prophet"),)


def test_openrouter_loads_numbered_keys_and_ignores_other_providers(monkeypatch):
    monkeypatch.delenv("OPEN_ROUTER_API_KEY", raising=False)
    env = {"OPEN_ROUTER_API_KEY_1": OR_KEY_1, "OPEN_ROUTER_API_KEY_2": OR_KEY_2, "OPENAI_API_KEY": "sk-openai-0000000"}
    assert load_provider_keys(PROVIDERS["openrouter"], env) == [OR_KEY_1, OR_KEY_2]


def test_openrouter_request_sends_title_header_bearer_key_and_prompt_mode_body(monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["title"] = str(request.url), request.headers.get("authorization"), request.headers.get("x-title")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=_sse_text('{"status": "ok"}'), headers={"content-type": "text/event-stream"})

    schema = {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]}
    clock, sleep = _clock()
    client = NimClient([OR_KEY_1], provider=PROVIDERS["openrouter"], transport=httpx.MockTransport(handler), clock=clock, sleep=sleep)
    model = PROVIDERS["openrouter"].models({})[0]
    reply = client.complete([model], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=50,
                            schema=schema, schema_name="status_reply")
    assert reply.text == '{"status": "ok"}' and reply.model == model
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen["auth"] == f"Bearer {OR_KEY_1}" and seen["title"] == "Prophet"
    body = seen["body"]
    assert body["model"] == model and body["stream"] is True and body["max_tokens"] == 50
    assert "response_format" not in body, "schema is checked locally for OpenRouter, not sent"
    assert client.per_minute == 20, "pacing follows the provider's rpm when the caller does not set one"
    assert OR_KEY_1 not in repr(client), "the client never shows key material"


def test_openrouter_rotates_past_a_rate_limited_key_to_the_next_key(monkeypatch):
    first_key: list[str] = []
    used: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        key = auth.removeprefix("Bearer ")
        if not first_key:
            first_key.append(key)
        used.append(key)
        if key == first_key[0]:
            return httpx.Response(429, json={"error": {"message": "rate limited"}}, headers={"retry-after": "1"})
        return httpx.Response(200, content=_sse_text('{"status": "ok"}'), headers={"content-type": "text/event-stream"})

    schema = {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]}
    clock, sleep = _clock()
    client = NimClient([OR_KEY_1, OR_KEY_2], provider=PROVIDERS["openrouter"], transport=httpx.MockTransport(handler),
                       clock=clock, sleep=sleep)
    model = PROVIDERS["openrouter"].models({})[0]
    reply = client.complete([model], [{"role": "user", "content": "hi"}], thinking=False, max_tokens=50,
                            schema=schema, schema_name="status_reply")
    assert reply.text == '{"status": "ok"}'
    assert used[0] != used[-1] and used[-1] in (OR_KEY_1, OR_KEY_2), "the second key answered after the first was limited"


def test_nim_and_matilda_decode_the_call_tool_rule_as_branches_and_the_hosted_others_are_unchanged():
    # Measured 2026-12-04: NIM's decoder ignores if/then (10 of 10 replies left args out when tempted); anyOf branches enforced it.
    assert PROVIDERS["nim"].schema_expand and PROVIDERS["matilda"].schema_expand
    from prophet_agent.nim.transport import _Opts, _Shape, build_body
    from prophet_agent.runtime.goal import PLAN_SCHEMA
    opts = _Opts(thinking=False, max_tokens=1000, schema=PLAN_SCHEMA, schema_name="plan", tools=None)
    wire = build_body("nvidia/nemotron-3-ultra-550b-a55b", [{"role": "user", "content": "hi"}], opts, _Shape("strict"),
                      PROVIDERS["nim"])["response_format"]["json_schema"]["schema"]
    assert "allOf" not in wire and any(b["properties"]["action"] == {"const": "call_tool"} and "args" in b["required"]
                                       for b in wire["anyOf"])
