"""A printed MAE or RMSE from a cell that transforms the data is said to be possibly on the transformed scale.

A live 120B answer reported an MAE of 0.0267 index points on a series near 7,400. Nothing is blocked: the note is a fact
for the planner, and it claims only what the cell shows (a transform and a scale-dependent error figure).
"""
from __future__ import annotations

import pytest

from prophet_agent.tools import sandbox_tool  # noqa: F401  (the package re-exports factories under module names)
import importlib

sbx = importlib.import_module("prophet_agent.tools.sandbox_tool")


@pytest.mark.parametrize("code", [
    "y = np.log(s)", "y = np.log1p(s)", "z = (s - s.mean()) / s.std()", "r = s.pct_change()", "d = s.diff()",
    "from sklearn.preprocessing import StandardScaler", "z = stats.zscore(s)",
])
def test_a_transform_with_a_printed_error_is_noted(code):
    note = sbx.error_scale_note(code, "MAE: 0.0267\n")
    assert note and "transform" in note and "series' units" in note


@pytest.mark.parametrize("stdout", ["rmse=0.01", "model MSE 3.1e-05", "Mean absolute error (MAE) = 0.02"])
def test_each_scale_dependent_error_is_seen(stdout):
    assert sbx.error_scale_note("np.log(s)", stdout)


@pytest.mark.parametrize("code,stdout", [
    ("y = s.rolling(3).mean()", "MAE 12.4"),          # no transform
    ("y = np.log(s)", "MASE 0.82  WAPE 0.04"),        # scale-free figures only
    ("y = np.log(s)", "done"),                        # no error figure
    ("print(math.log_file)", "MAE 1.0"),              # not a transform
])
def test_no_note_without_both(code, stdout):
    assert sbx.error_scale_note(code, stdout) is None


def test_the_planner_sees_the_note_from_a_stored_result():
    result = {"ok": True, "run_id": "a" * 32, "stdout": "MAE 0.0267", "stderr": "", "timed_out": False, "returncode": 0,
              "outputs": [], "memory_limit_enforced": False, "error_scale_note": "a fact about scale"}
    assert sbx.observe(result)["error_scale_note"] == "a fact about scale"


def test_a_run_records_the_note(monkeypatch):
    class _Res:
        def to_dict(self):
            return {"ok": True, "returncode": 0, "timed_out": False, "stdout": "MAE 0.0267\n", "stderr": "",
                    "run_id": "b" * 32, "outputs": [], "memory_limit_enforced": False}

    monkeypatch.setattr(sbx, "run_python", lambda *a, **k: _Res())
    out = sbx.make_run({})({"code": "import numpy as np\ny = np.log([1, 2])"}, "b" * 32)
    assert "error_scale_note" in out


def test_the_note_is_conditional_because_the_cell_may_not_use_the_transformed_values():
    note = sbx.error_scale_note("np.log(s)  # for a plot\nprint('MAE', mae_raw)", "MAE 12.4")
    assert "if the error was computed on" in note.lower()
