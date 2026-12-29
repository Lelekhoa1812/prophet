"""Idle OpenMP threads wait passively in the API process and in sandbox children.

Under load, spin-waiting turned a one-second fit into minutes (the gate stalled near 80 %). The gate was fixed in
scripts/check.sh; the served product runs the same fits and needs the same setting. Only waiting changes, not results.
"""
import os
import subprocess
import sys
from pathlib import Path

from prophet_agent.sandbox.runner import _scrubbed_env


def test_sandbox_children_wait_passively(tmp_path):
    assert _scrubbed_env(tmp_path)["OMP_WAIT_POLICY"] == "PASSIVE"


def _policy_after_import(preset: str | None) -> str:
    env = {k: v for k, v in os.environ.items() if k != "OMP_WAIT_POLICY"}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    if preset:
        env["OMP_WAIT_POLICY"] = preset
    code = "import prophet_agent.api.__main__, os; print(os.environ.get('OMP_WAIT_POLICY'))"
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_the_api_sets_passive_waits_and_keeps_an_operator_choice():
    assert _policy_after_import(None) == "PASSIVE"
    assert _policy_after_import("ACTIVE") == "ACTIVE"
