"""Strata, the local server of the Strata desktop app: its address and key, the window it reports, the states a person can act
on, the keyed provider entry and the wire body. No network: httpx is replaced by a fake that returns the shape the live server
sent on 2026-12-16 (qwen4-35b-a3b-compact on 127.0.0.1:18500). The developer's own .env is never read."""
from __future__ import annotations

import json

import httpx
import pytest

from prophet_agent.local_llm import registry, strata
from prophet_agent.nim.providers import CATALOG, LOCAL_PROVIDERS, PROVIDERS
from prophet_agent.nim.transport import _Opts, _Shape, build_body
from prophet_agent.settings import Settings

LIVE_ENTRY = {
    "id": "qwen4-35b-a3b-compact", "object": "model", "owned_by": "strata", "status": {"value": "loaded"},
    "max_model_len": 262144, "context_length": 262144, "max_context_length": 262144,
    "limit": {"context": 262144, "output": 262136}, "meta": {"n_ctx": 262144},
    "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
}
KEY = "test-key-not-a-secret"


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    monkeypatch.delenv("STRATA_BASE_URL", raising=False)
    monkeypatch.delenv("STRATA_API_KEY", raising=False)
    monkeypatch.setattr(strata, "load_dotenv_values", lambda path=None: {})
    registry.clear_cache()
    yield
    registry.clear_cache()


def _fake_get(status=200, body=None, exc=None, seen=None):
    def get(url, headers=None, timeout=None):
        if seen is not None:
            seen.append((url, dict(headers or {})))
        if exc is not None:
            raise exc
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))
    return get


def test_base_url_defaults_to_the_port_opencode_uses():
    assert strata.base_url() == "http://127.0.0.1:18500"


def test_base_url_accepts_an_override_with_or_without_v1_and_a_trailing_slash(monkeypatch):
    monkeypatch.setenv("STRATA_BASE_URL", "http://127.0.0.1:8081/v1/")
    assert strata.base_url() == "http://127.0.0.1:8081"
    assert PROVIDERS["strata"].resolve_base_url() == "http://127.0.0.1:8081/v1"


def test_process_environment_wins_over_dotenv(monkeypatch):
    monkeypatch.setattr(strata, "load_dotenv_values", lambda path=None: {"STRATA_API_KEY": "from-file"})
    assert strata.api_key() == "from-file"
    monkeypatch.setenv("STRATA_API_KEY", "from-env")
    assert strata.api_key() == "from-env"


@pytest.mark.parametrize("entry, expected", [
    (LIVE_ENTRY, 262144),
    ({"context_length": 131072}, 131072),
    ({"limit": {"context": 65536}}, 65536),
    ({"max_model_len": 4096}, 4096),
    ({"meta": {"n_ctx": 8192}}, 8192),
    ({"context_length": 0}, None),          # a zero or missing window is not a window: nothing is guessed
    ({}, None),
])
def test_context_window_is_the_one_the_server_reports(entry, expected):
    assert strata.context_length(entry) == expected


def test_probe_reports_the_loaded_model_its_window_and_sends_the_key(monkeypatch):
    monkeypatch.setenv("STRATA_API_KEY", KEY)
    seen: list = []
    monkeypatch.setattr(strata.httpx, "get", _fake_get(200, {"object": "list", "data": [LIVE_ENTRY]}, seen=seen))
    result = strata.probe()
    assert result["state"] == "ok" and result["key_set"] is True
    assert result["endpoint"] == "http://127.0.0.1:18500/v1"
    assert result["models"] == [{"id": "qwen4-35b-a3b-compact", "context_length": 262144, "max_output": 262136,
                                 "loaded": True, "input_modalities": ["text", "image"]}]
    assert seen[0][1]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in json.dumps(result), "the key value must never reach the status payload"


def test_probe_without_a_key_sends_no_authorization_header(monkeypatch):
    seen: list = []
    monkeypatch.setattr(strata.httpx, "get", _fake_get(200, {"data": [LIVE_ENTRY]}, seen=seen))
    assert strata.probe()["key_set"] is False
    assert "Authorization" not in seen[0][1]


def test_refused_key_down_and_odd_answers_are_distinct_states(monkeypatch):
    monkeypatch.setenv("STRATA_API_KEY", KEY)
    monkeypatch.setattr(strata.httpx, "get", _fake_get(401, {"error": "missing or wrong API key"}))
    assert strata.probe()["state"] == "unauthorised"
    assert strata.served_models() is None
    assert "STRATA_API_KEY" in strata.status()["reason"]

    monkeypatch.setattr(strata.httpx, "get", _fake_get(exc=httpx.ConnectError("refused")))
    assert strata.probe()["state"] == "down"
    assert "STRATA_BASE_URL" in strata.status()["reason"]

    monkeypatch.setattr(strata.httpx, "get", _fake_get(500, {"error": "boom"}))
    assert strata.probe()["state"] == "error"
    assert strata.served_models() is None


def test_strata_is_a_local_server_that_takes_its_own_key():
    assert "strata" in LOCAL_PROVIDERS
    spec = PROVIDERS["strata"]
    assert spec.local and spec.local_key and spec.key_list_var == "STRATA_API_KEY"
    assert not PROVIDERS["ollama"].local_key and not PROVIDERS["vllm"].local_key


def test_live_models_join_the_catalogue_with_the_strata_prefix(monkeypatch):
    monkeypatch.setattr(strata.httpx, "get", _fake_get(200, {"data": [LIVE_ENTRY]}))
    assert registry.live("strata") == ["qwen4-35b-a3b-compact"]
    model = next(m for m in CATALOG if m.id == "strata/qwen4-35b-a3b-compact")
    assert model.provider == "strata"
    assert PROVIDERS["strata"].wire("strata/qwen4-35b-a3b-compact") == "qwen4-35b-a3b-compact"


def test_settings_sends_the_real_key_for_strata_and_the_placeholder_for_keyless_servers(tmp_path, monkeypatch):
    settings = Settings(data_root=tmp_path / "data", dotenv=tmp_path / ".env")
    (tmp_path / ".env").write_text("# test only\n")
    assert settings.usable_keys("strata") == []
    monkeypatch.setenv("STRATA_API_KEY", KEY)
    assert settings.usable_keys("strata") == [KEY]
    assert settings.usable_keys("ollama") == ["local-no-key"]
    assert settings.usable_keys("vllm") == ["local-no-key"]


def test_strata_not_ready_reason_names_the_setting_to_check(tmp_path, monkeypatch):
    settings = Settings(data_root=tmp_path / "data", dotenv=tmp_path / ".env")
    (tmp_path / ".env").write_text("# test only\n")
    monkeypatch.setattr(strata.httpx, "get", _fake_get(exc=httpx.ConnectError("refused")))
    assert not settings.provider_ready("strata")
    assert "STRATA_BASE_URL" in settings._not_ready_reason("strata", None)


def test_wire_body_for_strata_strips_the_prefix_caps_tokens_and_turns_thinking_off():
    opts = _Opts(thinking=False, max_tokens=16384, schema=None, schema_name="x", tools=None)
    body = build_body("strata/qwen4-35b-a3b-compact", [{"role": "user", "content": "hi"}], opts, _Shape("json_schema"),
                      PROVIDERS["strata"])
    assert body["model"] == "qwen4-35b-a3b-compact"
    assert body["max_tokens"] == 8192
    assert body["chat_template_kwargs"] == {"enable_thinking": False}


def test_planner_uses_strata_only_once_the_person_switches_it_on(tmp_path, monkeypatch):
    settings = Settings(data_root=tmp_path / "data", dotenv=tmp_path / ".env")
    (tmp_path / ".env").write_text("# test only\n")
    monkeypatch.setenv("STRATA_API_KEY", KEY)
    monkeypatch.setattr(strata.httpx, "get", _fake_get(200, {"data": [LIVE_ENTRY]}))
    registry.clear_cache()
    with pytest.raises(ValueError, match="turned off"):
        settings.planner_choice("strata/qwen4-35b-a3b-compact")
    settings.update({"llm": {"providers": {"strata": {"enabled": True}}}})
    name, chain = settings.planner_choice("strata/qwen4-35b-a3b-compact")
    assert name == "strata" and chain[0] == "strata/qwen4-35b-a3b-compact"
