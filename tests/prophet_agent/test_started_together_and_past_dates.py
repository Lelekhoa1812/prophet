"""Two facts stated to the models (31 December 2026).

Motivation: about 3% of sub-agent reports on saved runs said a report from a sub-agent started beside it was missing, and a
few answers listed an already released publication as coming up. Neither was said anywhere in the text the models read.
Logic: state the fact; no step is ordered.
"""
from __future__ import annotations

from prophet_agent import prompts
from prophet_agent.runtime.goal import NEW_WORK, PLAN_SCHEMA
from prophet_agent.runtime.lanes import lane_brief


def test_a_lane_is_told_that_the_others_started_with_it():
    text = lane_brief("a2")
    assert "not handed over yet is not there to read" in text


def test_the_planner_is_told_that_agents_listed_together_start_together():
    for key in ("tasks", "lanes"):
        assert PLAN_SCHEMA["properties"][key]["description"] == NEW_WORK
    assert "another's report cannot be read until that one has finished" in NEW_WORK


def test_the_answer_writer_is_told_a_past_date_is_not_coming_up():
    text = " ".join(prompts.current("composer").text.split())
    assert "A date before the run's date has passed" in text
