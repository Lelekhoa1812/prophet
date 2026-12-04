"""Install plans for Ollama, vLLM and LLMFit, chosen from the detected device, and the job that runs one.

Motivation vs Logic
Motivation: each runtime has a different official install path per OS and GPU, and some need administrator rights Prophet
does not have. A wrong guess wastes minutes or breaks a Python environment.
Logic: ``plan(runtime, device)`` returns the publisher's documented method for that device (sources in
research_notes/Local LLM inference setup/): Homebrew where present, the official one-line script otherwise, winget or the
official installer on Windows; for vLLM, vllm-metal on Apple silicon (its install.sh makes ~/.venv-vllm-metal), a uv venv with
the CUDA, ROCm or CPU wheel on Linux, and "use WSL2" on Windows. A plan that needs sudo, or a platform the runtime does not
support, is returned with ``runnable`` false and the exact command to run by hand, so the page never pretends.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import asdict, dataclass, field

from . import paths
from .device import DeviceInfo, env_path

RUNTIMES = ("ollama", "vllm", "llmfit")

OLLAMA_SH = "curl -fsSL https://ollama.com/install.sh | sh"
VLLM_METAL_SH = "curl -fsSL https://raw.githubusercontent.com/vllm-project/vllm-metal/main/install.sh | bash"
LLMFIT_SH = "curl -fsSL https://llmfit.axjns.dev/install.sh | sh -s -- --local"
DOCS = {
    "ollama": "https://github.com/ollama/ollama/blob/main/docs/README.md",
    "vllm": "https://docs.vllm.ai/en/latest/getting_started/installation/",
    "vllm-metal": "https://github.com/vllm-project/vllm-metal",
    "llmfit": "https://github.com/AlexsJones/llmfit",
}


@dataclass(frozen=True)
class Step:
    label: str
    command: list[str] | str        # argv, or one shell line when ``shell``
    shell: bool = False

    @property
    def display(self) -> str:
        return self.command if isinstance(self.command, str) else " ".join(self.command)


@dataclass(frozen=True)
class InstallPlan:
    runtime: str
    method: str                     # short name: "Homebrew", "vllm-metal script", "uv + CUDA wheel"
    steps: tuple[Step, ...]
    runnable: bool                  # Prophet can run it itself
    reason: str | None = None       # why not, when not runnable
    needs_admin: bool = False
    docs: str | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["steps"] = [{"label": s.label, "command": s.display} for s in self.steps]
        return d


def _sudo_ok() -> bool:
    if os.name == "nt":
        return False
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return True
    try:
        return subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _darwin_major() -> int:
    import platform
    try:
        return int(platform.release().split(".")[0])
    except ValueError:
        return 0


def plan(runtime: str, device: DeviceInfo, *, sudo_ok: bool | None = None) -> InstallPlan:
    if runtime not in RUNTIMES:
        raise ValueError(f"runtime must be one of {', '.join(RUNTIMES)}")
    brew = "brew" in device.package_managers
    if runtime == "ollama":
        if device.os == "macos":
            if brew:
                return InstallPlan("ollama", "Homebrew", (Step("Install Ollama", ["brew", "install", "ollama"]),), True,
                                   docs=DOCS["ollama"], notes=("Prophet starts `ollama serve` itself with a larger context window.",))
            return InstallPlan("ollama", "Official script", (Step("Install Ollama.app and the CLI", OLLAMA_SH, True),), True,
                               docs=DOCS["ollama"])
        if device.os == "linux":
            admin = _sudo_ok() if sudo_ok is None else sudo_ok
            return InstallPlan("ollama", "Official script", (Step("Install Ollama and its systemd service", OLLAMA_SH, True),),
                               admin, None if admin else "The script installs to /usr and needs sudo. Run it in a terminal, then press Check again.",
                               needs_admin=True, docs=DOCS["ollama"])
        if device.os == "windows":
            ps = ("$f=\"$env:TEMP\\OllamaSetup.exe\"; Invoke-WebRequest https://ollama.com/download/OllamaSetup.exe -OutFile $f; "
                  "Start-Process $f -ArgumentList '/SILENT' -Wait")
            return InstallPlan("ollama", "Official installer", (Step("Download and run OllamaSetup.exe",
                               ["powershell", "-NoProfile", "-Command", ps]),), True, docs=DOCS["ollama"],
                               notes=("No administrator rights needed.",))
    if runtime == "vllm":
        if device.os == "macos":
            if not device.apple_silicon:
                return InstallPlan("vllm", "Not supported", (), False, "vLLM on a Mac needs Apple silicon (vllm-metal). Use Ollama.",
                                   docs=DOCS["vllm-metal"])
            if _darwin_major() and _darwin_major() < 24:
                return InstallPlan("vllm", "Not supported", (), False, "vllm-metal needs macOS 15 or later.", docs=DOCS["vllm-metal"])
            return InstallPlan("vllm", "vllm-metal script", (Step("Install vLLM with the Metal backend (MLX)", VLLM_METAL_SH, True),),
                               True, docs=DOCS["vllm-metal"],
                               notes=(f"Creates {paths.metal_venv()} with Python 3.12; nothing else on the system changes.",))
        if device.os == "windows" and not device.wsl:
            return InstallPlan("vllm", "Not supported", (), False,
                               "vLLM does not run natively on Windows. Install it inside WSL2 (Ubuntu), or use Ollama.",
                               docs=DOCS["vllm"])
        venv = paths.prophet_vllm_venv()
        py = str(venv / "bin" / "python")
        extra: list[str] = {"cuda": ["--torch-backend=auto"], "rocm": ["--extra-index-url", "https://wheels.vllm.ai/rocm/"],
                            "cpu": ["--torch-backend", "cpu"]}.get(device.gpu_backend, ["--torch-backend", "cpu"])
        method = {"cuda": "uv + CUDA wheel", "rocm": "uv + ROCm wheel", "cpu": "uv + CPU wheel"}.get(device.gpu_backend, "uv")
        if "uv" not in device.package_managers:
            return InstallPlan("vllm", method, (), False, "uv is needed to build vLLM's environment. Install uv (https://docs.astral.sh/uv/), then press Install.",
                               docs=DOCS["vllm"])
        notes = ("CPU-only vLLM is slow; Ollama is the better choice without a GPU.",) if device.gpu_backend == "cpu" else ()
        return InstallPlan("vllm", method, (
            Step("Create vLLM's environment", ["uv", "venv", str(venv), "--python", "3.12"]),
            Step("Install vLLM", ["uv", "pip", "install", "--python", py, "vllm", *extra]),
        ), True, docs=DOCS["vllm"], notes=notes)
    # llmfit
    if device.os in ("macos", "linux"):
        if brew:
            return InstallPlan("llmfit", "Homebrew", (Step("Install llmfit", ["brew", "install", "alexsjones/llmfit/llmfit"]),),
                               True, docs=DOCS["llmfit"])
        return InstallPlan("llmfit", "Official script", (Step("Install llmfit to ~/.local/bin", LLMFIT_SH, True),), True,
                           docs=DOCS["llmfit"])
    if device.os == "windows":
        return InstallPlan("llmfit", "winget", (Step("Install llmfit", ["winget", "install", "--exact", "--id", "AlexsJones.llmfit",
                           "--accept-source-agreements", "--accept-package-agreements"]),), "winget" in device.package_managers,
                           None if "winget" in device.package_managers else "winget is missing; install llmfit with scoop (`scoop install llmfit`).",
                           docs=DOCS["llmfit"])
    return InstallPlan(runtime, "Not supported", (), False, f"No install path for {device.os}.")


def installed(runtime: str) -> str | None:
    """The installed binary's path, or None."""
    if runtime == "vllm":
        b = paths.vllm_binary()
        return str(b) if b else shutil.which("vllm", path=env_path())
    return shutil.which(runtime, path=env_path())


def version(runtime: str) -> str | None:
    exe = installed(runtime)
    if not exe:
        return None
    argv = [exe, "--version"]
    if runtime == "vllm":
        py = os.path.join(os.path.dirname(exe), "python")
        argv = [py, "-c", "import vllm;print(vllm.__version__)"] if os.path.exists(py) else argv
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=60, env={**os.environ, "PATH": env_path()})
    except (OSError, subprocess.SubprocessError):
        return None
    import re
    m = re.search(r"(\d+\.\d+(?:\.\d+)?(?:[\w.+-]*)?)", (out.stdout or "") + (out.stderr or ""))
    return m.group(1) if m else None


def run_plan(job, p: InstallPlan) -> dict:
    """Job body: run each step in order; stop at the first failure."""
    if not p.runnable:
        raise RuntimeError(p.reason or "this install cannot run here")
    for i, step in enumerate(p.steps, 1):
        job.set(progress=(i - 1) / max(1, len(p.steps)), detail=step.label)
        code = job.run(step.command, shell=step.shell)
        if code != 0:
            raise RuntimeError(f"{step.label} failed with exit code {code}")
    from .device import current
    current(refresh=True)
    where = installed(p.runtime)
    if not where:
        raise RuntimeError(f"the installer finished but {p.runtime} was not found afterwards")
    job.say(f"Installed: {where}")
    return {"path": where, "version": version(p.runtime)}
