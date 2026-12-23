"""A sandbox run folder that is still in use is never cleared by a second run with the same run_id (architecture audit
F-02). A folder with no manifest and no lock is an interrupted run and is still cleared, as before. Offline, temp folders."""
from __future__ import annotations

import fcntl
import os

import pytest

from prophet_agent.sandbox import runner


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "SANDBOX_ROOT", tmp_path / "sandbox")
    (tmp_path / "sandbox").mkdir()
    return tmp_path / "sandbox"


def test_a_second_run_with_a_live_folder_is_refused_and_the_partial_output_kept(root):
    rid = "a" * 32
    folder = root / rid
    (folder / "out").mkdir(parents=True)
    (folder / "out" / "partial_chart.png").write_bytes(b"half a chart")
    held = os.open(folder / ".lock", os.O_CREAT | os.O_RDWR)     # the first run still holds its lock
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with pytest.raises(RuntimeError, match="still running"):
            runner.run_python("print(1)", run_id=rid)
        assert (folder / "out" / "partial_chart.png").read_bytes() == b"half a chart"
    finally:
        os.close(held)


def test_an_interrupted_folder_with_no_lock_is_still_cleared_and_run_once(root):
    rid = "b" * 32
    folder = root / rid
    (folder / "out").mkdir(parents=True)
    (folder / "out" / "stale.txt").write_text("from a dead run")
    result = runner.run_python("print('fresh')", run_id=rid)
    assert result.returncode == 0 and "fresh" in result.stdout
    assert not (folder / "out" / "stale.txt").exists()
    assert (folder / "manifest.json").is_file()


def test_the_lock_is_released_when_the_run_ends(root):
    rid = "c" * 32
    runner.run_python("print('done')", run_id=rid)
    assert runner._folder_in_use(root / rid) is False
