"""Sandbox run folders: a read-only usage report (size and age, nothing deleted), and the disk watch samples every 50 ms
for the first second and every 500 ms after, while the cap is still enforced. Offline: no program is run."""
from __future__ import annotations

import os
import threading
import time

import pytest

from prophet_agent.sandbox import runner


def _run_folder(root, name: str, size: int, age_days: float, now: float):
    d = root / name
    (d / "out").mkdir(parents=True)
    (d / "out" / "f.bin").write_bytes(b"x" * size)
    os.utime(d, (now - age_days * 86400, now - age_days * 86400))   # set last: writing inside changes the folder time
    return d


def test_run_folder_usage_reports_size_and_age_and_deletes_nothing(tmp_path):
    now = time.time()
    old = _run_folder(tmp_path, "a" * 32, 100, 40, now)
    new = _run_folder(tmp_path, "b" * 32, 300, 2, now)
    r = runner.run_folder_usage(tmp_path, now=now)
    assert r["runs"] == 2 and r["bytes"] == 400
    assert r["oldest_days"] == pytest.approx(40, abs=0.01) and r["newest_days"] == pytest.approx(2, abs=0.01)
    assert old.exists() and new.exists()


def test_disk_watch_interval_is_fast_then_backs_off():
    assert runner._disk_sample_interval(0.0) == 0.05
    assert runner._disk_sample_interval(0.99) == 0.05
    assert runner._disk_sample_interval(1.0) == 0.5
    assert runner._disk_sample_interval(60.0) == 0.5


def test_disk_watch_samples_less_often_after_the_first_second(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(runner, "_writable_bytes", lambda wd: calls.append(1) or 0)

    class Alive:
        pid = 0

        def poll(self):
            return None

    stop = threading.Event()
    t = threading.Thread(target=runner._watch_disk, args=(Alive(), tmp_path, 10 ** 9, stop, []), daemon=True)
    t.start()
    time.sleep(2.2)
    stop.set()
    t.join(5)
    assert len(calls) <= 28                          # 50 ms throughout would be about 44 samples in 2.2 s


def test_disk_watch_still_kills_a_run_over_its_cap(monkeypatch, tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "big.bin").write_bytes(b"x" * 2_000_000)
    killed = []
    monkeypatch.setattr(runner.os, "killpg", lambda pid, sig: killed.append(sig))

    class Alive:
        pid = 4242

        def poll(self):
            return None

    flagged: list = []
    runner._watch_disk(Alive(), tmp_path, 1_000_000, threading.Event(), flagged)
    assert flagged == [True] and killed
