"""The first accepted answer is read once by a critic; its objections are work for the lead, never a verdict."""
import pytest

from prophet_agent.runtime import goal as g
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

GOAL = "Why did the town's bus use fall last year?"
WRONG = {"problem": "The range is far too narrow.", "effect": "They would under-insure.", "changes_decision": True,
         "settle_by": "Measure past yearly moves."}


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "m.sqlite")
    yield s
    s.close()


class Brain:
    def __init__(self, objections):
        self.objections, self.asked, self.plans, self.judged = objections, [], [], []

    def decide(self, messages, schema, name):
        if name == "claim_check":          # the checker has nothing to flag; it is not a plan or a review
            return {"calculations": [], "claims": []}
        self.asked.append(name)
        if name == "review":
            if isinstance(self.objections, Exception):
                raise self.objections
            return {"objections": self.objections}
        if name == "eval":
            self.judged.append(messages[-1]["content"])
            return {"verdict": "met", "reason": "enough", "answer": "Fares rose."}
        self.plans.append(messages[-1]["content"])
        n = len(self.plans)
        if n in (1, 3):
            return {"action": "call_tool", "tool": "look", "args": {"n": n}, "rationale": "look"}
        return {"action": "finish", "rationale": "done", "conclusion": "Fares rose."}

    def write(self, messages):
        return "Fares rose."


def _run(store, brain, mid=None, **cfg):
    mid = mid or store.create_mission(GOAL, {"max_tool_calls": 20})
    tool = Tool("look", lambda args, key: {"ok": args.get("n")}, idempotent=True)
    cfg = {"reader_review": True, **cfg}
    return mid, Runtime(store, owner="r1").run(mid, goal_program(GOAL, {"look": tool}, brain, GoalConfig(max_iterations=8, **cfg)))


def test_objections_reach_the_lead_once_and_the_judge_still_decides(store):
    brain = Brain([WRONG])
    mid, _ = _run(store, brain)
    assert brain.asked.count("review") == 1 and brain.asked.count("eval") == 2
    assert "far too narrow" in brain.plans[2] and "not orders" in brain.plans[2]
    assert not any("far too narrow" in seen for seen in brain.judged), "COFFEE 2026-12-23: the judge took a wrong objection as proven"
    assert store.mission(mid)["status"] == "completed", "the same objections do not hold the second finish"


def test_an_objection_that_changes_nothing_does_not_send_the_work_back(store):
    brain = Brain([{**WRONG, "changes_decision": False}])
    mid, _ = _run(store, brain)
    assert brain.asked.count("eval") == 1 and store.mission(mid)["status"] == "completed"


def test_the_lead_answers_a_review_with_work_however_many_refusals_came_before():
    refused = [{"kind": "evaluation", "verdict": "not_met"}] * (g.FORCED_AFTER_REFUSAL + 1)
    assert not g._finish_refused_now(refused)
    assert g._finish_refused_now([*refused, {"kind": "evaluation", "verdict": "not_met", "review": "- too narrow"}])


def test_after_a_judgement_the_open_work_is_what_it_said_not_the_checklist(store):
    brain = Brain([WRONG])
    _run(store, brain)
    goal = "Forecast weekly bus use for the next year"
    brain = Brain([WRONG])
    mid = store.create_mission(goal, {"max_tool_calls": 20})
    tool = Tool("look", lambda args, key: {"ok": args.get("n")}, idempotent=True)
    Runtime(store, owner="r1").run(mid, goal_program(goal, {"look": tool}, brain, GoalConfig(max_iterations=8, reader_review=True)))
    before, after = brain.plans[0], brain.plans[2]
    assert "Mission checklist" in before and "The answer has been judged" not in before
    assert "Mission checklist" not in after and "The answer has been judged" in after
    assert "checklist item must be done now" not in after


def test_the_answer_written_after_a_review_gets_its_own_chance_to_source_new_figures(store):
    """The coffee copies of 2026-12-23: both rounds went on the first draft, so figures new in the rewrite could only end partial."""
    spent = [{"kind": "evaluation", "verdict": "not_met", "unverified": ["540"]}] * g.MAX_CORRECTIONS
    assert g._corrections(spent) == g.MAX_CORRECTIONS
    review = {"kind": "evaluation", "verdict": "not_met", "review": "- too narrow"}
    assert g._corrections([*spent, review]) == 0
    assert g._corrections([*spent, review, spent[0]]) == 1


def test_a_failed_review_never_costs_an_accepted_answer(store):
    mid, _ = _run(store, Brain(RuntimeError("model down")))
    assert store.mission(mid)["status"] == "completed"


def test_a_mission_stored_without_the_review_replays_without_it(store):
    mid, _ = _run(store, Brain([WRONG]), reader_review=False)
    again = Brain([WRONG])
    _run(store, again, mid)
    assert "review" not in again.asked


def test_the_writer_never_sees_an_agent_id():
    history = [{"kind": "subagent", "agent_id": "a1", "name": "Stocks and basis", "status": "met"},
               {"kind": "subagent", "agent_id": "a12", "task": "Find frost risk in Minas Gerais.", "status": "met"}]
    got = g._agents_by_name("Stocks fell (a1). [a12, met] sub-agent a12 says so. Paper sizes a4 and a123, file out/a12/x.csv stay.", history)
    assert '(our research on "Stocks and basis")' in got and '[our research on "Find frost risk in Minas Gerais", met]' in got
    assert "a4 and a123, file out/a12/x.csv" in got and "sub-agent our" not in got


class Sender(Brain):
    """A lead that would send researchers out for ever."""
    def decide(self, messages, schema, name):
        self.asked.append(name)
        if name == "eval":
            return {"verdict": "not_met", "reason": "no", "answer": "Fares rose."}
        if name != "plan":
            return {"objections": []}
        text = messages[-1]["content"]
        if "You are a sub-agent" in text or "researcher" in text.split("Goal:")[0]:
            return {"action": "finish", "rationale": "done", "conclusion": "Nothing found."}
        self.plans.append((text, "lanes" in schema["properties"]["action"]["enum"]))
        if self.plans[-1][1]:
            return {"action": "lanes", "rationale": "more", "lanes": [{"name": "n", "task": f"Find fares, route {len(self.plans)}"}]}
        return {"action": "finish", "rationale": "done", "conclusion": "Fares rose."}


def test_rounds_of_researchers_lead_to_a_draft_and_open_again_after_it(store, monkeypatch):
    """EVSHARE 2026-12-23: the same brief went out ten times before a word was written."""
    monkeypatch.setattr(g.lanes, "run_lanes", lambda *a, **k: [
        {"kind": "subagent", "agent_id": "a1", "status": "partial", "answer": "Nothing found.", "task": "t"},
        {"kind": "lanes", "lanes": [], "summary": "1 lanes"}])
    brain = Sender([])
    mid = store.create_mission(GOAL, {"max_tool_calls": 60})
    tool = Tool("look", lambda args, key: {"ok": 1}, idempotent=True)
    Runtime(store, owner="r1").run(mid, goal_program(GOAL, {"look": tool}, brain, GoalConfig(max_iterations=10)))
    offered = [o for _, o in brain.plans]
    assert offered and all(offered), "lanes stay on offer; the draft note does not strip them"
    assert "A draft of what their reports established is worth writing now" in brain.plans[5][0]
    assert "A draft of what their reports established is worth writing now" not in brain.plans[4][0]
    assert "the next step is the draft" not in brain.plans[5][0]
    assert "not from memory" in brain.plans[5][0]
    assert "been out 1 time since" in brain.plans[1][0]
