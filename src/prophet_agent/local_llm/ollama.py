"""Ollama: server start and stop, model list, pull with byte progress, delete.

Motivation vs Logic
Motivation: the planner talks to Ollama through its OpenAI-compatible endpoint, but downloads, the loaded-model list and the
server itself are only reachable through Ollama's native API and CLI.
Logic: native REST calls on OLLAMA_HOST (default 127.0.0.1:11434; research notes ollama.md): /api/version for liveness,
/api/tags for downloaded models, /api/ps for loaded ones, /api/pull (NDJSON progress lines, per-layer total and
completed, a final {"status":"success"} or an {"error"} line) and DELETE /api/delete. Prophet starts ``ollama serve`` itself
with OLLAMA_CONTEXT_LENGTH set, because the OpenAI endpoint cannot set num_ctx per request and the default window (4096 in the
FAQ, VRAM-tiered in the newer page) is smaller than the planner's prompt. A server someone else started is used as it is,
and the page says its context window is not Prophet's.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from typing import Any

import httpx

from . import paths
from .device import env_path

DEFAULT_CONTEXT = 65536                # see vllm.DEFAULT_MAX_LEN for the measured prompt sizes
STATE_FILE = "ollama_server.json"


def base_url() -> str:
    host = os.environ.get("OLLAMA_HOST", "").strip()
    if not host:
        return "http://127.0.0.1:11434"
    if not host.startswith("http"):
        host = "http://" + host
    if host.count(":") == 1:                       # "http://0.0.0.0" without a port
        host += ":11434"
    return host.rstrip("/").replace("0.0.0.0", "127.0.0.1")


def _get(path: str, timeout: float = 2.0) -> Any | None:
    try:
        r = httpx.get(base_url() + path, timeout=timeout)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def version() -> str | None:
    d = _get("/api/version", 1.5)
    return d.get("version") if isinstance(d, dict) else None


def tags() -> list[dict]:
    d = _get("/api/tags", 3.0)
    out = []
    for m in (d or {}).get("models") or []:
        det = m.get("details") or {}
        out.append({"name": m.get("name") or m.get("model"), "size_gb": round((m.get("size") or 0) / 1e9, 2),
                    "parameter_size": det.get("parameter_size"), "quantization": det.get("quantization_level"),
                    "family": det.get("family"), "modified_at": m.get("modified_at")})
    return [m for m in out if m["name"]]


def loaded() -> list[dict]:
    d = _get("/api/ps", 2.0)
    return [{"name": m.get("name"), "size_gb": round((m.get("size") or 0) / 1e9, 2),
             "vram_gb": round((m.get("size_vram") or 0) / 1e9, 2), "expires_at": m.get("expires_at"),
             "context_length": m.get("context_length")} for m in (d or {}).get("models") or []]


def _state() -> dict:
    try:
        return json.loads((paths.root() / STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def status() -> dict:
    from .installers import installed
    v = version()
    st = _state()
    ours = bool(v) and _pid_alive(st.get("pid"))
    return {"installed": installed("ollama"), "running": bool(v), "version": v, "endpoint": base_url(),
            "managed": ours, "context_length": st.get("context_length") if ours else None,
            "models": tags() if v else [], "loaded": loaded() if v else []}


def start(context_length: int = DEFAULT_CONTEXT, wait_s: float = 30.0) -> dict:
    """Start ``ollama serve`` in the background (no-op when a server already answers). Its log goes to
    data/local_llm/logs/ollama.log."""
    if version():
        st = _state()
        if not (_pid_alive(st.get("pid")) and st.get("context_length") != context_length):
            return status()
        # Prophet's own server runs with another window than the one asked for: restart it. The OpenAI-compatible endpoint
        # cannot set the window per request, so ignoring the choice would silently keep the old one (measured 2026-12-04:
        # a 32 768 server kept answering after 64K was chosen, and 11 % of planner prompts exceed 32 768).
        stop()
    from .installers import installed
    exe = installed("ollama")
    if not exe:
        raise RuntimeError("Ollama is not installed; press Install first")
    if not 2048 <= context_length <= 262144:
        raise ValueError("context length must be 2048 to 262144")
    log = open(paths.logs_dir() / "ollama.log", "ab")
    env = {**os.environ, "PATH": env_path(), "OLLAMA_CONTEXT_LENGTH": str(context_length), "OLLAMA_KEEP_ALIVE": "30m",
           "OLLAMA_NUM_PARALLEL": "2", "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}
    proc = subprocess.Popen([exe, "serve"], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                            start_new_session=True)
    (paths.root() / STATE_FILE).write_text(json.dumps({"pid": proc.pid, "context_length": context_length,
                                                       "started_at": time.time()}))
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if version():
            return status()
        if proc.poll() is not None:
            raise RuntimeError(f"ollama serve exited with code {proc.returncode}; see data/local_llm/logs/ollama.log")
        time.sleep(0.3)
    raise RuntimeError("ollama serve did not answer within 30 s")


def unload_all() -> list[str]:
    """Ask the server to drop every model it holds in memory (keep_alive 0); they reload on the next request. Returns the names.
    vLLM sizes its KV cache from free memory, so a 22 GB model sitting idle in Ollama made it refuse a 64K window (measured
    2026-12-04: 4.96 GiB free of the 6.0 needed)."""
    names = []
    try:
        for m in loaded():
            name = m.get("name") if isinstance(m, dict) else None
            if name:
                httpx.post(base_url() + "/api/generate", json={"model": name, "keep_alive": 0}, timeout=10.0)
                names.append(name)
    except (httpx.HTTPError, ValueError, OSError):
        pass
    return names


def stop() -> dict:
    st = _state()
    pid = st.get("pid")
    if _pid_alive(pid):
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:
            os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        (paths.root() / STATE_FILE).unlink(missing_ok=True)
        return status()
    if version():
        raise RuntimeError("This Ollama server was not started by Prophet (the Ollama app or a service runs it). "
                           "Quit it there, or run `brew services stop ollama`.")
    return status()


def _pull_once(job, tag: str) -> str | None:
    """One /api/pull. Returns None on success or the error text."""
    layers: dict[str, tuple[int, int]] = {}
    last_line = 0.0
    with httpx.stream("POST", base_url() + "/api/pull", json={"model": tag, "stream": True},
                      timeout=httpx.Timeout(30.0, read=600.0)) as r:
        if r.status_code != 200:
            return f"HTTP {r.status_code}: {r.read().decode(errors='replace')[:300]}"
        for line in r.iter_lines():
            job.check()
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("error"):
                return str(d["error"])
            status = str(d.get("status") or "")
            if d.get("digest") and d.get("total"):
                layers[d["digest"]] = (int(d.get("completed") or 0), int(d["total"]))
            done = sum(c for c, _ in layers.values())
            total = sum(t for _, t in layers.values())
            if total:
                job.set(progress=done / total, detail=f"{status} · {done / 1e9:.2f} of {total / 1e9:.2f} GB")
            else:
                job.set(detail=status)
            now = time.monotonic()
            if not d.get("digest") or now - last_line > 5:
                job.say(f"{status}" + (f" {done / 1e9:.2f}/{total / 1e9:.2f} GB" if total else ""))
                last_line = now
            if status == "success":
                return None
    return "the pull stream ended without success"


def pull(job, tag: str) -> dict:
    """Job body: pull one model. A Hugging Face GGUF tag whose quantisation the repo does not have is retried once
    without the quantisation, so Ollama picks the repo's default (Q4_K_M when present)."""
    if not version():
        job.say("Ollama is not running; starting it.")
        start()
    job.say(f"Pulling {tag}")
    err = _pull_once(job, tag)
    if err and tag.startswith("hf.co/") and tag.count(":") == 1:
        bare = tag.rsplit(":", 1)[0]
        job.say(f"{err} — retrying as {bare}")
        err = _pull_once(job, bare)
        tag = bare
    if err:
        raise RuntimeError(err)
    names = [m["name"] for m in tags()]
    name = next((n for n in names if n == tag or n == f"{tag}:latest" or n.lower() == tag.lower()), tag)
    from .registry import remember
    remember("ollama", name, {"source": "ollama pull"})
    return {"model": name}


def delete(tag: str) -> None:
    r = httpx.request("DELETE", base_url() + "/api/delete", json={"model": tag}, timeout=30.0)
    if r.status_code not in (200, 404):
        raise RuntimeError(f"Ollama refused the delete: HTTP {r.status_code}")
    from .registry import forget
    forget("ollama", tag)
