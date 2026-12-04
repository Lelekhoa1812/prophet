"""LLMFit: which models fit this machine, read from ``llmfit --json`` and resolved to an Ollama tag and a vLLM model id.

Motivation vs Logic
Motivation: a person rarely knows a model id or whether a model fits their memory. llmfit scores thousands of models
against the detected hardware (fit, speed, quality, context), but its output is a terminal table or a large JSON blob, and
its names are Hugging Face repos, not the tags Ollama pulls.
Logic: run ``llmfit --json recommend`` (read-only, about a second) with the person's filters, keep the fields a picker needs,
and resolve each model once, here, to what each runtime takes: Ollama gets ``ollama_name`` when llmfit knows one, else
``hf.co/<gguf repo>:<quant>`` from ``gguf_sources``; vLLM gets the Hugging Face repo when its format suits the device's vLLM
(MLX or safetensors on vllm-metal, safetensors on CUDA, never GGUF or bitsandbytes on Metal). The web page never builds an id.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from .device import DeviceInfo, env_path

USE_CASES = ("general", "coding", "reasoning", "chat", "multimodal", "embedding")
RUNTIMES = ("any", "mlx", "llamacpp", "vllm")
FITS = ("perfect", "good", "marginal")
# Publishers whose repos are original weights or widely used conversions. Used for the "well-known publishers" filter that
# hides the long tail of personal fine-tunes llmfit also ranks; it hides nothing from a search.
KNOWN_PUBLISHERS = frozenset({
    "deepseek-ai", "qwen", "meta-llama", "google", "mistralai", "microsoft", "ibm-granite", "nvidia", "openai", "allenai",
    "huggingfacetb", "zai-org", "thudm", "moonshotai", "tiiuae", "01-ai", "cohereforai", "coherelabs", "mlx-community",
    "lmstudio-community", "unsloth", "bartowski", "ggml-org", "nousresearch", "baidu", "tencent", "xiaomimimo",
    "liquidai", "stepfun-ai", "internlm", "openbmb", "minimaxai", "inclusionai", "servicenow-ai", "upstage", "ai21labs",
})
Runner = Callable[[list[str], float], tuple[int, str, str]]


def _run(argv: list[str], timeout: float) -> tuple[int, str, str]:
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env={"PATH": env_path(), "HOME": _home(),
                                                                                    "NO_COLOR": "1"})
    return p.returncode, p.stdout, p.stderr


def _home() -> str:
    import os
    return os.path.expanduser("~")


def binary() -> str | None:
    return shutil.which("llmfit", path=env_path())


class LlmfitError(RuntimeError):
    pass


@dataclass(frozen=True)
class FitModel:
    name: str                       # Hugging Face repo as llmfit names it
    publisher: str
    known_publisher: bool
    params_b: float | None
    parameter_count: str | None
    category: str | None
    use_case: str | None
    fit: str                        # Perfect, Good, Marginal, Too Tight
    run_mode: str | None            # GPU, CPU+GPU, CPU
    runtime: str | None             # what llmfit would run it with: MLX, llama.cpp, vLLM
    score: float | None
    score_parts: dict[str, float]
    estimated_tps: float | None
    memory_required_gb: float | None
    memory_available_gb: float | None
    utilization_pct: float | None
    disk_size_gb: float | None
    best_quant: str | None
    context_length: int | None
    capabilities: list[str]
    release_date: str | None
    is_moe: bool
    installed: bool
    ollama_tag: str | None          # what `ollama pull` takes; None when no GGUF build is known
    ollama_source: str | None       # "ollama library", "hugging face gguf" or None
    vllm_id: str | None             # what `vllm serve` takes; None when the format does not suit this device's vLLM
    vllm_note: str | None           # why vllm_id is None, in words
    gguf_repos: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


_GGUF_QUANT = re.compile(r"^(?:I?Q\d[\w]*|F16|BF16|F32)$", re.IGNORECASE)
_MLX_TO_GGUF = {"mlx-8bit": "Q8_0", "mlx-6bit": "Q6_K", "mlx-4bit": "Q4_K_M", "mlx-3bit": "Q3_K_M"}


def gguf_quant(raw: dict) -> str:
    """The GGUF quantisation to ask Ollama for: llmfit's best quantisation when it is a GGUF one, else the GGUF peer of its
    MLX choice (8-bit -> Q8_0), else the model's own default, else Q4_K_M."""
    best = str(raw.get("best_quant") or "")
    if _GGUF_QUANT.match(best):
        return best.upper()
    if best.lower() in _MLX_TO_GGUF:
        quant = _MLX_TO_GGUF[best.lower()]
        # llmfit sizes its MLX pick for the weights alone. An 8-bit GGUF of a large model leaves too little room for the
        # context cache and everything else on the machine, so above 40 % of memory the 4-bit build is asked for instead.
        params, avail = raw.get("params_b"), raw.get("memory_available_gb")
        if quant in ("Q8_0", "Q6_K") and isinstance(params, (int, float)) and isinstance(avail, (int, float)) and avail > 0:
            bytes_per = 1.07 if quant == "Q8_0" else 0.82
            if params * bytes_per > 0.4 * avail:
                return "Q4_K_M"
        return quant
    own = str(raw.get("quantization") or "")
    return own.upper() if _GGUF_QUANT.match(own) else "Q4_K_M"


def resolve_ollama(raw: dict) -> tuple[str | None, str | None]:
    """(tag, source) for Ollama. llmfit's ``ollama_name`` is an Ollama library tag (deepseek-r1:7b). Otherwise a GGUF repo
    on Hugging Face is pulled as hf.co/<repo>:<quant>; when the model's own repo is a GGUF repo it is used directly."""
    if raw.get("ollama_name"):
        return str(raw["ollama_name"]), "ollama library"
    repos = [s.get("repo") for s in raw.get("gguf_sources") or [] if isinstance(s, dict) and s.get("repo")]
    name = str(raw.get("name") or "")
    if not repos and "gguf" in name.lower():
        repos = [name]
    if repos:
        return f"hf.co/{repos[0]}:{gguf_quant(raw)}", "hugging face gguf"
    return None, None


def resolve_vllm(raw: dict, device: DeviceInfo | None) -> tuple[str | None, str | None]:
    """(model id, reason when none) for vLLM on this device. vLLM loads Hugging Face repos; GGUF repos are not supported
    here. On Apple silicon (vllm-metal, MLX underneath) bitsandbytes, GPTQ, AWQ and FP8 checkpoints are CUDA-only formats."""
    name = str(raw.get("name") or "")
    low = name.lower()
    if not name:
        return None, "no repo name"
    if "gguf" in low or str(raw.get("format") or "").lower() == "gguf" and "gguf" in low:
        return None, "GGUF repo: use Ollama for this one"
    metal = device is not None and device.gpu_backend == "metal"
    if metal and any(t in low for t in ("bnb", "bitsandbytes", "gptq", "awq", "fp8", "nvfp4", "exl2")):
        return None, "CUDA-only quantisation; pick the MLX or full-precision repo"
    if device is not None and device.gpu_backend == "cpu" and device.os != "linux":
        return None, "vLLM needs a GPU on this OS"
    return name, None


def normalise(raw: dict, device: DeviceInfo | None) -> FitModel:
    name = str(raw.get("name") or "")
    publisher = str(raw.get("provider") or name.split("/")[0] if "/" in name else raw.get("provider") or "")
    tag, source = resolve_ollama(raw)
    vid, why = resolve_vllm(raw, device)
    parts = raw.get("score_components") if isinstance(raw.get("score_components"), dict) else {}
    num = lambda k: (float(raw[k]) if isinstance(raw.get(k), (int, float)) else None)  # noqa: E731
    return FitModel(
        name=name, publisher=publisher, known_publisher=publisher.lower() in KNOWN_PUBLISHERS,
        params_b=num("params_b"), parameter_count=raw.get("parameter_count"), category=raw.get("category"),
        use_case=raw.get("use_case"), fit=str(raw.get("fit_label") or raw.get("fit_level") or ""),
        run_mode=raw.get("run_mode_label") or raw.get("run_mode"), runtime=raw.get("runtime_label") or raw.get("runtime"),
        score=num("score"), score_parts={k: float(v) for k, v in parts.items() if isinstance(v, (int, float))},
        estimated_tps=num("estimated_tps"), memory_required_gb=num("memory_required_gb"),
        memory_available_gb=num("memory_available_gb"), utilization_pct=num("utilization_pct"),
        disk_size_gb=num("disk_size_gb"), best_quant=raw.get("best_quant"),
        context_length=raw.get("context_length") if isinstance(raw.get("context_length"), int) else None,
        capabilities=[str(c) for c in raw.get("capability_ids") or raw.get("capabilities") or []],
        release_date=raw.get("release_date"), is_moe=bool(raw.get("is_moe")),
        installed=bool(raw.get("installed")), ollama_tag=tag, ollama_source=source, vllm_id=vid, vllm_note=why,
        gguf_repos=[s["repo"] for s in raw.get("gguf_sources") or [] if isinstance(s, dict) and s.get("repo")],
        notes=[str(n) for n in raw.get("notes") or []][:6],
    )


def recommend_argv(*, limit: int = 60, use_case: str | None = None, runtime: str | None = None, min_fit: str | None = None,
                   capability: str | None = None, max_context: int | None = None) -> list[str]:
    """The llmfit command line for one query. Every value is checked against llmfit's own choices before it is passed."""
    if not 1 <= limit <= 500:
        raise ValueError("limit must be 1 to 500")
    argv = ["llmfit", "--json", "recommend", "-n", str(limit), "--no-dashboard"]
    if use_case:
        if use_case not in USE_CASES:
            raise ValueError(f"use case must be one of {', '.join(USE_CASES)}")
        argv += ["--use-case", use_case]
    if runtime and runtime != "any":
        if runtime not in RUNTIMES:
            raise ValueError(f"runtime must be one of {', '.join(RUNTIMES)}")
        argv += ["--force-runtime" if runtime == "llamacpp" else "--runtime", runtime]
    if min_fit:
        if min_fit not in FITS:
            raise ValueError(f"fit must be one of {', '.join(FITS)}")
        argv += ["--min-fit", min_fit]
    if capability:
        caps = [c.strip() for c in capability.split(",") if c.strip()]
        if any(c not in ("vision", "tool_use", "audio", "tts") for c in caps):
            raise ValueError("capability must be vision, tool_use, audio or tts")
        argv += ["--capability", ",".join(caps)]
    if max_context:
        if not 512 <= max_context <= 1_048_576:
            raise ValueError("max_context must be 512 to 1048576")
        argv += ["--max-context", str(max_context)]
    return argv


_RESULT_CACHE: dict[tuple, tuple[float, dict]] = {}
CACHE_S = 120.0


def recommend(device: DeviceInfo | None, *, run: Runner = _run, known_only: bool = False, query: str | None = None,
              **filters: Any) -> dict:
    """llmfit's ranking for this machine: {"system": {...}, "models": [FitModel dict, ...], "elapsed_s", "command"}.
    ``query`` keeps models whose name contains every word; ``known_only`` keeps well-known publishers."""
    exe = binary()
    if exe is None:
        raise LlmfitError("llmfit is not installed; install it from Settings first")
    argv = recommend_argv(**filters)
    key = tuple(argv)
    hit = _RESULT_CACHE.get(key)
    if hit is not None and time.monotonic() - hit[0] < CACHE_S:
        data, elapsed = hit[1], 0.0
    else:
        t0 = time.monotonic()
        try:
            code, out, err = run([exe, *argv[1:]], 60.0)
        except subprocess.TimeoutExpired:
            raise LlmfitError("llmfit took longer than 60 s") from None
        elapsed = round(time.monotonic() - t0, 2)
        if code != 0:
            raise LlmfitError(f"llmfit failed: {(err or out).strip()[:300]}")
        try:
            data = json.loads(out)
        except ValueError:
            raise LlmfitError("llmfit did not return JSON") from None
        _RESULT_CACHE[key] = (time.monotonic(), data)
    models = [normalise(m, device) for m in data.get("models") or [] if isinstance(m, dict)]
    if known_only:
        models = [m for m in models if m.known_publisher]
    if query:
        words = [w.lower() for w in query.split() if w]
        models = [m for m in models if all(w in m.name.lower() for w in words)]
    return {"system": data.get("system") or {}, "models": [m.to_dict() for m in models], "elapsed_s": elapsed,
            "command": " ".join(argv)}


def system_info(run: Runner = _run) -> dict | None:
    exe = binary()
    if exe is None:
        return None
    try:
        code, out, _ = run([exe, "--json", "system"], 30.0)
        return json.loads(out) if code == 0 else None
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return None


def version(run: Runner = _run) -> str | None:
    exe = binary()
    if exe is None:
        return None
    try:
        code, out, _ = run([exe, "--version"], 10.0)
    except (subprocess.TimeoutExpired, OSError):
        return None
    m = re.search(r"(\d+\.\d+\.\d+)", out or "")
    return m.group(1) if code == 0 and m else None
