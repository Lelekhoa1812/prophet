"""Plan first (opt-in): a planning call writes a plan, the run pauses on a question showing it, and the person's approval or
typed change is what the run reads. A run without the option asks nothing, as before."""
from prophet_agent.api.service import MissionService
from prophet_agent.runtime.goal import goal_program, GoalConfig
from prophet_agent.runtime.runner import Runtime
from prophet_agent.tools import default_tools


class Brain:
    def __init__(self):
        self.plan_first_calls = 0
        self.planner_contexts = []

    def decide(self, messages, schema, name):
        if name == "plan_first":
            self.plan_first_calls += 1
            return {"plan": "Figures: next quarter demand. Data: the uploaded sales file. Stop early if the file is empty."}
        if name == "plan":
            self.planner_contexts.append("\n".join(str(m.get("content", "")) for m in messages))
            return {"action": "finish", "rationale": "done"}
        return {"verdict": "met", "reason": "ok", "answer": "all good"}


def _service(tmp_path):
    return MissionService(tmp_path / "plan_first.sqlite", lambda *a, **k: Brain(), default_tools())


def _program(brain, plan_first):
    return goal_program("Forecast next quarter demand", {}, brain, GoalConfig(plan_first=plan_first))


def test_a_run_without_the_option_asks_nothing(tmp_path):
    service = _service(tmp_path)
    mid = service.store.create_mission("Forecast next quarter demand", {})
    brain = Brain()
    out = Runtime(service.store).run(mid, _program(brain, plan_first=False))
    assert out["status"] == "completed"
    assert brain.plan_first_calls == 0
    assert service.store.conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0


def test_a_run_with_the_option_pauses_on_the_plan_and_approval_runs_it(tmp_path):
    service = _service(tmp_path)
    mid = service.store.create_mission("Forecast next quarter demand", {"plan_first": True})
    brain = Brain()
    paused = Runtime(service.store).run(mid, _program(brain, plan_first=True))
    assert paused["status"] != "completed", "the run did not wait for the approval"
    row = service.store.conn.execute("SELECT id, payload_json FROM questions").fetchone()
    assert row is not None and "uploaded sales file" in row["payload_json"]
    service.store.answer_question(row["id"], {"Plan": "Approve"})
    out = Runtime(service.store).run(mid, _program(brain, plan_first=True))
    assert out["status"] == "completed"
    assert brain.plan_first_calls == 1, "the plan was written again on resume"
    assert any("Approved plan" in c for c in brain.planner_contexts)


def test_a_typed_change_reaches_the_planner_and_the_plan_is_not_written_again(tmp_path):
    service = _service(tmp_path)
    mid = service.store.create_mission("Forecast next quarter demand", {"plan_first": True})
    brain = Brain()
    Runtime(service.store).run(mid, _program(brain, plan_first=True))
    row = service.store.conn.execute("SELECT id FROM questions").fetchone()
    service.store.answer_question(row["id"], {"Plan": "use the region split, not the national total"})
    out = Runtime(service.store).run(mid, _program(brain, plan_first=True))
    assert out["status"] == "completed"
    assert brain.plan_first_calls == 1
    assert any("use the region split, not the national total" in c for c in brain.planner_contexts)
    assert not any("Approved plan (the person approved" in c for c in brain.planner_contexts)


def test_the_request_and_service_store_the_option(tmp_path):
    from prophet_agent.api.app import MissionIn
    assert MissionIn(goal="Forecast gold", plan_first=True).plan_first is True
    assert MissionIn(goal="Forecast gold").plan_first is False
    service = _service(tmp_path)
    mid = service.create("Forecast gold", plan_first=True)
    assert service.store.mission(mid)["budget"]["plan_first"] is True
    assert "plan_first" not in service.store.mission(service.create("Forecast gold"))["budget"]
