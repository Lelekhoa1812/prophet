"""A continued mission whose stored steps no longer match the code carries on from its evidence (runtime/carry.py)."""
from __future__ import annotations

import pytest

from prophet_agent.runtime import carry
from prophet_agent.runtime.goal import BRANCH_BLOCK, GoalConfig, goal_program
from prophet_agent.runtime.runner import ReplayDiverged, Runtime, Tool
from prophet_agent.runtime.store import Store

GOAL = "Why did the town's bus use fall?"
FINISH = {"action": "finish", "rationale": "done"}
MET = {"verdict": "met", "reason": "answered", "answer": "Bus use fell to 41 trips."}


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "carry.sqlite")
    yield s
    s.close()


class Brain:
    def __init__(self, plans, evals):
        self.queues, self.seen = {"plan": list(plans), "eval": list(evals)}, []

    def decide(self, messages, schema, name):
        self.seen.append((name, str(messages)))
        queue = self.queues["plan" if name == "plan" else "eval"]
        if not queue:
            raise AssertionError(f"no decision scripted for {name}")
        return queue.pop(0)


def call(k):
    return {"action": "call_tool", "tool": "look", "args": {"k": k}, "rationale": "work"}


def setup(calls):
    def look(args, key):
        calls.append(args["k"])
        return {"trips": 40 + args["k"]}
    return {"look": Tool("look", look, idempotent=False)}


def run(store, mid, tools, brain, segment):
    store.set_budget(mid, {**store.mission(mid)["budget"], "segment": segment})
    cfg = GoalConfig(max_iterations=2, segment=segment, report_document=False)
    return Runtime(store, owner=f"p{segment}").run(mid, goal_program(GOAL, tools, brain, cfg))


def first_part(store, calls):
    mid = store.create_mission(GOAL, {"max_seconds": 900})
    tools = setup(calls)
    first = run(store, mid, tools, Brain([call(1), call(2)], [{"verdict": "not_met", "reason": "more to find"}]), 0)
    assert first["status"] == "checkpoint", first
    return mid, tools


def rename(store, mid, old, new):
    """What a change to the loop does: another step is asked for at a stored position."""
    with store._tx() as c:
        assert c.execute("UPDATE steps SET name=? WHERE mission_id=? AND name=?", (new, mid, old)).rowcount == 1


def test_a_diverged_replay_carries_on_with_the_stored_evidence(store):
    calls: list[int] = []
    mid, tools = first_part(store, calls)
    rename(store, mid, "messages:d0:1", "gone:d0:1")
    before = {r["idx"] for r in store.steps(mid)}
    brain = Brain([call(3), FINISH], [MET])
    got = run(store, mid, tools, brain, 1)
    assert got["status"] == "completed", got
    assert calls == [1, 2, 3], "finished tool calls are never run again"
    assert "41" in brain.seen[0][1] and "42" in brain.seen[0][1], "the planner reads what the first part found"
    assert before < {r["idx"] for r in store.steps(mid)}, "stored steps stay as they are"
    assert [e for e in store.events(mid, 0) if e["kind"] == "mission.carried"]


def test_a_carried_part_replays_after_a_crash(store):
    calls: list[int] = []
    mid, tools = first_part(store, calls)
    rename(store, mid, "messages:d0:1", "gone:d0:1")

    class Crash(BaseException):
        pass

    class Dies(Brain):
        def decide(self, messages, schema, name):
            if not self.queues["plan"]:
                raise Crash
            return super().decide(messages, schema, name)

    with pytest.raises(Crash):
        run(store, mid, tools, Dies([call(3)], []), 1)
    mark = store.mission(mid)["budget"]["carry"]
    store.release_lease(mid, "p1")
    brain = Brain([FINISH], [MET])
    assert run(store, mid, tools, brain, 1)["status"] == "completed"
    assert calls == [1, 2, 3] and store.mission(mid)["budget"]["carry"] == mark, "resumed from the same mark, nothing re-run"
    assert brain.seen[0][0] == "plan", "only the decision that was missing is asked for"


def test_an_unchanged_mission_replays_as_before(store):
    calls: list[int] = []
    mid, tools = first_part(store, calls)
    assert run(store, mid, tools, Brain([FINISH], [MET]), 1)["status"] == "completed"
    assert "carry" not in store.mission(mid)["budget"]


def test_nothing_new_since_the_last_mark_is_a_failure_not_a_loop(store):
    mid, _ = first_part(store, [])
    made = carry.mark(store, mid, 2, BRANCH_BLOCK)
    store.set_budget(mid, {"carry": made})
    assert carry.mark(store, mid, 2, BRANCH_BLOCK) is None


def test_agents_keep_their_reports_and_their_numbers(store):
    from prophet_agent.runtime.agent_sessions import AgentSessions
    mid = store.create_mission(GOAL, {})
    store.acquire_lease(mid, "t", 300)
    agents = AgentSessions(store)
    agents.create(mid, "main", mode="lead", agent_type="orchestrator", brief=GOAL, status="running")
    for a in ("a1", "a2"):
        agents.create(mid, a, parent_agent_id="main", mode="lane", agent_type="researcher", brief=f"brief {a}")
    agents.append(mid, "a1", "report", {"kind": "subagent", "agent_id": "a1", "status": "met", "answer": "fares rose 9%"})
    store.finish_step(mid, 2, "plan:d0:0", {"v": {"action": "lanes"}})
    store.finish_step(mid, 7 * BRANCH_BLOCK + 3, "act:d1.a2:0", {"v": {"kind": "tool", "tool": "look", "result": {"km": 12}}})
    made = carry.mark(store, mid, 0, BRANCH_BLOCK)
    assert made["idx"] == 7, "a new fan-out must not reuse the numbers of an old one"
    rows = carry.history(store, mid, made, lambda read: f"read {len(read)} results")
    got = {r["agent_id"]: r for r in rows if r["kind"] == "subagent"}
    assert got["a1"]["answer"] == "fares rose 9%"
    assert (got["a2"]["status"], got["a2"]["answer"]) == ("partial", "read 1 results")
    assert got["a2"]["evidence"][0]["result"] == {"km": 12}


def test_another_program_still_reports_the_divergence(store):
    mid = store.create_mission("x", {})
    Runtime(store, owner="a").run(mid, lambda c: c.step("one", lambda _c: 1))
    got = Runtime(store, owner="b").run(mid, lambda c: c.step("two", lambda _c: 1))
    assert got["status"] == "failed" and ReplayDiverged.__name__ in got["error"]
