"""vLLM: model download with byte progress, ``vllm serve`` start and stop, status.

Motivation vs Logic
Motivation: vLLM serves one model per process and downloads weights from Hugging Face on first start, silently, for minutes.
A person needs to see the download, know when the server can answer, and switch models without a terminal.
Logic: downloads go through huggingface_hub's ``snapshot_download`` into the shared HF cache (HF_HOME) in a worker thread,
while this job polls the bytes on disk against the repo's file sizes for progress. ``serve`` starts the installed ``vllm``
binary (vllm-metal's venv on Apple silicon, Prophet's venv elsewhere) on 127.0.0.1:8000 with ``--served-model-name`` set to the
repo id, streams its log into the job, and is ready when /v1/models lists the model. One server at a time: starting another
model stops the running one first. VLLM_BASE_URL points Prophet at a server it did not start.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from . import paths
from .device import env_path

DEFAULT_PORT = 8000
# Prophet's planner prompts averaged 25 531 tokens and reached 49 702 over 45 555 hosted calls (usage ledger, 2026-12-02 to
# 2026-12-04, measured); 11 % exceeded 32 768. A local window therefore defaults to 64K.
DEFAULT_MAX_LEN = 65536
STATE_FILE = "vllm_server.json"
WEIGHT_PATTERNS = ["*.json", "*.safetensors", "*.model", "*.txt", "*.jinja", "tokenizer*", "*.tiktoken", "*.py"]
DOWNLOAD_STALL_S = 240.0          # no new bytes for this long and the download job fails, naming the stall


def base_url() -> str:
    return (os.environ.get("VLLM_BASE_URL") or f"http://127.0.0.1:{DEFAULT_PORT}").rstrip("/").removesuffix("/v1")


def served_models() -> list[str] | None:
    """Ids the server lists, or None when no server answers."""
    try:
        r = httpx.get(base_url() + "/v1/models", timeout=2.0)
        if r.status_code != 200:
            return None
        return [m.get("id") for m in r.json().get("data") or [] if m.get("id")]
    except (httpx.HTTPError, ValueError):
        return None


def _state() -> dict:
    try:
        return json.loads((paths.root() / STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def status() -> dict:
    from .installers import installed
    from .registry import known
    served = served_models()
    st = _state()
    starting = _alive(st.get("pid")) and served is None
    return {"installed": installed("vllm"), "running": served is not None, "starting": starting,
            "endpoint": base_url(), "served": served or [], "managed": _alive(st.get("pid")),
            "model": st.get("model") if _alive(st.get("pid")) else None, "max_model_len": st.get("max_model_len"),
            "models": known("vllm"), "log": str(paths.logs_dir() / "vllm.log")}


# -- download --------------------------------------------------------------------------------------------------------

def _repo_dir(repo: str) -> Path:
    return paths.hf_cache() / f"models--{repo.replace('/', '--')}"


def _bytes_on_disk(folder: Path) -> int:
    """Bytes a repo holds: its own files plus the shared blobs its symlinks point to. huggingface_hub 2.x keeps weights in a
    shared content store and links them from the repo's blobs folder, so counting only regular files misses them."""
    if not folder.exists():
        return 0
    total, seen = 0, set()
    for p in folder.rglob("*"):
        try:
            real = p.resolve() if p.is_symlink() else p
            if real in seen or not real.is_file():
                continue
            seen.add(real)
            total += real.stat().st_size
        except OSError:
            continue
    return total


def _expected_bytes(repo: str) -> tuple[int, list[str]]:
    from fnmatch import fnmatch
    from huggingface_hub import HfApi
    info = HfApi().model_info(repo, files_metadata=True)
    files = [s for s in info.siblings or [] if any(fnmatch(s.rfilename.split("/")[-1], p) for p in WEIGHT_PATTERNS)]
    return sum(int(s.size or 0) for s in files), [s.rfilename for s in files]


def download(job, repo: str) -> dict:
    """Job body: download a Hugging Face repo's weights into the HF cache with progress, then register it."""
    from huggingface_hub import snapshot_download
    if "/" not in repo or repo.count("/") != 1 or any(c.isspace() for c in repo):
        raise ValueError("a vLLM model id is a Hugging Face repo such as Qwen/Qwen3-8B")
    job.say(f"Reading {repo} on Hugging Face")
    try:
        total, files = _expected_bytes(repo)
    except Exception as exc:                          # noqa: BLE001
        raise RuntimeError(f"Hugging Face does not list {repo}: {str(exc)[:200]} (gated repos need HF_TOKEN)") from None
    if not any(f.endswith(".safetensors") for f in files):
        raise RuntimeError(f"{repo} has no safetensors weights; vLLM cannot load it (GGUF repos go to Ollama)")
    job.say(f"{len(files)} files, {total / 1e9:.2f} GB")
    before = _bytes_on_disk(_repo_dir(repo))
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["path"] = snapshot_download(repo, allow_patterns=WEIGHT_PATTERNS)
        except Exception as exc:                      # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=work, daemon=True)
    t.start()
    last_have, last_move = before, time.monotonic()
    while t.is_alive():
        if job.cancelled:
            # snapshot_download cannot be interrupted from here, so the transfer thread is left to finish on its own. Say so,
            # rather than implying the download stopped. The model is not registered, and a new Download resumes from disk.
            job.say("Cancelled here, but the Hugging Face transfer cannot be interrupted from Prophet: it keeps running in "
                    "the background and writes to the cache until it finishes or fails. The model is not registered. "
                    "Press Download again to resume from the files on disk.")
            job.check()
        have = _bytes_on_disk(_repo_dir(repo))
        if have > last_have:
            last_have, last_move = have, time.monotonic()
        elif time.monotonic() - last_move > DOWNLOAD_STALL_S:
            # A hung connection shows as "running" forever otherwise. The files already on disk are kept.
            raise RuntimeError(f"no bytes arrived for {DOWNLOAD_STALL_S:.0f} s at {have / 1e9:.2f} GB: the transfer has "
                               "stalled. Press Download again; the files on disk are kept and the transfer resumes")
        if total:
            job.set(progress=min(0.99, have / total), detail=f"{have / 1e9:.2f} of {total / 1e9:.2f} GB")
        t.join(1.0)
    if "error" in box:
        raise RuntimeError(f"download failed: {str(box['error'])[:300]}")
    job.say(f"Saved to {box['path']} ({max(0, _bytes_on_disk(_repo_dir(repo)) - before) / 1e9:.2f} GB new, "
            f"{_bytes_on_disk(_repo_dir(repo)) / 1e9:.2f} GB in all)")
    from .registry import remember
    remember("vllm", repo, {"source": "hugging face", "size_gb": round(total / 1e9, 2)})
    return {"model": repo, "path": box["path"], "size_gb": round(total / 1e9, 2)}


def delete(repo: str) -> None:
    import shutil
    st = _state()
    if _alive(st.get("pid")) and st.get("model") == repo:
        raise RuntimeError("stop the vLLM server before deleting the model it serves")
    from huggingface_hub import scan_cache_dir
    info = scan_cache_dir()
    hashes = [rev.commit_hash for r in info.repos if r.repo_id == repo for rev in r.revisions]
    if hashes:
        info.delete_revisions(*hashes).execute()     # removes the shared blobs no other repo uses
    shutil.rmtree(_repo_dir(repo), ignore_errors=True)
    from .registry import forget
    forget("vllm", repo)


# -- serve -----------------------------------------------------------------------------------------------------------

def _stop_pid(pid: int | None) -> None:
    if not _alive(pid):
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        os.kill(pid, signal.SIGTERM)
    for _ in range(150):
        if not _alive(pid):
            return
        time.sleep(0.1)
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


def stop() -> dict:
    st = _state()
    if not _alive(st.get("pid")):
        if served_models() is not None:
            raise RuntimeError("This vLLM server was not started by Prophet; stop it where it runs.")
        return status()
    _stop_pid(st.get("pid"))
    (paths.root() / STATE_FILE).unlink(missing_ok=True)
    from prophet_agent.nim.transport import reset_shared_client
    reset_shared_client("vllm")
    return status()


def _model_config(repo: str) -> dict:
    snaps = sorted((_repo_dir(repo) / "snapshots").glob("*/config.json"), key=lambda p: p.stat().st_mtime)
    try:
        return json.loads(snaps[-1].read_text()) if snaps else {}
    except (OSError, ValueError):
        return {}


def rope_override(config: dict, max_model_len: int) -> dict | None:
    """A YaRN rope_scaling override when the window asked for is longer than the model was trained for, or None. Qwen
    documents YaRN for Qwen3 beyond its native window; the factor is the ratio of the window to the original positions."""
    native = config.get("max_position_embeddings")
    if not isinstance(native, int) or max_model_len <= native or config.get("rope_scaling"):
        return None
    original = config.get("original_max_position_embeddings") or (32768 if native == 40960 else native)
    factor = round(max_model_len / original + 0.004, 2)
    return {"rope_scaling": {"rope_type": "yarn", "factor": factor, "original_max_position_embeddings": original},
            "max_position_embeddings": max_model_len}


def serve(job, repo: str, max_model_len: int = DEFAULT_MAX_LEN, ready_s: float = 1800.0) -> dict:
    """Job body: start ``vllm serve <repo>`` and wait until it lists the model."""
    from .installers import installed
    exe = installed("vllm")
    if not exe:
        raise RuntimeError("vLLM is not installed; press Install first")
    if not 2048 <= max_model_len <= 262144:
        raise ValueError("max model length must be 2048 to 262144")
    st = _state()
    if _alive(st.get("pid")):
        job.say(f"Stopping the running server ({st.get('model')})")
        _stop_pid(st.get("pid"))
    elif served_models() is not None:
        raise RuntimeError("Another vLLM server already answers on this port and was not started by Prophet")
    port = base_url().rsplit(":", 1)[-1].split("/")[0]
    argv_base = [exe, "serve", repo, "--host", "127.0.0.1", "--port", port,
            "--served-model-name", repo,
            # One grammar backend for the whole engine. With "auto", vLLM picked xgrammar for one schema and guidance for
            # the next, then refused the second with HTTP 400 "only supports one backend per engine" (measured
            # 2026-12-04, vllm-metal 0.34.0.dev). Guidance covers the planner's schemas once if/then are dropped.
            "--structured-outputs-config", '{"backend": "guidance", "disable_any_whitespace": true}']
    from . import ollama
    freed = ollama.unload_all()
    if freed:
        job.say(f"Unloaded from Ollama to free memory: {', '.join(freed)} (it reloads on the next request)")
        time.sleep(2.0)
    requested = max_model_len
    for attempt in (1, 2, 3):
        try:
            return _launch(job, repo, argv_base, max_model_len, ready_s)
        except _WindowTooBig as big:
            # The KV cache must hold one full window; free memory decides how large that can be, and it changes with
            # whatever else is running (measured 2026-12-04: 65 536 needed 6.0 GiB, 4.96 GiB was free). vLLM prints the
            # largest window that fits, so retry once at that, rounded down to a multiple of 1024.
            if attempt == 3 or big.fits < 4096:
                raise RuntimeError(f"vllm cannot fit a {max_model_len}-token window in the memory available "
                                   f"(it estimates {big.fits}); free memory or pick a smaller window") from None
            max_model_len = big.fits // 1024 * 1024
            job.say(f"Window {requested} does not fit in free memory; retrying at {max_model_len}")


class _WindowTooBig(Exception):
    def __init__(self, fits: int):
        super().__init__(fits)
        self.fits = fits


_FITS = re.compile(r"estimated maximum model length is (\d+)")


def _launch(job, repo: str, argv_base: list[str], max_model_len: int, ready_s: float) -> dict:
    argv = argv_base + ["--max-model-len", str(max_model_len)]
    override = rope_override(_model_config(repo), max_model_len)
    if override:
        argv += ["--hf-overrides", json.dumps(override)]
        job.say(f"Window {max_model_len} is beyond the model's trained {_model_config(repo).get('max_position_embeddings')}: "
                f"YaRN factor {override['rope_scaling']['factor']}")
    log_path = paths.logs_dir() / "vllm.log"
    offset = log_path.stat().st_size if log_path.exists() else 0
    log = open(log_path, "ab")
    env = {**os.environ, "PATH": env_path(), "PYTHONUNBUFFERED": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1"}
    job.say("$ " + " ".join(argv))
    proc = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                            start_new_session=True)
    (paths.root() / STATE_FILE).write_text(json.dumps({"pid": proc.pid, "model": repo, "max_model_len": max_model_len,
                                                       "started_at": time.time()}))
    job.set(progress=None, detail="Loading the model")
    deadline = time.monotonic() + ready_s
    with open(log_path, "rb") as fh:
        fh.seek(offset)
        while time.monotonic() < deadline:
            for line in fh.read().decode(errors="replace").splitlines():
                job.say(line)
            if job.cancelled:
                _stop_pid(proc.pid)
                job.check()
            served = served_models()
            if served is not None and repo in served:
                job.say(f"Ready: {repo} at {base_url()}/v1")
                from prophet_agent.nim.transport import reset_shared_client
                reset_shared_client("vllm")
                from .registry import remember
                remember("vllm", repo, {"source": "vllm serve"})
                return {"model": repo, "endpoint": base_url() + "/v1"}
            if proc.poll() is not None:
                tail = fh.read().decode(errors="replace").splitlines()
                for line in tail:
                    job.say(line)
                (paths.root() / STATE_FILE).unlink(missing_ok=True)
                m = _FITS.search(_since(log_path, offset))
                if m:
                    raise _WindowTooBig(int(m.group(1)))
                raise RuntimeError(f"vllm serve exited with code {proc.returncode}; the log above says why")
            time.sleep(1.0)
    _stop_pid(proc.pid)
    raise RuntimeError(f"vllm serve was not ready within {ready_s / 60:.0f} minutes")


def _since(path: Path, offset: int) -> str:
    """Log text written after ``offset`` (the log is appended to across starts)."""
    try:
        with open(path, "rb") as fh:
            fh.seek(offset)
            return fh.read().decode(errors="replace")
    except OSError:
        return ""
