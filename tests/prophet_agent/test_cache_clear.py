"""Old sessions, images, logs and synthesised files are deleted. A live session and its upload stay."""
from __future__ import annotations

import time

from prophet_agent.api.service import MissionService
from prophet_agent.cache_clear import clear_cache
from prophet_agent.tools import default_tools

CSV = b"Date,Close\n2015-02-17,22.0\n"
RUN = "cd" * 16


class NoBrain:
    def decide(self, messages, schema, name):
        raise AssertionError("no planner call expected")


def test_clear_cache_drops_old_sessions_and_keeps_a_live_upload(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    db = data / "prophet.sqlite"
    sandbox = data / "sandbox"
    datasets = data / "datasets"
    svc = MissionService(db, lambda: NoBrain(), default_tools(), datasets=None)
    # MissionService builds its dataset store beside the database, which is data/datasets.
    meta = svc.datasets.add("NVDA_daily.csv", CSV)
    old = svc.create("old forecast", dataset_ids=[meta["id"]])
    fresh_meta = svc.datasets.add("keep.csv", b"Date,Close\n2024-01-01,1\n")
    fresh = svc.create("fresh forecast", dataset_ids=[fresh_meta["id"]])
    svc.store.set_status(old, "completed")
    svc.store.set_status(fresh, "completed")
    busy = svc.create("still going", dataset_ids=[])
    svc.store.set_status(busy, "running")
    now = time.time()
    old_ts = now - 10 * 86400
    with svc.store._tx() as c:
        c.execute("UPDATE missions SET updated=? WHERE id=?", (old_ts, old))
        c.execute("UPDATE missions SET updated=? WHERE id=?", (old_ts, busy))

    run = sandbox / RUN
    (run / "out").mkdir(parents=True)
    image = run / "out" / "chart.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    import os
    os.utime(image, (old_ts, old_ts))
    os.utime(run, (old_ts, old_ts))
    svc.store.append_event(old, "tool.result", {"run_id": RUN})

    kept_run = sandbox / ("ef" * 16)
    (kept_run / "out").mkdir(parents=True)
    kept_image = kept_run / "out" / "kept.png"
    kept_image.write_bytes(b"\x89PNG\r\n\x1a\n")
    os.utime(kept_image, (old_ts, old_ts))
    svc.store.append_event(fresh, "tool.result", {"run_id": kept_run.name})

    log = data / "agent.log"
    log.write_text("old\n", encoding="utf-8")
    os.utime(log, (old_ts, old_ts))
    settings = data / "settings.json"
    settings.write_text("{}\n", encoding="utf-8")
    os.utime(settings, (old_ts, old_ts))
    loose = data / "scratch.png"
    loose.write_bytes(b"\x89PNG\r\n\x1a\n")
    os.utime(loose, (old_ts, old_ts))

    summary = clear_cache(data_root=data, db_path=db, sandbox_root=sandbox, datasets_root=svc.datasets.root,
                          days=7, now=now)

    assert summary["sessions"] == 1
    assert summary["skipped_busy"] == 1
    assert summary["logs"] == 1
    assert not run.exists()
    assert not log.exists()
    assert not loose.exists()
    assert settings.is_file()
    assert kept_image.is_file()
    assert svc.store.mission(fresh)["id"] == fresh
    try:
        svc.store.mission(old)
        raise AssertionError("the old session should be gone")
    except KeyError:
        pass
    try:
        svc.datasets.get(meta["id"])
        raise AssertionError("the old upload should be gone")
    except KeyError:
        pass
    assert svc.datasets.get(fresh_meta["id"])["name"] == "keep.csv"
    svc.store.close()
