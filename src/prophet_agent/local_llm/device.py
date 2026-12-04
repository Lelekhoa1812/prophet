"""What machine Prophet runs on, so Settings can offer the install path that fits it.

Motivation vs Logic
Motivation: Ollama, vLLM and LLMFit install differently on macOS, Linux and Windows, and vLLM differs again by GPU (Apple
Metal through vllm-metal, NVIDIA CUDA, AMD ROCm, CPU). A person should not have to know which script is theirs.
Logic: one ``detect()`` call reads the OS, architecture, chip, memory, GPU backend, package managers and runtimes from
cheap local probes (platform, sysctl, /proc, nvidia-smi, rocminfo, PATH). Every probe is injectable so tests can fake a
Linux CUDA box or a Windows laptop on any machine. Nothing here installs or downloads anything.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from typing import Callable

Runner = Callable[[list[str]], str | None]
Which = Callable[[str], str | None]


def _run(argv: list[str]) -> str | None:
    """stdout of a short probe, or None when the program is missing, fails or hangs."""
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


@dataclass(frozen=True)
class DeviceInfo:
    os: str                     # "macos", "linux", "windows" or the raw platform name
    os_version: str
    arch: str                   # "arm64" or "x86_64" (normalised)
    chip: str                   # CPU or SoC name as the OS reports it
    memory_gb: float | None     # total RAM (unified memory on Apple silicon)
    gpu_backend: str            # "metal", "cuda", "rocm" or "cpu"
    gpu_name: str | None
    gpu_memory_gb: float | None
    apple_silicon: bool
    wsl: bool
    package_managers: list[str] = field(default_factory=list)   # brew, winget, scoop, apt, dnf, pacman, uv, pip
    tools: dict[str, str | None] = field(default_factory=dict)  # ollama, vllm, llmfit, curl, python3.12 -> path or None

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def label(self) -> str:
        mem = f", {self.memory_gb:.0f} GB" if self.memory_gb else ""
        gpu = {"metal": "Metal", "cuda": "CUDA", "rocm": "ROCm", "cpu": "CPU only"}[self.gpu_backend]
        return f"{self.chip} ({self.os} {self.arch}{mem}, {gpu})"


def _norm_arch(machine: str) -> str:
    m = machine.lower()
    if m in ("arm64", "aarch64"):
        return "arm64"
    if m in ("x86_64", "amd64"):
        return "x86_64"
    return m or "unknown"


def _os_name(system: str) -> str:
    return {"darwin": "macos", "linux": "linux", "windows": "windows"}.get(system.lower(), system.lower() or "unknown")


def _gb(n_bytes: float | None) -> float | None:
    return round(n_bytes / 1024 ** 3, 1) if n_bytes else None


def _memory(os_name: str, run: Runner) -> float | None:
    if os_name == "macos":
        out = run(["sysctl", "-n", "hw.memsize"])
        return _gb(float(out.strip())) if out and out.strip().isdigit() else None
    if os_name == "linux":
        try:
            text = open("/proc/meminfo").read()
        except OSError:
            return None
        m = re.search(r"MemTotal:\s+(\d+)\s+kB", text)
        return _gb(int(m.group(1)) * 1024) if m else None
    if os_name == "windows":
        out = run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"])
        return _gb(float(out.strip())) if out and out.strip().isdigit() else None
    return None


def _chip(os_name: str, run: Runner) -> str:
    if os_name == "macos":
        out = run(["sysctl", "-n", "machdep.cpu.brand_string"])
        if out and out.strip():
            return out.strip()
    if os_name == "linux":
        try:
            for line in open("/proc/cpuinfo"):
                if line.lower().startswith(("model name", "hardware")):
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine() or "unknown"


def _nvidia(run: Runner) -> tuple[str, float | None] | None:
    out = run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    if not out or not out.strip():
        return None
    name, _, mem = out.strip().splitlines()[0].partition(",")
    try:
        return name.strip(), round(float(mem.strip()) / 1024, 1)
    except ValueError:
        return name.strip(), None


def _rocm(run: Runner) -> str | None:
    out = run(["rocminfo"])
    if not out:
        return None
    m = re.search(r"Marketing Name:\s+(.*AMD.*|.*Radeon.*|.*Instinct.*)", out)
    return m.group(1).strip() if m else "AMD GPU"


def _is_wsl() -> bool:
    try:
        return "microsoft" in open("/proc/version").read().lower()
    except OSError:
        return False


PACKAGE_MANAGERS = ("brew", "winget", "scoop", "apt-get", "dnf", "pacman", "uv", "pip3")
TOOLS = ("ollama", "vllm", "llmfit", "curl", "python3.12", "nvidia-smi", "hf")


def _which(name: str) -> str | None:
    return shutil.which(name, path=env_path())


def detect(*, system: str | None = None, machine: str | None = None, run: Runner = _run, which: Which = _which,
           wsl: bool | None = None) -> DeviceInfo:
    """Probe this machine. ``system``, ``machine``, ``run`` and ``which`` are for tests."""
    os_name = _os_name(system or platform.system())
    arch = _norm_arch(machine or platform.machine())
    chip = _chip(os_name, run)
    memory = _memory(os_name, run)
    apple = os_name == "macos" and arch == "arm64"
    backend, gpu_name, gpu_mem = "cpu", None, None
    if apple:
        backend, gpu_name, gpu_mem = "metal", chip, memory           # unified memory: the GPU can address all of it
    elif (nv := _nvidia(run)) is not None:
        backend, gpu_name, gpu_mem = "cuda", nv[0], nv[1]
    elif os_name == "linux" and (amd := _rocm(run)) is not None:
        backend, gpu_name = "rocm", amd
    managers = [("apt" if m == "apt-get" else "pip" if m == "pip3" else m) for m in PACKAGE_MANAGERS if which(m)]
    tools = {t: which(t) for t in TOOLS}
    # A venv the vLLM installer made counts as installed even though it is not on PATH.
    from .paths import vllm_binary
    if not tools.get("vllm") and (bin_ := vllm_binary()) is not None:
        tools["vllm"] = str(bin_)
    return DeviceInfo(
        os=os_name, os_version=platform.release() if system is None else "", arch=arch, chip=chip, memory_gb=memory,
        gpu_backend=backend, gpu_name=gpu_name, gpu_memory_gb=gpu_mem, apple_silicon=apple,
        wsl=_is_wsl() if wsl is None else wsl, package_managers=managers, tools=tools,
    )


_CACHE: dict[str, DeviceInfo] = {}


def current(refresh: bool = False) -> DeviceInfo:
    """This machine, probed once per process unless ``refresh`` (after an install, tools on PATH change)."""
    if refresh or "d" not in _CACHE:
        _CACHE["d"] = detect()
    return _CACHE["d"]


def env_path() -> str:
    """PATH with the usual install folders added, so a tool Homebrew or a script just installed is found by a server that
    was started before it."""
    extra = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin"), os.path.expanduser("~/.cargo/bin")]
    parts = os.environ.get("PATH", "").split(os.pathsep)
    return os.pathsep.join(parts + [p for p in extra if p not in parts])
