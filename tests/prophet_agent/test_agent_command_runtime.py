"""Commands and A2A coordination are runtime behavior, including an uncooperative first plan."""
from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime
from prophet_agent.runtime.store import Store


class TeamBrain:
    def __init__(self):
        self.parent = 0
        self.child = {}
        self.calls = 0

    def decide(self, messages, schema, name):
        self.calls += 1
        text = messages[1]["content"].split("Available tools")[0]
        child = "a1" if "sub-agent a1" in text else "a2" if "sub-agent a2" in text else None
        if name == "eval":
            return {"verdict": "met", "reason": "evidence", "answer": "The team compared its findings.",
                    **({"findings": ["Checked"], "figures": []} if child else {})}
        if child:
            self.child[child] = self.child.get(child, 0) + 1
            if self.child[child] == 1:
                if child == "a1":
                    return {"action": "call_tool", "tool": "agent_messages",
                            "args": {"action": "send", "to": "main", "text": "Source audit complete"}, "rationale": "report"}
                return {"action": "call_tool", "tool": "agent_messages", "args": {"action": "roster"}, "rationale": "coordinate"}
            return {"action": "finish", "rationale": "done"}
        self.parent += 1
        if self.parent == 2:
            return {"action": "delegate", "tasks": [
                {"task": "Audit source coverage", "agent_type": "general", "deliverable": "Source findings"},
                {"task": "Review comparison method", "agent_type": "general", "deliverable": "Method findings"}],
                "rationale": "team plan"}
        return {"action": "finish", "rationale": "skip or finish"}


def test_agents_refuses_early_finish_and_persists_roster_messages_and_replay(tmp_path):
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("/agents compare sources and methods", {})
    brain = TeamBrain()
    program = goal_program("compare sources and methods", {}, brain,
                           GoalConfig(orchestrate=True, auto_delegate=False, max_iterations=6))
    out = Runtime(store).run(mid, program)
    assert out["status"] == "completed", out
    evidence = out["result"]["evidence"]
    assert any(h["kind"] == "orchestration_required" for h in evidence)
    assert len([h for h in evidence if h["kind"] == "subagent"]) == 2
    inbox = [h for h in evidence if h["kind"] == "agent_inbox"]
    assert inbox and inbox[0]["items"][0]["body"]["text"] == "Source audit complete"
    child = next(h for h in evidence if h.get("agent_id") == "a2")
    roster = next(h["result"]["items"] for h in child["evidence"] if h.get("tool") == "agent_messages")
    assert {r["agent_id"] for r in roster} == {"main", "a1", "a2"}
    sessions = AgentSessions(store)
    before = sessions.inbox(mid, "main")
    calls = brain.calls
    replay = Runtime(store).run(mid, program)
    assert replay["status"] == "completed", replay
    assert brain.calls == calls
    assert sessions.inbox(mid, "main") == before
