"""The lead may state a range of its own, as its judgement.

DENGUE (2026-12-23): no case history could be read, and the figure check takes out any number no tool printed, so an honest range had
no way into the answer. One lead invented a history to get one; the next declined to forecast, and the judge accepted that."""
import pytest

from prophet_agent.runtime import goal as g
from prophet_agent.runtime import grounding as gr
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

RANGE = {"what": "dengue cases in 2027", "low": 110000, "central": 210000, "high": 380000, "unit": "cases", "basis": "2026 level, El Nino"}


def _finish(*estimates):
    return {"kind": "finish", "rationale": "done", "conclusion": "Worse, about 999,111.", "estimates": list(estimates)}


def test_a_judged_range_may_stand_in_the_answer():
    text = "We judge 210,000 cases, between 110,000 and 380,000."
    assert gr.unverified(text, [], "")
    assert gr.unverified(text, [_finish(RANGE)], "") == []


def test_only_the_estimate_counts_not_the_words_around_it():
    noted = {**RANGE, "basis": "2022 had 367,729 cases"}
    assert gr.unverified("In 2022 there were 367,729 cases.", [_finish(noted)], "") == ["367,729"]
    assert gr.unverified("About 999,111 cases.", [_finish(RANGE)], "")


def test_a_newer_estimate_replaces_the_older_one():
    newer = {**RANGE, "low": 120000, "central": 250000, "high": 500000}
    assert gr.unverified("We judge 210,000 cases.", [_finish(RANGE), _finish(newer)], "")


@pytest.mark.parametrize("bad", [{**RANGE, "low": 400000}, {"what": "x", "central": 3}, {**RANGE, "high": float("nan")}])
def test_a_range_out_of_order_or_incomplete_is_not_recorded(bad):
    assert g._estimates({"action": "finish", "estimates": [bad]}) == []


def test_the_judge_reads_the_estimate_and_the_mission_finishes_with_it(tmp_path):
    seen = []

    class Brain:
        def decide(self, messages, schema, name):
            if name == "eval":
                seen.append(messages[-1]["content"])
                return {"verdict": "met", "reason": "enough", "answer": "x"}
            if not seen and not getattr(self, "looked", False):
                self.looked = True
                return {"action": "call_tool", "tool": "look", "args": {}, "rationale": "look"}
            return {"action": "finish", "rationale": "done", "conclusion": "Worse than 2026.", "estimates": [RANGE]}

        def write(self, messages):
            return "We judge 210,000 cases, between 110,000 and 380,000."

    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("How bad will it be?", {"max_tool_calls": 5})
    tool = Tool("look", lambda args, key: {"ok": 1}, idempotent=True)
    out = Runtime(store, owner="r").run(mid, goal_program("How bad will it be?", {"look": tool}, Brain(), GoalConfig(max_iterations=5)))
    store.close()
    assert "El Nino" in seen[0] and "210,000" in out["result"]["answer"]


FORECAST = {"question_type": "forecast"}


def test_a_forecast_with_nothing_behind_it_is_owed_once():
    bare = {"kind": "finish", "rationale": "done"}
    assert g._forecast_owed(FORECAST, bare, [])
    assert not g._forecast_owed(FORECAST, bare, [{"kind": "forecast_owed"}])
    assert not g._forecast_owed({"question_type": "explain"}, bare, []) and not g._forecast_owed({}, bare, [])
    assert not g._forecast_owed(FORECAST, _finish(RANGE), [])


def test_a_forecast_a_sub_agent_stored_is_not_owed():
    ran = {"kind": "tool", "tool": "forecast_report", "result": {"ok": True}}
    assert not g._forecast_owed(FORECAST, {}, [{"kind": "subagent", "agent_id": "a1", "evidence": [ran]}])
    assert g._forecast_owed(FORECAST, {}, [{**ran, "error": "no series"}])


def test_a_finish_sent_as_a_tool_call_keeps_its_estimates():
    plan = g.as_question_action({"action": "call_tool", "tool": "finish", "rationale": "r", "args": {"conclusion": "c",
                                                                                                "estimates": [RANGE]}})
    assert plan["action"] == "finish" and g._estimates(plan) == [RANGE]


def test_a_brief_that_names_a_tool_gets_it():
    tools = {n: None for n in ("backtest_series", "forecast_report", "web_search", "board")}
    spec = {"task": "Run backtest_series on the saved series, then board the result.", "deliverable": "the forecast_report run id"}
    assert g._tools_in_brief(spec, tools) == ["backtest_series", "forecast_report"]
    assert g._tools_in_brief({"task": "Search the web for a forecast"}, tools) == []


def _pack(point=(39825.468, 40458.875), low=(39455.69, 39797.152), high=(40188.839, 41013.355)):
    forecast = {"point": list(point), "quantiles": {"0.1": list(low), "0.9": list(high)}, "future_dates": ["2026-11-30", "2027-05-31"]}
    return {"kind": "tool", "tool": "forecast_report", "result": {"ok": True, "forecast": forecast}, "full": {"forecast": forecast}}


def test_the_stored_forecast_cannot_come_back_as_an_estimate_with_another_range():
    again = {**RANGE, "what": "retail turnover", "low": 39100, "central": 40459, "high": 41800}
    own = {**again, "low": 41000, "central": 42000, "high": 43500}
    assert g._estimates({"action": "finish", "estimates": [again, own]}, [_pack()]) == [own]


HEAD = "The 80% prediction interval for May 2027 is **$39,100 million to $41,800 million**."
TAIL = "\n\n**Accuracy check (computed from the stored backtest):** 80% range of the 7-step total: 279,963 to 282,027."


def test_a_range_with_its_unit_twice_is_read_and_repaired_and_the_computed_total_is_left_alone():
    check = pq.check_answer_ranges(HEAD, [_pack()])
    assert check and not check["ok"]
    fixed = pq.replace_band(HEAD + TAIL, [_pack()])
    assert "$39,797 million to $41,013 million" in fixed and "279,963 to 282,027" in fixed
    assert pq.replace_band("The outlook is mixed." + TAIL, [_pack()]).endswith("279,963 to 282,027.")


def test_a_range_in_another_unit_is_not_overwritten():
    text = "The likely range is $39.1 billion to $41.8 billion."
    assert pq.replace_band(text, [_pack()]) == text
