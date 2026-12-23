"""The generic open-data reader: grouping by source, reading each source once, complete periods only, and oldest-checked first
under a deadline. The download is replaced by a local writer, so nothing is fetched. Synthetic figures."""
import datetime as dt
import json

import pytest

from prophet_agent.runtime import scorecard_sources as ss

WB = "world_bank_pink_sheet"


def _rec(target, column, transform="raw", freq="monthly", params=None, src=WB):
    d = {"kind": "open_data", "source": src, "params": params or {"column": "Gold"}, "column": column, "transform": transform,
         "frequency": freq, "target": target, "url": "https://example.invalid/x", "title": "T", "target_name": target,
         "last_observed": None}
    return {"key": target, "target": target, "made_on": "2026-01-01", "rows": [], "source": d, "frequency": freq}


def _writer(calls, body):
    """A stand-in for the project's download: it writes the body as the stored table and returns its meta."""
    def fake(source_key, params, store, *, name=None, reuse=True):
        calls.append((source_key, json.dumps(params, sort_keys=True)))
        did = f"id{len(calls)}"
        folder = store.root / did
        folder.mkdir(parents=True)
        (folder / "t.csv").write_text(body, encoding="utf-8")
        return {"id": did, "name": "t.csv"}
    return fake


BODY = "date,Gold\n" + "\n".join(f"{2025 + (i // 12)}-{(i % 12) + 1:02d}-01,{100 + i}" for i in range(24)) + "\n"


def test_records_of_one_source_and_its_columns_form_one_group_and_the_five_bespoke_targets_are_left_out():
    recs = [_rec("A", "Gold"), _rec("B", "Gold", transform="yoy_pct"), _rec("A", "Gold"), _rec("GOLD", "Gold")]
    groups = ss.open_data_groups(recs)
    assert len(groups) == 1
    (g,) = groups.values()
    assert set(g["targets"]) == {"A", "B"}


def test_a_source_is_downloaded_once_and_each_target_gets_its_column(tmp_path):
    calls = []
    group = ss.open_data_groups([_rec("A", "Gold"), _rec("B", "Gold", transform="yoy_pct")])
    (g,) = group.values()
    real = ss.download_to_dataset
    ss.download_to_dataset = _writer(calls, BODY)
    try:
        out = ss.read_group(g, as_of=dt.date(2026, 12, 23), root=tmp_path)
    finally:
        ss.download_to_dataset = real
    assert len(calls) == 1
    assert out["A"]["2026-11"] == 122.0 and "2026-12" not in out["A"]        # December 2026 ends after the read day
    assert out["B"]["2026-11"] == pytest.approx((122 / 110 - 1) * 100)      # year on year, recomputed from the level


def test_a_period_is_read_only_once_its_last_day_has_passed(tmp_path):
    g = next(iter(ss.open_data_groups([_rec("A", "Gold")]).values()))
    real = ss.download_to_dataset
    ss.download_to_dataset = _writer([], BODY)
    try:
        early = ss.read_group(g, as_of=dt.date(2026, 11, 30), root=tmp_path)["A"]
    finally:
        ss.download_to_dataset = real
    assert "2026-11" not in early and "2026-10" in early                    # November is not complete on 30 November


def test_quarterly_and_annual_targets_read_their_own_periods(tmp_path):
    body = "date,Rate\n2024-01-01,1\n2024-04-01,2\n2024-07-01,3\n2024-10-01,4\n2025-01-01,5\n"
    g = next(iter(ss.open_data_groups([_rec("Q", "Rate", freq="quarterly")]).values()))
    real = ss.download_to_dataset
    ss.download_to_dataset = _writer([], body)
    try:
        out = ss.read_group(g, as_of=dt.date(2025, 3, 31), root=tmp_path)["Q"]
    finally:
        ss.download_to_dataset = real
    assert out == {"2024-Q1": 1.0, "2024-Q2": 2.0, "2024-Q3": 3.0, "2024-Q4": 4.0}     # 2025-Q1 ends on the read day: not complete


def test_a_column_that_is_not_in_the_download_fails_that_source_with_the_reason(tmp_path):
    g = next(iter(ss.open_data_groups([_rec("A", "Nope")]).values()))
    checks = {}
    real = ss.download_to_dataset
    ss.download_to_dataset = _writer([], BODY)
    try:
        obs, failed, checks = ss.observe_open_data({"g": g}, deadline=1e12, clock=lambda: 50.0, checks=checks, root=tmp_path,
                                                   as_of=dt.date(2026, 12, 23))
    finally:
        ss.download_to_dataset = real
    assert obs == {} and "cannot be read" in failed["A"] and checks["g"] == 50.0


def test_the_least_recently_checked_source_is_read_first_and_the_deadline_stops_the_rest(tmp_path):
    g_old = next(iter(ss.open_data_groups([_rec("OLD", "Gold", params={"column": "Gold"})]).values()))
    g_new = next(iter(ss.open_data_groups([_rec("NEW", "Gold", params={"column": "Other"}, src=WB)]).values()))
    groups = {"new": g_new, "old": g_old}
    calls, now = [], [0.0]
    real = ss.download_to_dataset

    def fake(source_key, params, store, *, name=None, reuse=True):
        calls.append(params["column"])
        now[0] += 100.0                                      # each read takes 100 seconds
        return _writer([], BODY)(source_key, params, store)
    ss.download_to_dataset = fake
    try:
        obs, failed, checks = ss.observe_open_data(groups, deadline=100.0, clock=lambda: now[0],
                                                   checks={"old": 1.0, "new": 500.0}, root=tmp_path,
                                                   as_of=dt.date(2026, 12, 23))
    finally:
        ss.download_to_dataset = real
    assert calls == ["Gold"]                                # 'old' (checked at 1.0) went first, the other waited
    assert "NEW" in failed and "time limit" in failed["NEW"]
    assert checks["old"] == 100.0 and checks["new"] == 500.0


def test_a_failed_download_moves_its_source_to_the_back_of_the_queue(tmp_path):
    g = next(iter(ss.open_data_groups([_rec("A", "Gold")]).values()))

    def boom(*a, **k):
        raise OSError("connection refused")
    real = ss.download_to_dataset
    ss.download_to_dataset = boom
    try:
        obs, failed, checks = ss.observe_open_data({"g": g}, deadline=1e12, clock=lambda: 7.0, checks={}, root=tmp_path,
                                                   as_of=dt.date(2026, 12, 23))
    finally:
        ss.download_to_dataset = real
    assert obs == {} and "connection refused" in failed["A"] and checks["g"] == 7.0


def test_slow_built_in_readers_do_not_starve_the_recorded_sources(tmp_path, monkeypatch):
    from prophet_agent.runtime import scorecard_sources as ss
    now = [1000.0]

    def slow(deadline=None, clock=None, readers=None):
        now[0] += 500.0
        return {}, {}
    monkeypatch.setattr(ss, "observed", slow)
    monkeypatch.setattr(ss, "read_group", lambda group, **_k: {t: {"2026-10": 1.0} for t in group["targets"]})
    rec = tmp_path / "r.jsonl"
    src = {"kind": "open_data", "source": "s", "params": {}, "column": "c", "transform": "raw", "frequency": "monthly"}
    rec.write_text(json.dumps({"target": "T", "source": src}) + "\n")
    obs, failed = ss.observe_all(1240.0, lambda: now[0], records_path=rec, checks_path=tmp_path / "c.json", root=tmp_path)
    assert obs == {"T": {"2026-10": 1.0}} and failed == {}
