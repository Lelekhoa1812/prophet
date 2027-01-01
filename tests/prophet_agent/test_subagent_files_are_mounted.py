"""A new sub-agent's analysis cells get the files that earlier sub-agents wrote, mounted as the lead's are.

Motivation vs Logic
Motivation (panel round 20270101-123606, EPL): one sub-agent wrote pressure_effects.csv and cumulative_points.csv; the lead's
later tasks named them; the sub-agents that had to read them started with the lead's tool results only, so nothing was
mounted and two of the forecasts were never made. Since 27 December, 396 cells in 84 of 264 missions failed this way.
Logic: the lead's run list goes to the sub-agent for mounting only. Its prompt and its history stay as before.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime.goal import AUTO_CARRY_MAX, _auto_carry, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

from test_subagents import KeyedBrain

MADE = "a" * 32


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "files.sqlite")
    yield s
    s.close()


def _cell(run_id, *paths):
    return {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"ok": True, "run_id": run_id, "outputs": list(paths)}}


def test_a_later_sub_agent_gets_the_file_an_earlier_one_wrote(store):
    seen = []

    def sandbox(args, key):
        seen.append(args)
        return {"ok": True, "run_id": MADE, "outputs": ["out/pressure_effects.csv"] if "write" in args["code"] else []}

    brain = KeyedBrain(
        [{"action": "delegate", "task": "write the effects", "agent_type": "analyst", "rationale": "r"},
         {"action": "delegate", "task": "use the effects", "agent_type": "analyst", "rationale": "r"},
         {"action": "finish", "rationale": "d"}],
        {"sub-agent a1": [{"action": "tool", "tool": "sandbox_python", "args": {"code": "write"}, "rationale": "r"}],
         "sub-agent a2": [{"action": "tool", "tool": "sandbox_python", "args": {"code": "open('in/carried/pressure_effects.csv')"},
                           "rationale": "r"}]})
    mid = store.create_mission("g", {})
    Runtime(store).run(mid, goal_program("g", {"sandbox_python": Tool("sandbox_python", sandbox, idempotent=True)}, brain))
    use = next(a for a in seen if "pressure_effects" in a["code"])
    assert {"run_id": MADE, "file": "out/pressure_effects.csv"} in use.get("carry", [])


def test_the_agents_own_newer_file_wins_over_an_earlier_one():
    earlier = [("b" * 32, ("out/table.csv",))]
    out = _auto_carry({"code": "x"}, [_cell("c" * 32, "out/table.csv")], earlier)
    assert out["carry"] == [{"run_id": "c" * 32, "file": "out/table.csv"}]


def test_over_the_limit_the_files_the_code_names_are_kept():
    many = [(f"{i:032x}", (f"out/a{i:02d}.csv",)) for i in range(AUTO_CARRY_MAX + 5)]
    named = [("d" * 32, ("out/zz_effects.csv",))]
    out = _auto_carry({"code": "read('in/carried/zz_effects.csv')"}, [], named + many)
    files = [c["file"] for c in out["carry"]]
    assert len(files) == AUTO_CARRY_MAX and "out/zz_effects.csv" in files
