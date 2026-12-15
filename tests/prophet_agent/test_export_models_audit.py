"""The export names the models that answered a run, and the audit log has one model_call row per model call.
Both come from the usage ledger, so a row or a section appears only for a call that was really made."""
from prophet_agent.api import chat_features as chat
from prophet_agent.runtime.store import Store
from prophet_agent.usage import UsageLedger


def _ledger(tmp_path):
    return UsageLedger(tmp_path / "usage.sqlite", clock=lambda: 1000.0)


def test_the_export_lists_each_model_with_its_calls_and_tokens(tmp_path):
    store = Store(str(tmp_path / "t.sqlite"))
    mid = store.create_mission("Forecast the cash rate", {})
    store.set_answer(mid, {"answer": "3.85% by June.", "status": "completed"})
    ledger = _ledger(tmp_path)
    ledger.record("nvidia", "nvidia/nemotron-3-ultra-550b-a55b", {"prompt_tokens": 2699, "completion_tokens": 66},
                  at=1000.0, mission_id=mid)
    ledger.record("nvidia", "nvidia/nemotron-3-ultra-550b-a55b", {"prompt_tokens": 100, "completion_tokens": 10},
                  at=1001.0, mission_id=mid)
    _, text = chat.mission_markdown(store, mid, ledger.for_run(mid)["by_model"])
    assert "## Models" in text
    assert "- nvidia / nvidia/nemotron-3-ultra-550b-a55b: 2 calls, 2799 prompt and 76 completion tokens" in text


def test_a_run_with_no_model_call_has_no_models_section(tmp_path):
    store = Store(str(tmp_path / "t.sqlite"))
    mid = store.create_mission("Forecast gold", {})
    store.set_answer(mid, {"answer": "No figure.", "status": "completed"})
    _, text = chat.mission_markdown(store, mid, _ledger(tmp_path).for_run(mid)["by_model"])
    assert "## Models" not in text


def test_the_audit_log_has_one_model_call_row_per_call_in_time_order(tmp_path):
    store = Store(str(tmp_path / "t.sqlite"))
    a = store.create_mission("first", {})
    store.append_event(a, "note", {"text": "hello"})
    ledger = _ledger(tmp_path)
    ledger.record("nvidia", "m-one", {"prompt_tokens": 5, "completion_tokens": 2}, at=1000.5, mission_id=a)
    ledger.record("nvidia", "m-two", {"prompt_tokens": 7, "completion_tokens": 3}, at=1000.2, mission_id=a)
    calls = ledger.calls_between(None, None, None)
    rows = chat.audit_events(store, model_calls=calls)
    model_rows = [r for r in rows if r["kind"] == "model_call"]
    assert [r["payload"]["model"] for r in model_rows] == ["m-two", "m-one"]
    assert model_rows[0]["payload"] == {"provider": "nvidia", "model": "m-two", "prompt_tokens": 7, "completion_tokens": 3}
    assert model_rows[0]["mission_id"] == a and model_rows[0]["seq"] is None
    assert [r["kind"] for r in rows if r["kind"] == "note"] == ["note"]


def test_the_model_call_filter_and_the_mission_filter_are_respected(tmp_path):
    store = Store(str(tmp_path / "t.sqlite"))
    a = store.create_mission("first", {})
    b = store.create_mission("second", {})
    store.append_event(a, "note", {"text": "a"})
    ledger = _ledger(tmp_path)
    ledger.record("nvidia", "m", {"prompt_tokens": 1, "completion_tokens": 1}, at=1000.0, mission_id=a)
    ledger.record("nvidia", "m", {"prompt_tokens": 1, "completion_tokens": 1}, at=1000.0, mission_id=b)
    only_notes = chat.audit_events(store, kinds=["note"], model_calls=ledger.calls_between())
    assert [r["kind"] for r in only_notes] == ["note"]
    only_a = chat.audit_events(store, mission_id=a, model_calls=ledger.calls_between(None, None, a))
    assert {r["mission_id"] for r in only_a} == {a}
    # the store also logs mission.created for each run; compare only the two kinds under test (the call is stamped at 1000)
    assert sorted(r["kind"] for r in only_a if r["kind"] in ("note", "model_call")) == ["model_call", "note"]


def test_the_time_window_is_since_inclusive_until_exclusive(tmp_path):
    ledger = _ledger(tmp_path)
    for ts in (100.0, 200.0, 300.0):
        ledger.record("nvidia", "m", {"prompt_tokens": 1, "completion_tokens": 1}, at=ts, mission_id="r")
    assert [c["ts"] for c in ledger.calls_between(200.0, 300.0)] == [200.0]


def test_a_single_call_is_written_in_the_singular(tmp_path):
    store = Store(str(tmp_path / "t.sqlite"))
    mid = store.create_mission("Forecast gold", {})
    store.set_answer(mid, {"answer": "Gold centres on $4,469.", "status": "completed"})
    ledger = _ledger(tmp_path)
    ledger.record("nim", "m-solo", {"prompt_tokens": 9, "completion_tokens": 1}, at=1000.0, mission_id=mid)
    _, text = chat.mission_markdown(store, mid, ledger.for_run(mid)["by_model"])
    assert "- nim / m-solo: 1 call, 9 prompt and 1 completion tokens" in text
