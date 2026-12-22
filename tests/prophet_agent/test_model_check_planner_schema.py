"""The model check can also call a model with the planner's schema. A plain "ok" proved the key and the model, not that the
vendor's decoder takes the schema every mission is planned with: Matilda read "Verified" while every planner call failed
(2026-12-04). Offline: a mock transport stands in for the vendor."""
from __future__ import annotations

import json

import httpx

from prophet_agent.nim.model_checks import MODEL_CHECK_FILE, model_check, read_model_checks, verify_models
from prophet_agent.settings import Settings, view

FAKE_KEY = "mc_live_test_AAAA1111"
ENV = {"MATILDA_API_KEY": FAKE_KEY}


def sse(text: str) -> httpx.Response:
    chunk = {"model": "matilda", "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}
    final = {"model": "matilda", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 10, "completion_tokens": 3}}
    return httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\ndata: {json.dumps(final)}\n\ndata: [DONE]\n\n",
                          headers={"content-type": "text/event-stream"})


def run(tmp_path, handler, **kw):
    data = tmp_path / "data"
    return verify_models(providers=["matilda"], data_root=data, dotenv=tmp_path / ".env", environ=ENV,
                         path=data / MODEL_CHECK_FILE, transport=httpx.MockTransport(handler), **kw), data


def test_default_check_is_still_one_call_and_has_no_planner_row(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return sse("ok")
    doc, _ = run(tmp_path, handler)
    assert len(calls) == 1 and "planner_schema" not in doc["models"]["matilda"]


def test_planner_schema_check_passes_when_the_vendor_takes_the_schema(tmp_path):
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body.get("response_format", {}).get("type"))
        return sse('{"action": "finish", "rationale": "done", "conclusion": "Gold rises."}' if body.get("response_format") else "ok")
    doc, _ = run(tmp_path, handler, planner_schema=True)
    row = doc["models"]["matilda"]
    assert row["status"] == "verified" and row["planner_schema"]["status"] == "verified"
    assert seen == [None, "json_schema"]


def test_planner_schema_check_fails_when_the_vendor_refuses_the_schema(tmp_path):
    def handler(request):
        if json.loads(request.content).get("response_format"):
            return sse("").__class__(200, text='data: {"error": {"message": "upstream error", "code": null}}\n\n',
                                     headers={"content-type": "text/event-stream"})
        return sse("ok")
    doc, data = run(tmp_path, handler, planner_schema=True)
    row = doc["models"]["matilda"]
    assert row["status"] == "verified", "the key and the model are fine"
    assert row["planner_schema"]["status"] == "failed"
    assert "upstream error" in row["planner_schema"]["error"] and FAKE_KEY not in (data / MODEL_CHECK_FILE).read_text()


def test_planner_schema_is_not_called_for_a_model_that_failed_the_plain_check(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(401, json={"error": "bad key"})
    doc, _ = run(tmp_path, handler, planner_schema=True)
    assert doc["models"]["matilda"]["status"] == "failed" and "planner_schema" not in doc["models"]["matilda"]
    assert len(calls) == 1


def test_merge_keeps_the_rows_of_providers_not_called(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / MODEL_CHECK_FILE).write_text(json.dumps({"models": {"claude-haiku-5-5": {
        "provider": "claude", "status": "verified", "http_status": 200, "error": None, "checked_at": "2026-11-21T00:00:00Z"}}}))
    env = {**ENV, "ANTHROPIC_API_KEY": "sk-ant-test-BBBB2222"}       # claude has a key but is not called in this run

    def go(**kw):
        return verify_models(providers=["matilda"], data_root=data, dotenv=tmp_path / ".env", environ=env,
                             path=data / MODEL_CHECK_FILE, transport=httpx.MockTransport(lambda r: sse("ok")), **kw)
    assert go(merge=True)["models"]["claude-haiku-5-5"]["status"] == "verified"
    assert go(merge=False)["models"]["claude-haiku-5-5"]["status"] == "untested"


def test_model_check_and_the_settings_view_carry_the_planner_result(tmp_path, monkeypatch):
    for name in ["MATILDA_API_KEY"] + [f"MATILDA_API_KEY_{i}" for i in range(1, 10)]:
        monkeypatch.delenv(name, raising=False)
    checks = {"matilda": {"provider": "matilda", "status": "verified", "http_status": 200, "error": None,
                          "checked_at": "2026-12-04T00:00:00Z",
                          "planner_schema": {"status": "failed", "http_status": 502, "error": "HTTP 502 (upstream error)"}}}
    assert model_check("matilda", checks)["planner_schema"] == "failed"
    assert model_check("matilda", {})["planner_schema"] is None
    data = tmp_path / "data"
    data.mkdir()
    (data / MODEL_CHECK_FILE).write_text(json.dumps({"models": checks}))
    dotenv = tmp_path / ".env"
    dotenv.write_text("# test only\n")
    settings = Settings(data_root=data, dotenv=dotenv)
    monkeypatch.setattr(Settings, "summary", lambda self, store, datasets: {})     # the data summary needs a live store
    assert read_model_checks(data / MODEL_CHECK_FILE)["matilda"]["planner_schema"]["status"] == "failed"
    provider = next(p for p in view(settings, None, None, None)["llm"]["providers"] if p["name"] == "matilda")
    model = provider["models"][0]
    assert model["planner_schema"] == "failed" and "upstream error" in model["planner_schema_error"]
