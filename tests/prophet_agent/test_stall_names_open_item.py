"""Removing the checklist next-mark must not hide open items from the stall notice.

The notice still names an unfinished item as information. It does not order that item.
"""
from prophet_agent.runtime.goal import GoalConfig, goal_program
from tests.prophet_agent.test_goal_loop import ScriptedBrain, _tool, call, finish, met, run, store  # noqa: F401
from tests.prophet_agent.test_r7_stall_progress import SAME_OUTPUT, SAME_OUTPUT_CODES, RecordingBrain, cell, partial


def test_a_repeated_step_still_names_an_open_checklist_item(store):
    goal = "Forecast daily sales for the next 14 days"
    brain = RecordingBrain(plans=[call("sandbox_python", {"code": c}) for c in SAME_OUTPUT_CODES[:3]], evals=[partial()])
    run(store, goal_program(goal, {"sandbox_python": cell(lambda code: SAME_OUTPUT)}, brain,
                            GoalConfig(max_iterations=8, stall_window=3)))
    notice = brain.prompts[2]
    assert "Stall notice" in notice
    assert "unfinished item is still open" in notice
    assert "inspect the data" in notice or "save a numeric series" in notice
    assert "must be done now" not in notice
    assert "Choose a different step" not in notice
    assert "Take a different step" not in notice
