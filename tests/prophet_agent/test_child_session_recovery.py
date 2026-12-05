"""A child killed before handback retains its own transcript and replays completed tools."""
import pytest

from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store


class Killed(BaseException):
    pass


class Brain:
    def __init__(self):
        self.parent_plans = 0
        self.child_plans = 0
        self.calls = 0

    def decide(self, messages, schema, name):
        self.calls += 1
        child = "sub-agent a1" in messages[1]["content"].split("Available tools")[0]
        if name == "eval":
            return {"verdict": "met", "reason": "observed", "answer": "The evidence is preserved.",
                    **({"findings": ["Evidence preserved"], "figures": []} if child else {})}
        if child:
            self.child_plans += 1
            return ({"action": "call_tool", "tool": "probe", "args": {"value": "canary"}, "rationale": "check"}
                    if self.child_plans == 1 else {"action": "finish", "rationale": "done"})
        self.parent_plans += 1
        return ({"action": "delegate", "task": "inspect canary", "agent_type": "general", "rationale": "delegate"}
                if self.parent_plans == 1 else {"action": "finish", "rationale": "done"})


def test_crash_before_child_report_reconstructs_completed_steps_without_tool_reexecution(tmp_path, monkeypatch):
    path = tmp_path / "m.sqlite"
    store = Store(path)
    mid = store.create_mission("inspect", {})
    executed = []
    tool = Tool("probe", lambda args, key: executed.append(key) or {"value": "canary"}, idempotent=False)
    brain = Brain()
    append = AgentSessions.append
    crashed = []

    def crash_on_report(self, mission_id, agent_id, kind, payload, **kwargs):
        if kind == "report" and not crashed:
            crashed.append(True)
            raise Killed()
        return append(self, mission_id, agent_id, kind, payload, **kwargs)

    monkeypatch.setattr(AgentSessions, "append", crash_on_report)
    program = goal_program("inspect", {"probe": tool}, brain, GoalConfig(auto_delegate=False))
    with pytest.raises(Killed):
        Runtime(store, owner="first").run(mid, program)
    sessions = AgentSessions(store)
    page = sessions.transcript(mid, "a1")
    assert any(e["kind"] == "step" and e["payload"]["name"].startswith("act:") for e in page["items"])
    assert not any(e["kind"] == "report" for e in page["items"])
    assert len(executed) == 1
    # Simulate the dead owner's lease expiring, then reopen the authoritative ledger.
    with store._tx() as c:
        c.execute("UPDATE missions SET lease_until=0 WHERE id=?", (mid,))
    store.close()
    reopened = Store(path)
    again = Runtime(reopened, owner="second").run(mid, program)
    assert again["status"] == "completed", again
    assert len(executed) == 1
    events = AgentSessions(reopened).transcript(mid, "a1")["items"]
    steps = [e["payload"]["index"] for e in events if e["kind"] == "step"]
    assert len(steps) == len(set(steps))
    assert sum(e["kind"] == "report" for e in events) == 1
