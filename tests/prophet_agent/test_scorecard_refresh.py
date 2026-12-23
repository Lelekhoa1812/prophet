"""The daily scorecard refresh: when it is on, when it is due, back-off on failure, and that a failure is recorded and never raised.

Nothing is fetched here: the observer is a fake, and every file is written to a temporary folder.
"""
import json

from prophet_agent.runtime import scorecard_refresh as sr


def test_refresh_is_off_when_the_switch_is_zero_and_off_under_the_test_runner():
    assert sr.enabled(env={"PROPHET_SCORECARD_REFRESH": "0"}, under_test=False) is False
    assert sr.enabled(env={}, under_test=True) is False
    assert sr.enabled(env={}, under_test=False) is True


def test_the_test_runner_is_detected_so_a_test_never_starts_the_thread(tmp_path):
    assert sr.is_under_test() is True
    r = sr.Refresher(lambda deadline: ({}, {}), state_path=tmp_path / "s.json")
    assert r.start() is False and r._thread is None


def test_back_off_doubles_from_fifteen_minutes_and_stops_at_a_day():
    assert sr.backoff_s(1) == 900 and sr.backoff_s(2) == 1800 and sr.backoff_s(3) == 3600
    assert sr.backoff_s(50) == sr.DAY_S


def test_a_success_waits_a_day_and_a_failure_waits_longer_each_time():
    ok = sr.after_attempt({}, 1000.0, True)
    assert ok["next_attempt_at"] == 1000.0 + sr.DAY_S and ok["failures"] == 0 and ok["last_error"] is None
    bad1 = sr.after_attempt(ok, 2000.0, False, "HTTP 503")
    bad2 = sr.after_attempt(bad1, 3000.0, False, "HTTP 503")
    assert bad1["failures"] == 1 and bad1["next_attempt_at"] == 2000.0 + 900
    assert bad2["failures"] == 2 and bad2["next_attempt_at"] == 3000.0 + 1800
    assert bad2["last_error"] == "HTTP 503"


def test_due_only_after_the_next_attempt_time():
    assert sr.due({}, 0.0) is True
    assert sr.due({"next_attempt_at": 100.0}, 99.0) is False
    assert sr.due({"next_attempt_at": 100.0}, 100.0) is True


def _paths(tmp_path):
    return dict(record_path=tmp_path / "f.jsonl", first_path=tmp_path / "first.json", out_path=tmp_path / "score.json",
                legacy_path=tmp_path / "legacy.json")


def test_a_run_writes_the_scorecard_to_the_given_folder_and_records_success(tmp_path):
    seen = {}

    def observe(deadline):
        seen["deadline"] = deadline
        return {"SYN": {"2026-10": 10.0}}, {}

    r = sr.Refresher(observe, state_path=tmp_path / "state.json", clock=lambda: 5000.0, scorecard_kw=_paths(tmp_path),
                     time_limit_s=240)
    state = r.run_once()
    assert seen["deadline"] == 5000.0 + 240
    assert (tmp_path / "score.json").exists() and (tmp_path / "legacy.json").exists()
    assert state["last_success_at"] == 5000.0 and state["next_attempt_at"] == 5000.0 + sr.DAY_S
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["failures"] == 0


def test_a_failing_observer_is_recorded_with_back_off_and_never_raised(tmp_path):
    def observe(deadline):
        raise RuntimeError("network down")

    r = sr.Refresher(observe, state_path=tmp_path / "state.json", clock=lambda: 10.0, scorecard_kw=_paths(tmp_path))
    state = r.run_once()
    assert state["failures"] == 1 and "network down" in state["last_error"]
    assert state["next_attempt_at"] == 10.0 + 900


def test_no_source_readable_counts_as_a_failure_with_each_reason(tmp_path):
    r = sr.Refresher(lambda deadline: ({}, {"AURATE": "HTTP 503", "GOLD": "timeout"}), state_path=tmp_path / "state.json",
                     clock=lambda: 10.0, scorecard_kw=_paths(tmp_path))
    state = r.run_once()
    assert state["failures"] == 1 and "AURATE: HTTP 503" in state["last_error"]


def test_the_state_summary_reads_the_saved_state(tmp_path):
    p = tmp_path / "state.json"
    p.write_text(json.dumps({"last_success_at": 1.0, "next_attempt_at": 2.0, "failures": 0, "last_error": None}))
    assert sr.state_summary(p)["last_success_at"] == 1.0
    assert sr.state_summary(tmp_path / "absent.json")["last_success_at"] is None


def test_the_default_reader_covers_the_bespoke_series_and_every_recorded_source(tmp_path, monkeypatch):
    """Without an explicit observer, the refresh calls the combined reader with the deadline it was given."""
    from prophet_agent.runtime import scorecard_sources
    seen = {}

    def fake_all(deadline=None, clock=None, **kw):
        seen["deadline"] = deadline
        return {"AURATE": {"2026-11": 4.0}}, {}
    monkeypatch.setattr(scorecard_sources, "observe_all", fake_all)
    r = sr.Refresher(state_path=tmp_path / "s.json", clock=lambda: 10.0, scorecard_kw={
        "record_path": tmp_path / "f.jsonl", "first_path": tmp_path / "first.json", "out_path": tmp_path / "score.json"})
    state = r.run_once()
    assert seen["deadline"] == 10.0 + sr.TIME_LIMIT_S and state["failures"] == 0
