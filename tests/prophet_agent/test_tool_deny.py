"""A tool the person turned off for an answer is refused before it runs: its function is not called, nothing is recorded in the
ledger, and the program sees the refusal. An answer with no list runs every tool, as before."""
import pytest

from prophet_agent.api.app import MissionIn
from prophet_agent.api.service import MissionService
from prophet_agent.runtime.runner import ArgumentRejected, Runtime, Tool
from prophet_agent.tools import default_tools


def _tmp(name):
    import tempfile
    return f"{tempfile.mkdtemp()}/{name}"


def _tool_program(calls: dict, tool_name: str):
    ran = {"n": 0}

    def tool_fn(args, key):
        ran["n"] += 1
        return {"value": 42}

    tool = Tool(tool_name, tool_fn, idempotent=True)

    def program(ctx):
        def act(c):
            try:
                return {"result": c.call(tool, {})}
            except ArgumentRejected as exc:
                return {"refused": str(exc)}
        out = ctx.step("act", act)
        calls.update(ran)
        return {"status": "met", "answer": str(out)}
    return program


def _run(store, goal: str, budget: dict, tool_name: str):
    mid = store.create_mission(goal, budget)
    calls: dict = {}
    out = Runtime(store).run(mid, _tool_program(calls, tool_name))
    return mid, out, calls


def test_a_denied_tool_is_refused_and_its_function_never_runs(tmp_path):
    service = MissionService(tmp_path / "d.sqlite", lambda model=None: None, default_tools())
    mid, out, calls = _run(service.store, "Forecast the gold price", {"denied_tools": ["web_fetch"]}, "web_fetch")
    assert out["status"] == "completed"
    assert calls["n"] == 0, "the denied tool's function was called"
    assert "turned off for this answer" in out["result"]["answer"], "the program was told the call was refused"
    assert "Use another tool" not in out["result"]["answer"]
    assert service.store.tool_results(mid, "web_fetch") == []
    assert service.store.tool_args(mid, "web_fetch") == [], "a refused call left a ledger row"


def test_a_tool_not_on_the_list_runs_as_before(tmp_path):
    service = MissionService(tmp_path / "d2.sqlite", lambda model=None: None, default_tools())
    _, out, calls = _run(service.store, "Forecast the gold price", {"denied_tools": ["web_fetch"]}, "sandbox_python")
    assert out["status"] == "completed" and calls["n"] == 1


def test_an_answer_without_a_list_runs_every_tool(tmp_path):
    service = MissionService(tmp_path / "d3.sqlite", lambda model=None: None, default_tools())
    _, out, calls = _run(service.store, "Forecast the gold price", {}, "web_fetch")
    assert out["status"] == "completed" and calls["n"] == 1


def test_the_service_stores_the_list_and_refuses_an_unknown_name(tmp_path):
    service = MissionService(tmp_path / "d4.sqlite", lambda model=None: None, default_tools())
    known = next(iter(default_tools()))
    mid = service.create("Forecast the gold price", denied_tools=[known, known])
    assert service.store.mission(mid)["budget"]["denied_tools"] == [known]
    with pytest.raises(ValueError, match="unknown tool name"):
        service.create("Forecast the gold price", denied_tools=["no_such_tool"])


def test_the_request_accepts_a_list_of_tool_names():
    assert MissionIn(goal="Forecast gold", denied_tools=["web_fetch"]).denied_tools == ["web_fetch"]
    assert MissionIn(goal="Forecast gold").denied_tools == []


def test_the_planner_is_not_offered_a_turned_off_tool():
    """The planner's tool list comes from the goal program's dictionary; a turned-off tool is left out of it."""
    from prophet_agent.runtime import goal as goal_module
    seen = {}

    def fake_run(ctx, brain, goal, tools, cfg, context, history):
        seen["names"] = sorted(tools)
        return {"status": "met", "answer": "ok"}

    class Brain:
        pass

    service = MissionService(_tmp("planner.sqlite"), lambda model=None: None, default_tools())
    mid = service.store.create_mission("Forecast gold", {"denied_tools": ["web_fetch"]})
    tools = {"web_fetch": Tool("web_fetch", lambda a, k: {}), "sandbox_python": Tool("sandbox_python", lambda a, k: {})}
    original = goal_module._run
    goal_module._run = fake_run
    try:
        Runtime(service.store).run(mid, goal_module.goal_program("Forecast gold", tools, Brain()))
    finally:
        goal_module._run = original
    assert seen["names"] == ["sandbox_python"]
