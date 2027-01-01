"""A carried file named with a wrong run id is found by its file name.

Motivation vs Logic
Motivation (panel rounds since 27 December, 168 refused cells in 29 missions): a model carrying an earlier file typed a
sub-agent's id ("a134") or mistyped the 32-character run id, and the cell was refused although the file name said plainly
which file it wanted.
Logic: only an output of an earlier run ("out/...") is looked up, and only when the given id does not hold it. One maker:
use it and say so. Two or more: refuse and list them. A real run on disk is left as given. (Owner, 2 January 2027.)
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime import goal
from prophet_agent.sandbox import runner
from prophet_agent.tools import sandbox_tool

A, B = "a" * 32, "b" * 32


def _made(run_id, *paths):
    return {"kind": "tool", "tool": "sandbox_python", "args": {},
            "result": {"ok": True, "run_id": run_id, "outputs": [f"{p} (9 bytes)" for p in paths]}}


def _carry(run_id, file="out/x.csv"):
    return {"code": "print(1)", "carry": [{"run_id": run_id, "file": file}]}


@pytest.mark.parametrize("typed", ["a134", "a" * 31, "a" * 34, "c" * 32])
def test_the_one_run_that_wrote_the_file_is_used(typed):
    out = goal._carry_by_name(_carry(typed), [_made(A, "out/x.csv"), _made(B, "out/y.csv")])
    assert out["carry"] == [{"run_id": A, "file": "out/x.csv", "was_run_id": typed}]


def test_a_run_a_sub_agent_started_with_counts():
    out = goal._carry_by_name(_carry("a7"), [], ((A, ("out/x.csv",)),))
    assert out["carry"][0]["run_id"] == A


def test_two_runs_that_wrote_it_are_listed_not_chosen():
    out = goal._carry_by_name(_carry("a7"), [_made(A, "out/x.csv"), _made(B, "out/x.csv")])
    assert out["carry"] == [{"run_id": "a7", "file": "out/x.csv", "written_by": [A, B]}]
    with pytest.raises(ValueError, match=f"out/x.csv was written by more than one run: {A}, {B}"):
        sandbox_tool.carried_inputs(out["carry"])


def test_a_right_id_and_an_unknown_file_are_left_alone():
    history = [_made(A, "out/x.csv")]
    for args in (_carry(A), _carry("a7", "out/none.csv"), _carry("18", "x.csv"), _carry("18", "in/x.csv"), {"code": "1"}):
        assert goal._carry_by_name(args, history) == args


def test_a_real_run_on_disk_is_left_as_given(monkeypatch, tmp_path):
    monkeypatch.setattr(goal, "SANDBOX_ROOT", tmp_path)
    (tmp_path / B / "out").mkdir(parents=True)
    (tmp_path / B / "out" / "x.csv").write_text("1")
    assert goal._carry_by_name(_carry(B), [_made(A, "out/x.csv")]) == _carry(B)


def test_the_cell_says_which_run_it_used(monkeypatch, tmp_path):
    for module in (runner, sandbox_tool):
        monkeypatch.setattr(module, "SANDBOX_ROOT", tmp_path)
    (tmp_path / A / "out").mkdir(parents=True)
    (tmp_path / A / "out" / "x.csv").write_text("v\n1\n")
    run = sandbox_tool.make_run()
    out = run({"code": "print(open('in/carried/x.csv').read())",
               "carry": [{"run_id": A, "file": "out/x.csv", "was_run_id": "a134"}]}, "d" * 32)
    assert out["ok"], out
    assert out["carry_note"] == f"carry: run 'a134' holds no out/x.csv; used {A}, the one earlier run that wrote it"
