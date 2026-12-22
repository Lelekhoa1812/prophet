"""What an agent concludes reaches the writer, the judge and the lead whole (missions HOUSING and GOLD, 2026-12-22)."""
import pytest

from prophet_agent import prompts
from prophet_agent.runtime import goal
from prophet_agent.runtime.goal import PLAN_SCHEMA, as_question_action, goal_program
from prophet_agent.runtime.grounding import unverified
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

REPORT = ("Migration pushes prices up and rates hold them back; rates carry more weight. " * 12
          + "CLAIM | value=286,000 | unit=people | as_of=2026-12 | entity=Australia | source_id=S1 | quote=\"286,000 people\"")


class Brain:
    """The lead delegates when asked to, then finishes; every judge input and writer input is kept."""

    def __init__(self, lead, sub=(), verdicts=(), writes=True):
        self.lead, self.sub, self.verdicts, self.judged, self.drafts = list(lead), list(sub), list(verdicts), [], []
        if writes:
            self.write = self._write

    def decide(self, messages, schema, name):
        text = messages[1]["content"]
        if name == "eval":
            self.judged.append(text)
            return self.verdicts.pop(0) if self.verdicts else {"verdict": "met", "reason": "enough", "answer": "", "findings": []}
        return (self.sub if "sub-agent a1" in text.split("Available tools")[0] else self.lead).pop(0)

    def _write(self, messages):
        self.drafts.append(messages[-1]["content"])
        return "the written answer"


def _finish(conclusion=None):
    return {"action": "finish", "rationale": "done", **({"conclusion": conclusion} if conclusion else {})}


LOOK = {"action": "call_tool", "tool": "web_search", "args": {"q": "nom"}, "rationale": "r"}
SEARCH = {"web_search": Tool("web_search", lambda a, k: {"text": "286,000 people arrived"}, idempotent=True)}


@pytest.fixture
def run(tmp_path):
    store = Store(tmp_path / "s.sqlite")
    yield lambda brain: Runtime(store).run(store.create_mission("g", {}), goal_program("What drives prices?", SEARCH, brain))["result"]
    store.close()


def test_the_leads_whole_conclusion_is_the_writers_draft(run):
    brain = Brain([LOOK, _finish(REPORT)])
    assert run(brain)["answer"] == "the written answer"
    assert REPORT in brain.drafts[0]


def test_a_forecasts_conclusion_is_not_replaced_by_its_health_verdict(run, monkeypatch):
    monkeypatch.setattr(goal, "_stored_health_verdict", lambda history: "ok")
    brain = Brain([LOOK, _finish(REPORT)])
    run(brain)
    assert REPORT in brain.drafts[0] and "The health verdict is ok" in brain.drafts[0]


def test_a_researchers_report_is_judged_and_handed_to_the_lead_as_written(run):
    brain = Brain([{"action": "delegate", "task": "migration", "agent_type": "researcher", "rationale": "r"}, _finish("ok")],
                  sub=[LOOK, _finish(REPORT)])
    sub = next(h for h in run(brain)["evidence"] if h.get("kind") == "subagent")
    assert sub["answer"] == REPORT and sub["status"] == "met"
    assert "Written answer to judge:\n" + REPORT in brain.judged[0]


def test_a_report_judged_short_twice_still_reaches_the_lead(run):
    short = {"verdict": "not_met", "reason": "rates are missing", "answer": "", "findings": [],
             "untried_step": {"tool": "web_search", "what": "policy rate path"}}
    brain = Brain([{"action": "delegate", "task": "migration", "agent_type": "researcher", "rationale": "r"}, _finish("ok")],
                  sub=[LOOK, _finish(REPORT), _finish(REPORT)], verdicts=[short, short])
    sub = next(h for h in run(brain)["evidence"] if h.get("kind") == "subagent")
    assert sub["status"] == "partial" and REPORT in sub["answer"]


def test_a_later_finish_with_no_conclusion_keeps_the_report_already_written(run):
    """Half of the finishes in the runs of 2026-12-22 left it blank the second time, and the report was gone."""
    short = {"verdict": "not_met", "reason": "rates are missing", "answer": "a thin line", "findings": [],
             "untried_step": {"tool": "web_search", "what": "policy rate path"}}
    brain = Brain([{"action": "delegate", "task": "migration", "agent_type": "researcher", "rationale": "r"}, _finish("ok")],
                  sub=[LOOK, _finish(REPORT), _finish()], verdicts=[short, short])
    sub = next(h for h in run(brain)["evidence"] if h.get("kind") == "subagent")
    assert REPORT in sub["answer"]


@pytest.mark.parametrize("stamp", ["2026-12-22T10:32:35Z", "2026-12-22 10:32:35 UTC", "2026-12-22T10:32:35.123+00:00", "2026-12-22 10:32"])
def test_the_time_a_file_was_read_is_not_a_figure(stamp):
    assert unverified(f"Yahoo Finance, retrieved {stamp}.", [], "g") == []


def test_figures_beside_a_timestamp_are_still_checked():
    assert unverified("Retrieved 2026-12-22T10:32:35Z: 4,374 rows. Rose 32 points, then 35.", [], "g") == ["4,374", "32", "35"]


def test_a_conclusion_never_supports_its_own_figures():
    history = [{"kind": "finish", "rationale": "x", "conclusion": "Prices rise 4,321 points."}]
    assert unverified("Prices rise 4,321 points.", history, "g") == ["4,321"]


def test_a_finish_sent_as_a_tool_call_keeps_its_conclusion():
    plan = as_question_action({"action": "call_tool", "tool": "finish", "args": {"conclusion": REPORT}, "rationale": "r"})
    assert plan == {"action": "finish", "rationale": "r", "conclusion": REPORT}


def test_the_prompt_and_the_schema_name_the_same_field():
    assert "conclusion" in PLAN_SCHEMA["properties"] and "`conclusion`" in prompts.current("planner").text
