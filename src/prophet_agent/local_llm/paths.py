"""Where local-inference state lives: Prophet's own files under data/local_llm, and the vLLM virtual environments the
installers create (vllm-metal's default ``~/.venv-vllm-metal`` on Apple silicon, Prophet's own venv elsewhere)."""
from __future__ import annotations

import os
from pathlib import Path

from prophet_agent.config import DATA


def root() -> Path:
    p = DATA / "local_llm"
    p.mkdir(parents=True, exist_ok=True)
    return p


def jobs_dir() -> Path:
    p = root() / "jobs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = root() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def metal_venv() -> Path:
    """vllm-metal's install.sh default; VLLM_METAL_VENV overrides it there too (research notes, vllm.md)."""
    return Path(os.environ.get("VLLM_METAL_VENV") or Path.home() / ".venv-vllm-metal")


def prophet_vllm_venv() -> Path:
    return DATA / "local_llm" / "vllm-venv"


def vllm_binary() -> Path | None:
    for venv in (metal_venv(), prophet_vllm_venv()):
        for name in ("bin/vllm", "Scripts/vllm.exe"):
            cand = venv / name
            if cand.exists():
                return cand
    return None


def hf_cache() -> Path:
    home = os.environ.get("HF_HOME")
    return Path(home) / "hub" if home else Path.home() / ".cache" / "huggingface" / "hub"
