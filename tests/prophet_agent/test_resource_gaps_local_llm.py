"""Local-LLM jobs: a silent hang hits its deadline, finished records stay within 50, and a cancelled download says the
transfer keeps running (Prophet cannot interrupt snapshot_download). Offline: no network, no real model."""
from __future__ import annotations

import os
import sys
import threading
import time

from prophet_agent.local_llm import jobs as jobs_mod
from prophet_agent.local_llm import paths
from prophet_agent.local_llm import vllm
from prophet_agent.local_llm.jobs import JobManager


def _wait(job, s=30.0):
    end = time.time() + s
    while job.status in ("queued", "running") and time.time() < end:
        time.sleep(0.05)
    return job


def test_a_silent_hanging_command_is_killed_at_the_job_deadline(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)
    m = JobManager()
    started = time.monotonic()
    job = _wait(m.start("t:hang", "test", "hang",
                        lambda j: j.run([sys.executable, "-c", "import time; time.sleep(60)"]),
                        deadline_s=1.0))
    assert job.status == "failed"
    assert "deadline" in (job.error or "")
    assert time.monotonic() - started < 20          # killed, not left to sleep for 60 s


def test_finished_job_records_are_pruned_to_the_newest_fifty(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)
    m = JobManager()
    for i in range(55):
        _wait(m.start(f"t:prune:{i}", "test", "quick", lambda j: {"ok": True}))
    # A job's status is set just before its worker thread prunes, so the last prune may still be running here.
    end = time.time() + 5
    while time.time() < end and (len(m._jobs) > 50 or len(list(tmp_path.glob("*.json"))) > 50):
        time.sleep(0.02)
    finished = [j for j in m._jobs.values() if j.status not in jobs_mod.ACTIVE]
    assert len(finished) <= 50
    assert len(list(tmp_path.glob("*.json"))) <= 50


def test_load_drops_job_files_beyond_the_newest_fifty(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)
    for i in range(53):
        f = tmp_path / f"old{i:03d}.json"
        f.write_text(json.dumps({"id": f"old{i:03d}", "key": f"k{i}", "kind": "t", "title": "t", "status": "succeeded",
                                 "log": [], "started_at": float(i), "finished_at": float(i)}))
        os.utime(f, (1_000_000 + i, 1_000_000 + i))
    JobManager()
    assert len(list(tmp_path.glob("*.json"))) == 50


def test_a_cancelled_download_says_the_transfer_keeps_running(monkeypatch, tmp_path):
    """snapshot_download cannot be interrupted, so a cancel must not claim the bytes stopped. The job reports the truth."""
    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)
    release = threading.Event()

    def slow_download(repo, allow_patterns=None):
        release.wait(20)
        return "/unused"

    import huggingface_hub
    monkeypatch.setattr(huggingface_hub, "snapshot_download", slow_download)
    monkeypatch.setattr(vllm, "_expected_bytes", lambda repo: (1000, ["model.safetensors"]))
    monkeypatch.setattr(vllm, "_bytes_on_disk", lambda folder: 0)
    m = JobManager()
    job = m.start("pull:vllm:x/y", "download", "download", lambda j: vllm.download(j, "x/y"))
    time.sleep(1.5)
    m.cancel(job.id)
    _wait(job)
    try:
        assert job.status == "cancelled"
        text = "\n".join(job.log)
        assert "keeps" in text and "background" in text and "cannot" in text
    finally:
        release.set()
