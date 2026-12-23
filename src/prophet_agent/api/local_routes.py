"""HTTP routes for local inference: device, installs, servers, model downloads, LLMFit and background jobs.

Motivation vs Logic
Motivation: Settings needs to install Ollama, vLLM and LLMFit, download and serve models, and browse what fits this machine,
all from buttons. Each of those can take minutes.
Logic: thin routes over prophet_agent.local_llm. Anything slow returns a job at once (202) that the page polls at
/api/local/jobs/{id}; quick reads (status, LLMFit) answer directly. Every model id and filter is checked against a strict
pattern before it reaches a command line or a URL. The app's same-origin and loopback-host rules apply to these routes too.
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import Body, FastAPI, HTTPException

from prophet_agent.local_llm import device as device_mod
from prophet_agent.local_llm import installers, llmfit, ollama, registry, strata, vllm
from prophet_agent.local_llm.jobs import manager

OLLAMA_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-/:]{0,200}$")
HF_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.\-]{0,95}$")


def _ollama_tag(value: Any) -> str:
    tag = str(value or "").strip()
    if tag.startswith("https://huggingface.co/"):
        tag = "hf.co/" + tag.removeprefix("https://huggingface.co/")
    if not OLLAMA_TAG.match(tag) or ".." in tag:
        raise HTTPException(422, "an Ollama model is a tag such as qwen3:8b or hf.co/<user>/<repo>:Q4_K_M")
    return tag


def _hf_repo(value: Any) -> str:
    repo = str(value or "").strip().removeprefix("https://huggingface.co/").strip("/")
    if not HF_REPO.match(repo) or ".." in repo:
        raise HTTPException(422, "a vLLM model is a Hugging Face repo such as Qwen/Qwen3-8B")
    return repo


def _enable(provider: str) -> None:
    """Switch the provider on after the person downloaded or served a model with it."""
    from prophet_agent.settings import Settings
    try:
        Settings().update({"llm": {"providers": {provider: {"enabled": True}}}})
    except ValueError:
        pass


def _runtime_view(name: str, dev) -> dict:
    plan = installers.plan(name, dev).to_dict()
    if name == "ollama":
        base = ollama.status()
    elif name == "vllm":
        base = vllm.status()
    else:
        base = {"installed": llmfit.binary(), "running": None}
    return {**base, "plan": plan, "version": installers.version(name) if base.get("installed") else None}


def register(app: FastAPI) -> None:
    jobs = manager()

    @app.get("/api/local/status")
    def local_status(refresh: bool = False) -> dict:
        dev = device_mod.current(refresh=refresh)
        registry.clear_cache()
        return {"device": {**dev.to_dict(), "label": dev.label},
                "runtimes": {n: _runtime_view(n, dev) for n in installers.RUNTIMES},
                "jobs": [j.view(log_tail=0) for j in jobs.list(15)]}

    @app.post("/api/local/install", status_code=202)
    def install(body: dict = Body(...)) -> dict:
        name = str(body.get("runtime") or "")
        if name not in installers.RUNTIMES:
            raise HTTPException(422, "runtime must be ollama, vllm or llmfit")
        plan = installers.plan(name, device_mod.current(refresh=True))
        if not plan.runnable:
            raise HTTPException(409, plan.reason or "this install cannot run here")
        job = jobs.start(f"install:{name}", "install", f"Install {name} ({plan.method})",
                         lambda j: installers.run_plan(j, plan))
        return job.view()

    @app.get("/api/local/strata")
    def strata_status() -> dict:
        """Strata is connected to, never started here: this reports the server it runs, its key state and its windows."""
        registry.clear_cache()
        return strata.status()

    @app.get("/api/local/jobs")
    def list_jobs() -> list[dict]:
        return [j.view(log_tail=0) for j in jobs.list(30)]

    @app.get("/api/local/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return job.view()

    @app.post("/api/local/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict:
        job = jobs.cancel(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return job.view()

    # -- Ollama --------------------------------------------------------------------------------------------------

    @app.post("/api/local/ollama/start")
    def ollama_start(body: dict = Body(default={})) -> dict:
        try:
            out = ollama.start(int(body.get("context_length") or ollama.DEFAULT_CONTEXT))
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(409, str(exc))
        registry.clear_cache()
        if out.get("models"):
            _enable("ollama")          # models are already on disk: starting the server is the choice to use them
        return out

    @app.post("/api/local/ollama/stop")
    def ollama_stop() -> dict:
        try:
            out = ollama.stop()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))
        registry.clear_cache()
        return out

    @app.post("/api/local/ollama/pull", status_code=202)
    def ollama_pull(body: dict = Body(...)) -> dict:
        tag = _ollama_tag(body.get("model"))
        if not installers.installed("ollama"):
            raise HTTPException(409, "Ollama is not installed; press Install first")

        def run(job):
            out = ollama.pull(job, tag)
            _enable("ollama")
            return out
        return jobs.start(f"pull:ollama:{tag}", "pull", f"Download {tag} for Ollama", run).view()

    @app.post("/api/local/ollama/delete")
    def ollama_delete(body: dict = Body(...)) -> dict:
        tag = _ollama_tag(body.get("model"))
        try:
            ollama.delete(tag)
        except (RuntimeError, OSError) as exc:
            raise HTTPException(409, str(exc))
        return ollama.status()

    # -- vLLM ----------------------------------------------------------------------------------------------------

    @app.post("/api/local/vllm/download", status_code=202)
    def vllm_download(body: dict = Body(...)) -> dict:
        repo = _hf_repo(body.get("model"))
        return jobs.start(f"download:vllm:{repo}", "download", f"Download {repo} for vLLM",
                          lambda j: vllm.download(j, repo)).view()

    @app.post("/api/local/vllm/serve", status_code=202)
    def vllm_serve(body: dict = Body(...)) -> dict:
        repo = _hf_repo(body.get("model"))
        try:
            max_len = int(body.get("max_model_len") or vllm.DEFAULT_MAX_LEN)
        except (TypeError, ValueError):
            raise HTTPException(422, "max_model_len must be a whole number of tokens")   # audit F-05: was a plain 500
        if not installers.installed("vllm"):
            raise HTTPException(409, "vLLM is not installed; press Install first")

        def run(job):
            if not any(m["id"] == repo for m in registry.known("vllm")):
                vllm.download(job, repo)              # weights first, with progress, then the server
            job.set(progress=None)
            out = vllm.serve(job, repo, max_len)
            _enable("vllm")
            return out
        return jobs.start("serve:vllm", "serve", f"Serve {repo} with vLLM", run).view()

    @app.post("/api/local/vllm/stop")
    def vllm_stop() -> dict:
        try:
            out = vllm.stop()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))
        registry.clear_cache()
        return out

    @app.post("/api/local/vllm/delete")
    def vllm_delete(body: dict = Body(...)) -> dict:
        repo = _hf_repo(body.get("model"))
        try:
            vllm.delete(repo)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))
        return vllm.status()

    # -- LLMFit --------------------------------------------------------------------------------------------------

    @app.get("/api/local/llmfit")
    def llmfit_recommend(use_case: str | None = None, runtime: str | None = None, min_fit: str | None = None,
                         capability: str | None = None, known_only: bool = True, q: str | None = None,
                         limit: int = 80) -> dict:
        if not 1 <= limit <= 200:
            raise HTTPException(422, "limit must be 1 to 200")
        try:
            # llmfit ranks before Prophet filters, so ask for more rows when a filter will drop most of them.
            wide = 500 if (known_only or q) else limit
            out = llmfit.recommend(device_mod.current(), use_case=use_case or None, runtime=runtime or None,
                                   min_fit=min_fit or None, capability=capability or None, known_only=known_only,
                                   query=(q or "")[:80] or None, limit=wide)
            out["models"] = out["models"][:limit]
            return out
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except llmfit.LlmfitError as exc:
            raise HTTPException(409, str(exc))
