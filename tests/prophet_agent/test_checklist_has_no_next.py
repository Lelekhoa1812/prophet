"""The checklist lists what the evidence holds. It does not pick the next step for the planner or the console."""
from prophet_agent.runtime import contracts
from prophet_agent.runtime.goal import GoalConfig, goal_program
from tests.prophet_agent.test_goal_loop import ScriptedBrain, _tool, call, finish, met, run, store  # noqa: F401


def test_progress_items_do_not_mark_a_next_step(tmp_path):
    items = contracts.progress([], run_root=tmp_path)
    assert items
    assert not any(it.get("next") for it in items)


def test_status_events_do_not_name_a_next_checklist_item(store):
    brain = ScriptedBrain([call("a"), finish()], [met()])
    mid, out = run(store, goal_program("Forecast next 7 days of sales", {"a": _tool("a")}, brain,
                                       GoalConfig()))
    events = [e for e in store.events(mid) if e["kind"] == "mission.progress"]
    assert events
    assert events[0]["payload"].get("next") in (None, "")
