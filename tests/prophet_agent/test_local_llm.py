"""Local inference (Mission 12): device detection, install plans, LLMFit resolution, the live catalogue, readiness, the
wire body, background jobs and route validation. No network, no real model, no install: every probe is faked."""
from __future__ import annotations

import sys
import time

import pytest

from prophet_agent.local_llm import device, installers, llmfit, registry
from prophet_agent.local_llm.device import DeviceInfo
from prophet_agent.local_llm.jobs import JobManager


def _dev(os_="macos", arch="arm64", backend="metal", managers=("brew", "uv"), wsl=False, memory=48.0) -> DeviceInfo:
    return DeviceInfo(os=os_, os_version="", arch=arch, chip="chip", memory_gb=memory, gpu_backend=backend, gpu_name=None,
                      gpu_memory_gb=None, apple_silicon=(os_ == "macos" and arch == "arm64"), wsl=wsl,
                      package_managers=list(managers), tools={})


# -- device --------------------------------------------------------------------------------------------------------

def _runner(table):
    return lambda argv: table.get(argv[0])


def test_detect_apple_silicon_uses_metal_and_unified_memory():
    d = device.detect(system="Darwin", machine="arm64", run=_runner({"sysctl": "51539607552\n"}), which=lambda n: None, wsl=False)
    assert d.os == "macos" and d.apple_silicon and d.gpu_backend == "metal"
    assert d.memory_gb == 48.0 and d.gpu_memory_gb == 48.0


def test_detect_linux_nvidia_reads_nvidia_smi():
    d = device.detect(system="Linux", machine="x86_64", run=_runner({"nvidia-smi": "NVIDIA RTX 4090, 24564\n"}),
                      which=lambda n: "/usr/bin/" + n if n in ("apt-get", "uv") else None, wsl=False)
    assert d.gpu_backend == "cuda" and d.gpu_name == "NVIDIA RTX 4090" and d.gpu_memory_gb == 24.0
    assert "apt" in d.package_managers and "uv" in d.package_managers


def test_detect_linux_without_gpu_is_cpu_and_windows_is_named():
    assert device.detect(system="Linux", machine="aarch64", run=_runner({}), which=lambda n: None, wsl=False).gpu_backend == "cpu"
    w = device.detect(system="Windows", machine="AMD64", run=_runner({}), which=lambda n: None, wsl=False)
    assert w.os == "windows" and w.arch == "x86_64"


# -- install plans -----------------------------------------------------------------------------------------------------

def test_plans_follow_the_device():
    mac = _dev()
    assert installers.plan("ollama", mac).steps[0].command == ["brew", "install", "ollama"]
    assert "vllm-metal" in installers.plan("vllm", mac).steps[0].display
    assert installers.plan("llmfit", mac).steps[0].command[-1] == "alexsjones/llmfit/llmfit"
    cuda = _dev("linux", "x86_64", "cuda", managers=("uv", "apt"))
    v = installers.plan("vllm", cuda)
    assert v.runnable and "--torch-backend=auto" in v.steps[1].command
    rocm = installers.plan("vllm", _dev("linux", "x86_64", "rocm", managers=("uv",)))
    assert "https://wheels.vllm.ai/rocm/" in rocm.steps[1].command


def test_plans_refuse_honestly_where_they_cannot_run():
    win = _dev("windows", "x86_64", "cuda", managers=("winget",))
    v = installers.plan("vllm", win)
    assert not v.runnable and "WSL2" in v.reason
    linux = installers.plan("ollama", _dev("linux", "x86_64", "cpu", managers=()), sudo_ok=False)
    assert not linux.runnable and linux.needs_admin and "sudo" in linux.reason
    intel_mac = installers.plan("vllm", _dev("macos", "x86_64", "cpu"))
    assert not intel_mac.runnable
    no_uv = installers.plan("vllm", _dev("linux", "x86_64", "cuda", managers=()))
    assert not no_uv.runnable and "uv" in no_uv.reason


# -- LLMFit resolution -----------------------------------------------------------------------------------------------

ROW = {"name": "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", "provider": "deepseek-ai", "ollama_name": "deepseek-r1:7b",
       "gguf_sources": [{"provider": "bartowski", "repo": "bartowski/DeepSeek-R1-Distill-Qwen-7B-GGUF"}],
       "best_quant": "mlx-8bit", "params_b": 7.62, "memory_available_gb": 48.0, "fit_label": "Perfect", "score": 91.9,
       "score_components": {"quality": 90, "speed": 80}, "capability_ids": ["tool_use"]}


def test_ollama_library_tag_wins_then_hf_gguf():
    m = llmfit.normalise(ROW, _dev())
    assert m.ollama_tag == "deepseek-r1:7b" and m.ollama_source == "ollama library"
    no_lib = llmfit.normalise({**ROW, "ollama_name": None}, _dev())
    assert no_lib.ollama_tag == "hf.co/bartowski/DeepSeek-R1-Distill-Qwen-7B-GGUF:Q8_0"
    assert llmfit.normalise({**ROW, "ollama_name": None, "gguf_sources": []}, _dev()).ollama_tag is None


def test_large_model_asks_for_four_bit_gguf_not_eight():
    big = {**ROW, "ollama_name": None, "params_b": 30.5}
    assert llmfit.gguf_quant(big) == "Q4_K_M"
    assert llmfit.gguf_quant({**ROW, "best_quant": "Q5_K_M"}) == "Q5_K_M"
    assert llmfit.gguf_quant({"best_quant": None, "quantization": "weird"}) == "Q4_K_M"


def test_vllm_id_rejects_formats_the_device_cannot_load():
    assert llmfit.normalise(ROW, _dev()).vllm_id == ROW["name"]
    gguf = llmfit.normalise({**ROW, "name": "unsloth/Qwen3-4B-GGUF"}, _dev())
    assert gguf.vllm_id is None and "Ollama" in gguf.vllm_note
    bnb = llmfit.normalise({**ROW, "name": "unsloth/Qwen3-4B-bnb-4bit"}, _dev())
    assert bnb.vllm_id is None and "CUDA" in bnb.vllm_note
    assert llmfit.normalise({**ROW, "name": "unsloth/Qwen3-4B-bnb-4bit"}, _dev("linux", "x86_64", "cuda")).vllm_id


def test_recommend_argv_checks_every_value():
    argv = llmfit.recommend_argv(limit=10, use_case="coding", runtime="llamacpp", min_fit="good", capability="tool_use")
    assert argv[:3] == ["llmfit", "--json", "recommend"] and "--no-dashboard" in argv
    assert "--force-runtime" in argv
    for bad in ({"use_case": "x; rm -rf /"}, {"runtime": "cuda"}, {"min_fit": "great"}, {"capability": "magic"}, {"limit": 0}):
        with pytest.raises(ValueError):
            llmfit.recommend_argv(**bad)


def test_recommend_filters_known_publishers_and_query(monkeypatch):
    import json
    llmfit._RESULT_CACHE.clear()
    monkeypatch.setattr(llmfit, "binary", lambda: "/bin/llmfit")
    rows = [ROW, {**ROW, "name": "someone/DeepSeek-R1-Distill-Qwen-7B-finetune", "provider": "someone"},
            {**ROW, "name": "Qwen/Qwen3-8B", "provider": "Qwen"}]
    out = llmfit.recommend(_dev(), run=lambda argv, t: (0, json.dumps({"system": {}, "models": rows}), ""),
                           known_only=True, query="deepseek")
    assert [m["name"] for m in out["models"]] == [ROW["name"]]
    llmfit._RESULT_CACHE.clear()
    with pytest.raises(llmfit.LlmfitError):
        llmfit.recommend(_dev(), run=lambda argv, t: (1, "", "boom"))


# -- live catalogue, readiness, wire body ---------------------------------------------------------------------------

@pytest.fixture
def local_models(monkeypatch, tmp_path):
    from prophet_agent.local_llm import paths
    monkeypatch.setattr(paths, "root", lambda: tmp_path)
    state = {"ollama": ["qwen3:8b"], "vllm": None}
    monkeypatch.setattr(registry, "live", lambda p: state[p])
    return state


def test_local_models_join_the_catalogue_with_prefixed_ids(local_models):
    from prophet_agent.nim.providers import CATALOG, MODELS, PROVIDERS
    ids = [m.id for m in CATALOG]
    assert "ollama/qwen3:8b" in ids and "ollama/qwen3:8b" in MODELS
    assert MODELS["ollama/qwen3:8b"].provider == "ollama"
    assert PROVIDERS["ollama"].wire("ollama/qwen3:8b") == "qwen3:8b"
    assert PROVIDERS["vllm"].wire("vllm/Qwen/Qwen3-8B") == "Qwen/Qwen3-8B"
    assert PROVIDERS["nim"].wire("z-ai/glm-5.3-flash") == "z-ai/glm-5.3-flash"
    registry.remember("vllm", "Qwen/Qwen3-8B", {"size_gb": 16})
    assert "vllm/Qwen/Qwen3-8B" in [m.id for m in CATALOG]          # downloaded, listed while not served


def test_readiness_follows_the_server_not_a_key(local_models, tmp_path):
    from prophet_agent.nim.errors import NotConfigured
    from prophet_agent.settings import Settings
    s = Settings(data_root=tmp_path, dotenv=tmp_path / ".env")
    assert s.usable_keys("ollama") == ["local-no-key"] and s.key_slots(None, "ollama") == []
    assert s.provider_ready("ollama") and not s.provider_enabled("ollama")      # on only when the person says so
    s.update({"llm": {"providers": {"ollama": {"enabled": True}}}})
    assert s.planner_choice("ollama/qwen3:8b") == ("ollama", ("ollama/qwen3:8b",))
    registry.remember("vllm", "Qwen/Qwen3-8B")
    s.update({"llm": {"providers": {"vllm": {"enabled": True}}}})
    assert not s.provider_ready("vllm")
    assert "not running" in s._not_ready_reason("vllm", None)
    with pytest.raises(NotConfigured):
        s.planner_choice("vllm/Qwen/Qwen3-8B")
    local_models["ollama"] = None
    assert not s.provider_ready("ollama")


def test_wire_body_for_local_servers_caps_tokens_and_turns_thinking_off():
    from prophet_agent.nim.providers import PROVIDERS
    from prophet_agent.nim.transport import _Opts, _Shape, build_body
    opts = _Opts(thinking=False, max_tokens=16384, schema=None, schema_name="x", tools=None)
    body = build_body("vllm/Qwen/Qwen3-8B", [{"role": "user", "content": "hi"}], opts, _Shape("json_schema"), PROVIDERS["vllm"])
    assert body["model"] == "Qwen/Qwen3-8B" and body["max_tokens"] == 8192
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    o = build_body("ollama/qwen3:8b", [{"role": "user", "content": "hi"}], opts, _Shape("json_schema"), PROVIDERS["ollama"])
    assert o["model"] == "qwen3:8b" and o["reasoning_effort"] == "none"
    nim = build_body("z-ai/glm-5.3-flash", [{"role": "user", "content": "hi"}], opts, _Shape("json_schema"), PROVIDERS["nim"])
    assert nim["max_tokens"] == 16384


# -- jobs ----------------------------------------------------------------------------------------------------------

def _wait(job, s=20.0):
    end = time.time() + s
    while job.status in ("queued", "running") and time.time() < end:
        time.sleep(0.05)
    return job


def test_job_streams_a_command_and_records_success(monkeypatch, tmp_path):
    from prophet_agent.local_llm import paths
    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)
    m = JobManager()
    job = _wait(m.start("t:1", "test", "echo", lambda j: {"code": j.run([sys.executable, "-c", "print('hello'); print('there')"])}))
    assert job.status == "succeeded" and job.result == {"code": 0}
    assert "hello" in job.log and (tmp_path / f"{job.id}.json").exists()
    assert m.start("t:1", "test", "again", lambda j: None).id != job.id     # a finished key can run again


def test_job_cancel_kills_the_running_command(monkeypatch, tmp_path):
    from prophet_agent.local_llm import paths
    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)
    m = JobManager()
    job = m.start("t:2", "test", "sleep", lambda j: j.run([sys.executable, "-c", "import time\nfor i in range(100):\n print(i, flush=True); time.sleep(0.2)"]))
    same = m.start("t:2", "test", "sleep", lambda j: None)
    assert same.id == job.id                                                # one running job per key
    time.sleep(0.6)
    m.cancel(job.id)
    assert _wait(job).status == "cancelled"


def test_failed_job_keeps_the_error(monkeypatch, tmp_path):
    from prophet_agent.local_llm import paths
    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)     # never the app's own jobs folder (it showed "boom" jobs)
    m = JobManager()

    def boom(j):
        raise RuntimeError("no disk space")
    job = _wait(m.start("t:3", "test", "boom", boom))
    assert job.status == "failed" and job.error == "no disk space"


# -- routes --------------------------------------------------------------------------------------------------------

def test_routes_refuse_ids_that_could_reach_a_shell_or_a_path():
    from fastapi import HTTPException
    from prophet_agent.api.local_routes import _hf_repo, _ollama_tag
    assert _ollama_tag("qwen3:8b") == "qwen3:8b"
    assert _ollama_tag("https://huggingface.co/unsloth/Qwen3-4B-GGUF") == "hf.co/unsloth/Qwen3-4B-GGUF"
    assert _hf_repo("https://huggingface.co/Qwen/Qwen3-8B/") == "Qwen/Qwen3-8B"
    for bad in ("qwen3; rm -rf ~", "../etc/passwd", "", "a b"):
        with pytest.raises(HTTPException):
            _ollama_tag(bad)
    for bad in ("Qwen", "Qwen/Qwen3/extra", "Qwen/../x", "Qwen/Qwen3 8B", "-x/y"):
        with pytest.raises(HTTPException):
            _hf_repo(bad)


def test_a_grammar_refusal_inside_a_stream_reshapes_instead_of_failing_over():
    """Measured 2026-12-04: vllm-metal sends {"error": {"code": 400, "message": "... Unimplemented keys: [\\"if\\", ...]"}}
    inside a 200 stream. Read as a 502, the mission exhausted the model on its first planner call."""
    from prophet_agent.nim.providers import PROVIDERS
    from prophet_agent.nim.transport import NimClient, _Opts, _Shape
    client = NimClient(["local-no-key"], provider=PROVIDERS["vllm"])
    opts = _Opts(thinking=False, max_tokens=100, schema={"type": "object"}, schema_name="plan", tools=None)
    frame = {"code": 400, "message": "Grammar error: " + "x" * 300 + ' Unimplemented keys: ["if", "then"]'}
    out = client._stream_error("local-no-key", "vllm/m", 1, frame, False, [], opts, _Shape("strict"), 0.0)
    assert out.kind == "reshape" and {"if", "then"} <= out.shape.drop
    named = {"message": 'Grammar error: Unimplemented keys: ["minItems"]'}             # no code at all
    assert client._stream_error("local-no-key", "vllm/m", 1, named, False, [], opts, _Shape("strict"), 0.0).kind == "reshape"


def test_vllm_drops_known_refused_keys_before_the_first_try():
    from prophet_agent.nim.providers import PROVIDERS
    assert {"if", "then"} <= PROVIDERS["vllm"].schema_drop and not PROVIDERS["nim"].schema_drop


def test_context_room_reads_vllm_refusals():
    from prophet_agent.nim.transport import context_room
    asked = ("This model's maximum context length is 32768 tokens. However, you requested 33000 tokens "
             "(24808 in the messages, 8192 in the completion).")
    assert context_room(asked) == 32768 - 24808 - 64
    # Measured 2026-12-04: a prompt that alone exceeds the window leaves no room; the call must not be retried smaller.
    full = ("This model's maximum context length is 32768 tokens. However, your prompt contains at least 32769 input "
            "tokens, which exceeds this limit even without any output tokens.")
    assert context_room(full) is None and context_room("Grammar error") is None


def test_rope_override_extends_qwen3_with_yarn_only_when_needed():
    from prophet_agent.local_llm.vllm import rope_override
    qwen3 = {"max_position_embeddings": 40960, "rope_scaling": None}
    o = rope_override(qwen3, 65536)
    assert o["rope_scaling"] == {"rope_type": "yarn", "factor": 2.0, "original_max_position_embeddings": 32768}
    assert o["max_position_embeddings"] == 65536
    assert rope_override(qwen3, 32768) is None
    assert rope_override({"max_position_embeddings": 131072}, 65536) is None
    assert rope_override({"max_position_embeddings": 8192, "rope_scaling": {"type": "linear"}}, 65536) is None


def test_vllm_serve_retries_at_the_window_vllm_says_fits(tmp_path, monkeypatch):
    """Measured 2026-12-04: a 65 536 window needed 6.0 GiB of KV cache with 4.96 GiB free; vLLM exited and the whole serve
    job failed. The job now retries once at the largest window vLLM reports, rounded down to a multiple of 1024."""
    from prophet_agent.local_llm import installers, paths, vllm
    monkeypatch.setenv("PROPHET_HOME", str(tmp_path))
    monkeypatch.setattr(installers, "installed", lambda rt: "/bin/vllm")
    monkeypatch.setattr(vllm, "_state", lambda: {})
    monkeypatch.setattr(vllm, "served_models", lambda: None)
    monkeypatch.setattr(vllm, "_model_config", lambda repo: {})
    seen: list[int] = []

    def fake_launch(job, repo, argv_base, window, ready_s):
        seen.append(window)
        if window > 54272:
            raise vllm._WindowTooBig(54128)
        return {"model": repo}

    monkeypatch.setattr(vllm, "_launch", fake_launch)

    class J:
        def say(self, *_): pass
    assert vllm.serve(J(), "a/b", 65536) == {"model": "a/b"}
    assert seen == [65536, 54128 // 1024 * 1024]
    # a second failure is reported, not retried forever
    monkeypatch.setattr(vllm, "_launch", lambda *a: (_ for _ in ()).throw(vllm._WindowTooBig(54128)))
    with pytest.raises(RuntimeError, match="cannot fit"):
        vllm.serve(J(), "a/b", 65536)


def test_vllm_fits_pattern_reads_the_real_error_line():
    from prophet_agent.local_llm.vllm import _FITS
    line = "ValueError: ... Based on the available memory, the estimated maximum model length is 54128. Try increasing"
    assert int(_FITS.search(line).group(1)) == 54128


def test_ollama_start_restarts_its_own_server_for_another_window(tmp_path, monkeypatch):
    from prophet_agent.local_llm import installers, ollama
    monkeypatch.setenv("PROPHET_HOME", str(tmp_path))
    calls = []
    monkeypatch.setattr(ollama, "version", lambda: "0.40" if not calls else None)
    monkeypatch.setattr(ollama, "_state", lambda: {"pid": 1, "context_length": 32768})
    monkeypatch.setattr(ollama, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(ollama, "stop", lambda: calls.append("stop"))
    monkeypatch.setattr(installers, "installed", lambda rt: None)
    with pytest.raises(RuntimeError, match="not installed"):       # reached the launch path after stopping
        ollama.start(65536)
    assert calls == ["stop"]
    calls.clear()
    monkeypatch.setattr(ollama, "version", lambda: "0.40")
    monkeypatch.setattr(ollama, "status", lambda: {"running": True})
    assert ollama.start(32768) == {"running": True} and calls == []   # same window: untouched


def test_expand_conditionals_turns_the_planner_if_then_into_whole_branches():
    from prophet_agent.nim.schema import expand_conditionals, validate
    from prophet_agent.runtime.goal import PLAN_SCHEMA, _without_finish
    out = expand_conditionals(PLAN_SCHEMA)
    assert set(out) == {"anyOf"}                                   # nothing beside anyOf: llama.cpp ignores siblings
    call = [b for b in out["anyOf"] if b["properties"]["action"] == {"const": "call_tool"}]
    assert {tuple(b["required"]) for b in call} == {("action", "args", "rationale", "tool")}   # "name" stays off the wire
    assert all("properties" in b and b["additionalProperties"] is False for b in out["anyOf"])
    assert any(b["properties"]["action"].get("enum") == ["ask_user", "delegate"] for b in out["anyOf"])
    done = [b for b in out["anyOf"] if b["properties"]["action"] == {"const": "finish"}]
    assert [tuple(b["required"]) for b in done] == [("action", "conclusion", "rationale")]
    withheld = expand_conditionals(_without_finish(PLAN_SCHEMA))
    assert "finish" not in str([b["properties"]["action"] for b in withheld["anyOf"]])
    # an unrecognised shape is returned untouched
    odd = {"type": "object", "allOf": [{"if": {"required": ["a"]}, "then": {}}]}
    assert expand_conditionals(odd) is odd


def test_ollama_wire_body_uses_the_expanded_schema():
    from prophet_agent.nim import providers
    assert providers.PROVIDERS["ollama"].schema_expand and providers.PROVIDERS["vllm"].schema_expand


def test_planner_drops_a_tool_name_copied_into_the_arguments():
    from prophet_agent.runtime.goal import as_question_action
    a = as_question_action({"action": "call_tool", "tool": "inspect_data", "args": {"file": "f.csv", "tool": "inspect_data"}})
    assert a["args"] == {"file": "f.csv"}
    b = as_question_action({"action": "call_tool", "tool": "search_open_data",
                            "args": {"args": {"query": "rba"}, "tool": "search_open_data"}})
    assert b["args"] == {"query": "rba"}
    keep = as_question_action({"action": "call_tool", "tool": "x", "args": {"tool": "other"}})
    assert keep["args"] == {"tool": "other"}                          # a real argument that is not the name stays


def test_a_refused_delegation_repeated_is_a_stall():
    from prophet_agent.runtime import goal
    refused = {"kind": "delegate", "error": "this mission already started 24 sub-agents; the limit is 24. Do the step yourself."}
    assert goal._delegate_loop([{"kind": "tool"}] + [dict(refused) for _ in range(4)])
    assert not goal._delegate_loop([dict(refused) for _ in range(3)])
    assert not goal._delegate_loop([dict(refused), dict(refused), {"kind": "tool"}, dict(refused)])
    assert "delegate at step 3" in goal._stall_label([{**refused, "step": 3}])


def test_local_models_get_more_time_per_part_once():
    from prophet_agent.api.service import scale_for_local
    b = scale_for_local({"max_seconds": 1800, "model": "vllm/mlx-community/Qwen3-30B-A3B-4bit"})
    assert b["max_seconds"] == 5400 and scale_for_local(b)["max_seconds"] == 5400          # once
    assert scale_for_local({"max_seconds": 1800, "model": "nim/some-model"})["max_seconds"] == 1800
    assert scale_for_local({"max_seconds": 9000, "model": "ollama/qwen3:8b"})["max_seconds"] == 14400   # capped


def test_ollama_unload_all_drops_every_loaded_model(monkeypatch):
    from prophet_agent.local_llm import ollama
    sent = []
    monkeypatch.setattr(ollama, "loaded", lambda: [{"name": "a"}, {"name": "b"}])
    monkeypatch.setattr(ollama.httpx, "post", lambda url, json=None, timeout=None: sent.append((url, json)))
    assert ollama.unload_all() == ["a", "b"]
    assert all(j["keep_alive"] == 0 for _, j in sent) and sent[0][0].endswith("/api/generate")


def test_inspect_resolves_the_file_a_planner_means():
    from prophet_agent.tools.data_tools import resolve_file
    assert resolve_file("in/rba_cash_rate.csv", ["rba_cash_rate.csv"]) == "rba_cash_rate.csv"
    assert resolve_file("in/carried/series.json", ["fred.csv"]) == "fred.csv"            # one file: that one
    assert resolve_file("RBA_Cash_Rate", ["a.csv", "rba_cash_rate.csv"]) == "rba_cash_rate.csv"
    assert resolve_file("x.csv", ["a.csv", "b.csv"]) is None                              # ambiguous stays refused
    assert resolve_file(None, ["a.csv", "b.csv"]) is None and resolve_file(None, ["a.csv"]) == "a.csv"


def test_planner_unwraps_kwargs_and_arguments_wrappers():
    from prophet_agent.runtime.goal import as_question_action
    for wrap in ("kwargs", "arguments"):
        a = as_question_action({"action": "call_tool", "tool": "inspect_data", "args": {wrap: {"file": "f.csv"}}})
        assert a["args"] == {"file": "f.csv"}
    keep = as_question_action({"action": "call_tool", "tool": "download_open_data", "args": {"params": {"a": 1}, "source": "x"}})
    assert keep["args"] == {"params": {"a": 1}, "source": "x"}                    # real keys untouched


def test_local_providers_get_longer_call_slices():
    from prophet_agent.nim import providers, transport
    assert providers.PROVIDERS["ollama"].silence_s == providers.PROVIDERS["vllm"].silence_s == 700.0
    assert transport.LOCAL_BUDGET_X == 3


def test_vllm_serve_pins_guidance_without_free_whitespace():
    import inspect
    from prophet_agent.local_llm import vllm
    assert '"disable_any_whitespace": true' in inspect.getsource(vllm.serve)


def test_source_key_resolves_a_unique_near_miss_only():
    from prophet_agent.opendata import sources
    assert sources.resolve("rba", {})[0] == "rba_cash_rate"
    assert sources.resolve("rba_interest_rates", {})[0] == "rba_cash_rate"
    assert sources.resolve("fred", {})[0] == "fred" and sources.resolve("nonsense", {})[0] == "nonsense"


def test_vllm_download_fails_named_when_the_transfer_stalls(monkeypatch):
    """A hung transfer must end the job with a stall message, not stay 'running' forever. The files on disk are kept."""
    import threading
    from pathlib import Path

    import huggingface_hub

    from prophet_agent.local_llm import vllm

    release = threading.Event()
    monkeypatch.setattr(vllm, "DOWNLOAD_STALL_S", 0.3)
    monkeypatch.setattr(vllm, "_expected_bytes", lambda repo: (1_000_000, ["model.safetensors"]))
    monkeypatch.setattr(vllm, "_bytes_on_disk", lambda folder: 500)
    monkeypatch.setattr(vllm, "_repo_dir", lambda repo: Path("/nonexistent-prophet-test"))
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda repo, allow_patterns=None: release.wait(5) or "/x")

    class FakeJob:
        cancelled = False

        def say(self, line):
            pass

        def set(self, progress=None, detail=None):
            pass

        def check(self):
            pass

    try:
        with pytest.raises(RuntimeError, match="stalled"):
            vllm.download(FakeJob(), "mlx-community/Some-Model-4bit")
    finally:
        release.set()
