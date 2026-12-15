"""Approve each action (opt-in, batch 1 of the chat-experience plan): a tool that saves or sends waits for the person's
approval before it runs, and a rejection means it does not run. A mission without the option is unchanged."""
import pytest

from prophet_agent.runtime.runner import APPROVAL_HEADER, ArgumentRejected, Runtime, Tool, approval_payload
from prophet_agent.runtime.store import Store


def _store(tmp_path):
    return Store(tmp_path / "approval.sqlite")


def _mission(store, approve: bool):
    budget = {"approve_actions": True} if approve else {}
    return store.create_mission("Save a table", budget)


def _program(tool, args, out):
    def program(ctx):
        def body(c):
            try:
                out.append(("ran", c.call(tool, args)))
            except ArgumentRejected as exc:
                out.append(("rejected", str(exc)))
            return None
        ctx.step("act", body)
    return program


def _runs(counter):
    def fn(args, key):
        counter.append(args)
        return {"saved": True, "rows": args.get("rows", 0)}
    return fn


def test_a_tool_with_no_effect_is_never_asked_even_when_approval_is_on(tmp_path):
    store = _store(tmp_path)
    mid = _mission(store, approve=True)
    ran, out = [], []
    tool = Tool("read_thing", _runs(ran), idempotent=True)
    Runtime(store).run(mid, _program(tool, {"rows": 1}, out))
    assert ran and out[0][0] == "ran"
    assert store.conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0


def test_without_the_option_a_saving_tool_runs_without_asking(tmp_path):
    store = _store(tmp_path)
    mid = _mission(store, approve=False)
    ran, out = [], []
    tool = Tool("save_table", _runs(ran), idempotent=True, effect="saves")
    Runtime(store).run(mid, _program(tool, {"rows": 3}, out))
    assert out[0][0] == "ran" and len(ran) == 1
    assert store.conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0


def test_with_the_option_the_run_waits_and_an_approval_runs_the_tool_once(tmp_path):
    store = _store(tmp_path)
    mid = _mission(store, approve=True)
    ran, out = [], []
    tool = Tool("save_table", _runs(ran), idempotent=True, effect="saves", title="Save table")
    paused = Runtime(store).run(mid, _program(tool, {"rows": 3}, out))
    assert paused["status"] != "completed", "the run did not wait for the approval"
    assert ran == [], "the tool ran before the person approved it"
    row = store.conn.execute("SELECT id, payload_json FROM questions").fetchone()
    assert "Save table" in row["payload_json"] and "rows: 3" in row["payload_json"]
    store.answer_question(row["id"], {APPROVAL_HEADER: "Approve"})
    out2 = Runtime(store).run(mid, _program(tool, {"rows": 3}, out))
    assert out2["status"] == "completed"
    assert len(ran) == 1, "the tool ran more than once across the pause"
    assert store.conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 1, "the approval was asked again"


def test_a_rejection_means_the_tool_does_not_run_and_the_run_is_told(tmp_path):
    store = _store(tmp_path)
    mid = _mission(store, approve=True)
    ran, out = [], []
    tool = Tool("jev_check_claims", _runs(ran), idempotent=True, effect="sends", title="Check claims")
    Runtime(store).run(mid, _program(tool, {"text": "x"}, out))
    row = store.conn.execute("SELECT id FROM questions").fetchone()
    store.answer_question(row["id"], {APPROVAL_HEADER: "Reject"})
    Runtime(store).run(mid, _program(tool, {"text": "x"}, out))
    assert ran == []
    assert out[-1][0] == "rejected" and "did not approve Check claims" in out[-1][1]


def test_an_unknown_effect_is_refused_when_the_tool_is_declared(tmp_path):
    with pytest.raises(ValueError, match="unknown effect"):
        Tool("bad", lambda a, k: None, effect="deletes")


def test_the_approval_question_passes_the_same_validator_as_a_planner_question():
    from prophet_agent.runtime.questions import validate_questions
    tool = Tool("save_table", lambda a, k: None, effect="saves", title="Save table")
    assert validate_questions(approval_payload(tool, {"name": "forecast"})) == []


def test_the_question_names_the_tool_its_arguments_and_what_it_changes():
    tool = Tool("save_table", lambda a, k: None, effect="saves", title="Save table")
    payload = approval_payload(tool, {"name": "forecast", "rows": 3})
    q = payload["questions"][0]
    assert q["header"] == APPROVAL_HEADER
    assert "Save table" in q["question"] and "name: forecast" in q["question"]
    assert "saves something you will see outside this answer" in q["question"]
    assert [o["label"] for o in q["options"]] == ["Approve", "Reject"]
