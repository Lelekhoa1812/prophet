"""Which local models exist, as the planner's catalogue sees them.

Motivation vs Logic
Motivation: the catalogue in nim/providers.py was fixed at import, but local models appear and disappear while Prophet runs
(a pull finishes, a vLLM server switches model). The planner, Settings and the model switcher must see them at once.
Logic: a local model's catalogue id is ``<provider>/<runtime id>`` (``ollama/qwen3:8b``, ``vllm/Qwen/Qwen3-8B``), so an Ollama
tag and a Hugging Face repo can never collide with each other or with a hosted model; the transport strips the prefix
before sending. Ollama's list is its live /api/tags joined with the models Prophet pulled (kept in
data/local_llm/models.json, so they still show while the server is down); vLLM's is the repos Prophet downloaded or served
plus whatever the server lists. Server checks are cached for a few seconds, because the catalogue is read on every
Settings view and planner choice.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any

from . import paths

LOCAL_PROVIDERS = ("ollama", "vllm", "strata")
CACHE_S = 4.0
_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, Any]] = {}


def catalog_id(provider: str, runtime_id: str) -> str:
    return f"{provider}/{runtime_id}"


def runtime_id(provider: str, model_id: str) -> str:
    prefix = f"{provider}/"
    return model_id[len(prefix):] if model_id.startswith(prefix) else model_id


def _file():
    return paths.root() / "models.json"


def _read() -> dict[str, dict[str, dict]]:
    try:
        d = json.loads(_file().read_text())
    except (OSError, ValueError):
        return {p: {} for p in LOCAL_PROVIDERS}
    return {p: dict(d.get(p) or {}) for p in LOCAL_PROVIDERS}


def _write(d: dict) -> None:
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2, sort_keys=True))
    tmp.replace(_file())


def remember(provider: str, rid: str, meta: dict | None = None) -> None:
    with _LOCK:
        d = _read()
        d[provider][rid] = {**d[provider].get(rid, {}), **(meta or {}), "added_at": d[provider].get(rid, {}).get("added_at") or time.time()}
        _write(d)
        _CACHE.clear()
    _reset_client(provider)


def forget(provider: str, rid: str) -> None:
    with _LOCK:
        d = _read()
        d[provider].pop(rid, None)
        _write(d)
        _CACHE.clear()
    _reset_client(provider)


def _reset_client(provider: str) -> None:
    try:
        from prophet_agent.nim.transport import reset_shared_client
        reset_shared_client(provider)
    except Exception:                                  # noqa: BLE001 - import cycles during startup
        pass


def known(provider: str) -> list[dict]:
    return [{"id": rid, **meta} for rid, meta in sorted(_read()[provider].items())]


def _cached(key: str, fn):
    now = time.monotonic()
    hit = _CACHE.get(key)
    if hit is not None and now - hit[0] < CACHE_S:
        return hit[1]
    value = fn()
    _CACHE[key] = (now, value)
    return value


def live(provider: str) -> list[str] | None:
    """Models the running server offers right now, or None when it is not running."""
    if provider == "ollama":
        from . import ollama
        def probe():
            if ollama.version() is None:
                return None
            return [m["name"] for m in ollama.tags()]
        return _cached("ollama", probe)
    if provider == "vllm":
        from . import vllm
        return _cached("vllm", vllm.served_models)
    if provider == "strata":
        from . import strata
        return _cached("strata", strata.served_models)
    return None


def listed(provider: str) -> list[tuple[str, str]]:
    """(runtime id, label) for every model to show: live first, then remembered ones not live."""
    live_ids = live(provider) or []
    remembered = _read()[provider]
    out: list[tuple[str, str]] = []
    for rid in [*live_ids, *[r for r in remembered if r not in live_ids]]:
        meta = remembered.get(rid, {})
        label = rid if provider == "ollama" else rid.split("/")[-1]
        if meta.get("params"):
            label += f" · {meta['params']}"
        out.append((rid, label))
    return out


def servable(provider: str, model_id: str) -> bool:
    return runtime_id(provider, model_id) in (live(provider) or [])


def server_up(provider: str) -> bool:
    return live(provider) is not None


def clear_cache() -> None:
    _CACHE.clear()
