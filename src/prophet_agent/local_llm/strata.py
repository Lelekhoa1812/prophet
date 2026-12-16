"""Strata: the local model server of the Strata desktop app. Prophet connects to it; it never starts, stops or downloads for it.

Motivation vs Logic
Motivation: Strata runs Qwen4 on this machine through its own engine. Its Compact and Balanced files use a custom architecture
(qwen4exp) that Ollama and vLLM cannot load, so Strata is a separate local provider, not a third runtime Prophet installs.
OpenCode already talks to it on a fixed port, and Prophet should do the same without a terminal.
Logic: the OpenAI-compatible /v1/models on STRATA_BASE_URL (default http://127.0.0.1:18500, the port OpenCode uses), with the
bearer key in STRATA_API_KEY. Both are read from the process environment first and the git-ignored .env second, like every
other key. The context window is the server's own report (context_length, limit.context), never a setting of Prophet's.
A key the server refuses is reported as such, and a server that is not running as not running; the planner then uses a
hosted provider rather than failing silently.
"""
from __future__ import annotations

import os
from typing import Any

import httpx

from prophet_agent.config import ROOT, load_dotenv_values

DEFAULT_PORT = 18500
TIMEOUT_S = 3.0
KEY_VAR = "STRATA_API_KEY"
URL_VAR = "STRATA_BASE_URL"


def _env(name: str) -> str:
    """The process environment wins over .env, as for every key Prophet reads. Values are returned, never printed."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    return (load_dotenv_values(ROOT / ".env").get(name) or "").strip()


def base_url() -> str:
    """The server root, without /v1. A trailing slash or /v1 in STRATA_BASE_URL is accepted."""
    raw = _env(URL_VAR) or f"http://127.0.0.1:{DEFAULT_PORT}"
    return raw.rstrip("/").removesuffix("/v1")


def api_key() -> str | None:
    return _env(KEY_VAR) or None


def context_length(entry: dict[str, Any]) -> int | None:
    """The window the server reports for one model. Strata names it in several places across versions; the first one
    present wins, and None means the server did not say (Prophet then shows no window rather than guessing one)."""
    candidates = [
        entry.get("context_length"),
        (entry.get("limit") or {}).get("context"),
        entry.get("max_model_len"),
        (entry.get("meta") or {}).get("n_ctx"),
    ]
    for value in candidates:
        if isinstance(value, int) and value > 0:
            return value
    return None


def _models_payload() -> tuple[str, Any]:
    """(state, body). state is ok, unauthorised, error or down. Never raises."""
    headers = {"Authorization": f"Bearer {api_key()}"} if api_key() else {}
    try:
        r = httpx.get(base_url() + "/v1/models", headers=headers, timeout=TIMEOUT_S)
    except httpx.HTTPError:
        return "down", None
    if r.status_code in (401, 403):
        return "unauthorised", None
    if r.status_code != 200:
        return "error", r.status_code
    try:
        return "ok", r.json()
    except ValueError:
        return "error", r.status_code


def probe() -> dict[str, Any]:
    """Everything the page and the planner need: state, the endpoint, whether a key is set (never its value), and each
    model the server offers with the window it reports."""
    state, body = _models_payload()
    models: list[dict[str, Any]] = []
    if state == "ok":
        for entry in (body or {}).get("data") or []:
            mid = entry.get("id")
            if not mid:
                continue
            models.append({
                "id": mid,
                "context_length": context_length(entry),
                "max_output": (entry.get("limit") or {}).get("output"),
                "loaded": (entry.get("status") or {}).get("value") == "loaded",
                "input_modalities": (entry.get("architecture") or {}).get("input_modalities") or ["text"],
            })
    return {"state": state, "endpoint": base_url() + "/v1", "key_set": bool(api_key()), "models": models}


def served_models() -> list[str] | None:
    """Ids the server offers, or None when it is not running, refuses the key, or answers oddly. The registry caches it."""
    result = probe()
    if result["state"] != "ok":
        return None
    return [m["id"] for m in result["models"]]


def status() -> dict[str, Any]:
    """The Settings page's view. Adds a plain reason for each state a person can act on."""
    result = probe()
    reasons = {
        "ok": "Connected to Strata.",
        "unauthorised": f"Strata refused the key. Check {KEY_VAR} in .env against the key the Strata server issues.",
        "down": f"Strata is not running at {result['endpoint']}. Start Strata, or set {URL_VAR} in .env to its address.",
        "error": f"Strata answered at {result['endpoint']} but not with a model list.",
    }
    return {**result, "reason": reasons[result["state"]], "url_var": URL_VAR, "key_var": KEY_VAR}
