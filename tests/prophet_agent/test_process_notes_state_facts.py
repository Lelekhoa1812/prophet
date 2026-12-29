"""The process notes state what is owed and what the gate found. They do not name the next tool call or the order of work.

The fact checks stay: a send-back on an unfinished forecast, an unexecuted selected tool or an objection still blocks. Only
the wording that tells the planner which call to make, or in what order, is removed.
"""
from pathlib import Path

from prophet_agent.runtime import goal

GOAL_SRC = (Path(__file__).resolve().parents[2] / "src" / "prophet_agent" / "runtime" / "goal.py").read_text(encoding="utf-8")

BANNED_ORDERS = (
    "do the work that settles it",
    "ahead of any usual step",
    "run forecast_report on it",
    "Establish missing inputs and invoke them",
    "invoke the selected tools using established inputs",
    "Take a different route",
    "find_in_page on a page already fetched",
)


def test_review_note_states_the_objections_without_ordering_the_work():
    assert "do the work that settles it" not in goal.REVIEW_NOTE
    assert "Where it is right" in goal.REVIEW_NOTE and "not orders" in goal.REVIEW_NOTE


def test_open_point_note_ranks_no_step_above_another():
    assert "ahead of any usual step" not in goal.OPEN_POINT_NOTE
    assert "open point" in goal.OPEN_POINT_NOTE


def test_forecast_owed_names_what_is_owed_without_the_call():
    assert "run forecast_report" not in goal.FORECAST_OWED
    assert "neither a stored forecast nor a range of your own" in goal.FORECAST_OWED


def test_no_process_note_in_goal_names_an_order_or_a_route():
    for phrase in BANNED_ORDERS:
        assert phrase not in GOAL_SRC, phrase
