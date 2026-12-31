"""A sub-agent's report loses the lines that state a figure its own tools never printed (owner, 31 December 2026).

Motivation vs Logic
Motivation (AUD/USD run, 2026-12-31): a sub-agent wrote regression coefficients and an R-squared that no cell printed. Its
figures were marked and listed, the lead quoted them anyway, and the run's figure check matched them to unrelated numbers.
Logic: the lead is handed the report without those lines, told which figures were left out. Nothing is blocked. What the
sub-agent wrote is kept for audit.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime import grounding
from prophet_agent.runtime.goal import GoalConfig, _one_agent, _view
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

ANSWER = ("# Driver analysis\n"
          "The regression used 197 months.\n"
          "Iron ore carries a coefficient of 0.31 and the model explains 53% of the variance.\n"
          "The VIX reading was printed by the cell.")


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "rejected.sqlite")
    yield s
    s.close()


class Queue:
    def __init__(self, plans, evals):
        self.plans, self.evals = list(plans), list(evals)

    def decide(self, messages, schema, name):
        queue = self.plans if name == "plan" else self.evals
        if not queue:
            raise AssertionError(f"the brain was asked for {name} but no decision is scripted")
        return queue.pop(0)


def _run(store, tool_result, verdict):
    tools = {"a": Tool("a", lambda args, key: tool_result, idempotent=True)}
    finish = {"action": "finish", "rationale": "done"}
    brain = Queue(plans=[{"action": "call_tool", "tool": "a", "args": {}, "rationale": "look"}, *[finish] * 8],
                  evals=[verdict] * 8)
    seen = {}
    spec = {"agent_type": "general", "task": "run the driver regression"}

    def program(ctx):
        seen["obs"] = _one_agent(ctx, brain, spec, 1, tools, GoalConfig(max_iterations=10, tool_budget=6), "", [])
        return {"status": "done"}

    mid = store.create_mission("run the driver regression", {"max_tool_calls": 6, "max_seconds": 900})
    Runtime(store, owner="p1").run(mid, program)
    return seen["obs"]


# The run of 31 December: the judge found the report short twice, so it reached the lead as a partial report.
SHORT = {"verdict": "not_met", "answer": ANSWER, "reason": "the regression was never run",
         "untried_step": {"tool": "a", "what": "run the regression"},
         "findings": ["iron ore coefficient is 0.31", "the sample has 197 months"], "figures": []}
MET = {**SHORT, "verdict": "met", "reason": "done"}


@pytest.mark.parametrize("verdict", [SHORT, MET], ids=["judged-short", "judged-met"])
def test_the_lead_does_not_receive_the_lines_or_findings_with_unprinted_figures(store, verdict):
    obs = _run(store, {"ok": True, "months": 197}, verdict)
    shown = obs["answer"].split("[Left out")[0]
    assert "coefficient of 0.31" not in shown and "53%" not in shown, obs["answer"]
    assert "The regression used 197 months." in shown
    assert obs["findings"] == ["the sample has 197 months"], obs["findings"]
    assert "0.31" in obs["unverified"], "the lead is still told which figures were rejected"
    assert "coefficient of 0.31" not in str(_view(obs))


def test_a_report_whose_figures_were_all_printed_is_unchanged(store):
    verdict = {"verdict": "met", "answer": "The sample has 197 months.", "reason": "done",
               "findings": ["197 months"], "figures": []}
    obs = _run(store, {"ok": True, "months": 197}, verdict)
    assert obs["answer"] == "The sample has 197 months." and "answer_as_written" not in obs


def test_a_figure_is_matched_whole_not_inside_another_number():
    text = "In 2015 the rate rose.\nThe score was 0.3159.\nThe beta was 0.31."
    kept, taken = grounding.strip_unverified(text, ["5", "0.31"])
    assert kept == "In 2015 the rate rose.\nThe score was 0.3159."
    assert taken == ["0.31"]


def test_a_figure_followed_by_a_percent_sign_or_stars_is_still_found():
    text = "Explains 53% of it.\nt = 2.31**\nKept line."
    kept, taken = grounding.strip_unverified(text, ["53", "2.31"])
    assert kept == "Kept line." and taken == ["53", "2.31"]


def test_a_figure_after_a_comma_is_found_and_a_thousands_group_is_not():
    assert grounding.strip_unverified("values 0.31,0.45 here\nkept", ["0.45"]) == ("kept", ["0.45"])
    assert grounding.strip_unverified("it cost 5,500 units", ["500"]) == ("it cost 5,500 units", [])
    assert grounding.strip_unverified("at 1,200,450 in all", ["450"]) == ("at 1,200,450 in all", [])


def test_findings_that_are_not_a_list_are_left_alone():
    from prophet_agent.runtime.goal import _leave_out_rejected
    obs = {"answer": "Beta 0.31 found.", "findings": "Beta 0.31 found", "evidence": []}
    _leave_out_rejected(obs, ["0.31"])
    assert obs["findings"] == "Beta 0.31 found" and "Left out" in obs["answer"]


# Owner, 31 December, after the second live run: figures the lead wrote into the task stay, and a long paragraph loses only
# the sentence at fault.

PARAGRAPH = ("- The report ran. Backtest MASE was 0.3401. The adjusted forecast is 0.6520 in January. The centre moves down.\n"
             "| Jan | 0.6520 |\n"
             "1. Beta is 0.6520. It was not re-run, e.g. for the U.S. Fed series.")


def test_only_the_sentence_with_the_figure_goes():
    kept, taken = grounding.strip_unverified(PARAGRAPH, ["0.6520"], by_sentence=True)
    assert taken == ["0.6520"]
    assert kept == ("- The report ran. Backtest MASE was 0.3401. The centre moves down.\n"
                    "1. It was not re-run, e.g. for the U.S. Fed series."), kept


def test_a_figure_given_in_the_task_stays_and_is_still_marked():
    from prophet_agent.runtime.goal import _leave_out_rejected
    obs = {"task": "Report it. Include the backtest MASE 0.3401.", "answer": PARAGRAPH, "findings": ["MASE 0.3401"],
           "evidence": []}
    _leave_out_rejected(obs, ["0.3401", "0.6520"])
    assert "Backtest MASE was 0.3401." in obs["answer"] and "adjusted forecast" not in obs["answer"], obs["answer"]
    assert obs["findings"] == ["MASE 0.3401"]
    assert "0.3401" in obs["unverified"]
    assert "Left out" in obs["answer"] and "0.6520" in obs["answer"].split("[Left out")[1]


def test_a_report_whose_only_unprinted_figures_came_from_the_task_is_untouched():
    from prophet_agent.runtime.goal import _leave_out_rejected
    obs = {"task": "Use 0.3401.", "answer": "MASE 0.3401 held.", "evidence": []}
    _leave_out_rejected(obs, ["0.3401"])
    assert obs["answer"] == "MASE 0.3401 held." and "answer_as_written" not in obs


def test_a_bare_small_number_in_the_task_does_not_save_the_same_number_elsewhere():
    from prophet_agent.runtime.goal import _leave_out_rejected
    obs = {"task": "Compare 3 regions over 12 months.", "answer": "Sales rose 3 times in the north.\nKept.", "evidence": []}
    _leave_out_rejected(obs, ["3"])
    assert obs["answer"].startswith("Kept."), obs["answer"]


def test_a_title_abbreviation_does_not_split_a_sentence():
    kept, _ = grounding.strip_unverified("Growth was 3.5% in Dr. Smith's view. It rose.", ["3.5%"], by_sentence=True)
    assert kept == "It rose."


# Owner, 1 January 2027: both ways a report is trimmed hand the lead the values the calls did print.
@pytest.mark.parametrize("verdict", [SHORT, MET], ids=["judged-short", "judged-met"])
def test_the_lead_is_shown_the_table_the_calls_printed(store, verdict):
    obs = _run(store, {"ok": True, "months": 197, "columns": ["driver", "coefficient"], "first_rows": [["Iron ore", "0.44"]]},
               verdict)
    assert "Iron ore, 0.44" in obs["answer"], obs["answer"]
