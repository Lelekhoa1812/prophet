"""Background jobs for installs, model downloads and server starts, with progress, a readable log and cancel.

Motivation vs Logic
Motivation: installing vLLM or pulling a 9 GB model takes minutes. An HTTP request cannot wait that long, and a person needs
to see what is happening and be able to stop it.
Logic: each job runs in its own daemon thread. It appends log lines (capped), sets a 0..1 progress and a one-line detail,
and ends succeeded, failed or cancelled. Commands run as argv lists (no shell) unless a step is an official one-line
script, which is fetched with curl and piped to the shell it names, exactly as its publisher documents. Cancel sets a flag
the job checks and terminates the running process. A finished job is written to data/local_llm/jobs/<id>.json so the page can
still show it after a restart. Only one job per ``key`` (for example ``install:ollama``) runs at a time.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from . import paths
from .device import env_path

LOG_LINES = 400
ACTIVE = ("queued", "running")
JOB_DEADLINE_S = 4 * 3600.0   # a job with no end by then is stopped and reported as failed (a silent hang never ends)
KEEP_FINISHED = 50            # finished job records kept in memory and on disk; the older ones are deleted


class Cancelled(Exception):
    pass


@dataclass
class Job:
    id: str
    key: str                       # one running job per key: install:ollama, pull:ollama:qwen3:8b, serve:vllm
    kind: str                      # install, pull, download, serve, delete
    title: str
    status: str = "queued"
    progress: float | None = None
    detail: str = ""
    log: list[str] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    error: str | None = None
    result: dict | None = None
    deadline_s: float | None = None
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _proc: subprocess.Popen | None = field(default=None, repr=False)
    _expired: bool = field(default=False, repr=False)

    def view(self, log_tail: int = 120) -> dict:
        d = {k: getattr(self, k) for k in ("id", "key", "kind", "title", "status", "progress", "detail", "started_at",
                                            "finished_at", "error", "result")}
        d["log"] = list(self.log[-log_tail:]) if log_tail else []
        d["elapsed_s"] = round((self.finished_at or time.time()) - self.started_at, 1)
        return d

    # -- helpers a job body uses ------------------------------------------------------------------------------

    def say(self, line: str) -> None:
        line = line.rstrip()
        if not line:
            return
        self.log.append(line[:2000])
        if len(self.log) > LOG_LINES:
            del self.log[: len(self.log) - LOG_LINES]

    def set(self, progress: float | None = None, detail: str | None = None) -> None:
        if progress is not None:
            self.progress = max(0.0, min(1.0, progress))
        if detail is not None:
            self.detail = detail[:300]

    def check(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self, argv: list[str] | str, *, shell: bool = False, env: dict | None = None, cwd: str | None = None,
            on_line: Callable[[str], None] | None = None) -> int:
        """Run one command, streaming its combined output into the log. Returns the exit code; cancel kills it."""
        self.check()
        shown = argv if isinstance(argv, str) else " ".join(argv)
        self.say(f"$ {shown}")
        full_env = {**os.environ, "PATH": env_path(), "NONINTERACTIVE": "1", "HOMEBREW_NO_AUTO_UPDATE": "1",
                    "PYTHONUNBUFFERED": "1", **(env or {})}
        proc = subprocess.Popen(argv, shell=shell, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                bufsize=1, env=full_env, cwd=cwd, stdin=subprocess.DEVNULL, start_new_session=True,
                                executable="/bin/bash" if shell and os.name != "nt" else None)
        self._proc = proc
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                for part in raw.replace("\r", "\n").split("\n"):
                    if part.strip():
                        self.say(part)
                        if on_line:
                            on_line(part)
                if self._cancel.is_set():
                    _kill(proc)
                    raise Cancelled()
            code = proc.wait()
            if self._cancel.is_set():                 # killed by cancel from another thread: never a success
                raise Cancelled()
            return code
        finally:
            self._proc = None


def _kill(proc: subprocess.Popen) -> None:
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        try:
            proc.kill()
        except OSError:
            pass


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._load_finished()

    def _load_finished(self) -> None:
        try:
            everything = sorted(paths.jobs_dir().glob("*.json"), key=lambda p: p.stat().st_mtime)
        except OSError:
            return
        for old in everything[:-KEEP_FINISHED]:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                pass
        files = everything[-KEEP_FINISHED:]
        for f in files:
            try:
                d = json.loads(f.read_text())
                job = Job(**{k: d[k] for k in ("id", "key", "kind", "title", "status", "progress", "detail", "log",
                                                "started_at", "finished_at", "error", "result") if k in d})
                if job.status in ACTIVE:              # the process that ran it is gone
                    job.status, job.error = "failed", "Prophet restarted while this job was running"
                self._jobs[job.id] = job
            except (OSError, ValueError, TypeError):
                continue

    def start(self, key: str, kind: str, title: str, body: Callable[[Job], dict | None], *,
              deadline_s: float | None = JOB_DEADLINE_S) -> Job:
        with self._lock:
            for job in self._jobs.values():
                if job.key == key and job.status in ACTIVE:
                    return job                        # already running: the caller watches the same job
            job = Job(id=uuid.uuid4().hex[:12], key=key, kind=kind, title=title, deadline_s=deadline_s)
            self._jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, body), daemon=True, name=f"job-{key}").start()
        return job

    def _expire(self, job: Job) -> None:
        """The deadline watchdog: stop the job and its running command. A command that prints nothing cannot end on its
        own, so this is the only thing that ends it. The job body then raises Cancelled and the job is reported failed."""
        job._expired = True
        job.say(f"Deadline reached after {job.deadline_s:g} s with no end; stopping the job")
        job._cancel.set()
        proc = job._proc
        if proc is not None:
            _kill(proc)

    def _run(self, job: Job, body: Callable[[Job], dict | None]) -> None:
        job.status = "running"
        watchdog = None
        if job.deadline_s:
            watchdog = threading.Timer(job.deadline_s, self._expire, args=(job,))
            watchdog.daemon = True
            watchdog.start()
        try:
            result = body(job) or {}
            if job._expired:
                # Audit F-06: the watchdog fired while a body that never calls check() was running. Reported as failed, not
                # as a success that ran past its deadline.
                raise Cancelled()
            job.result = result
            job.status = "succeeded"
            job.progress = 1.0 if job.progress is not None else None
        except Cancelled:
            if job._expired:
                job.status, job.error = "failed", f"Stopped: no end after {job.deadline_s:g} s (deadline)"
            else:
                job.status, job.error = "cancelled", "Stopped by you"
                job.say("Cancelled.")
        except Exception as exc:                      # noqa: BLE001 - every failure is shown to the person
            job.status, job.error = "failed", str(exc)[:600] or type(exc).__name__
            job.say(f"Failed: {job.error}")
        finally:
            if watchdog is not None:
                watchdog.cancel()
            job.finished_at = time.time()
            self._persist(job)
            self._prune()

    def _persist(self, job: Job) -> None:
        try:
            (paths.jobs_dir() / f"{job.id}.json").write_text(json.dumps(job.view(LOG_LINES)))
        except OSError:
            pass

    def _prune(self) -> None:
        """Keep the newest KEEP_FINISHED finished jobs in memory and on disk; active jobs are never removed."""
        with self._lock:
            finished = sorted((j for j in self._jobs.values() if j.status not in ACTIVE), key=lambda j: j.started_at,
                              reverse=True)
            for old in finished[KEEP_FINISHED:]:
                self._jobs.pop(old.id, None)
                try:
                    (paths.jobs_dir() / f"{old.id}.json").unlink(missing_ok=True)
                except OSError:
                    pass

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self, limit: int = 30) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda j: j.started_at, reverse=True)[:limit]

    def active(self, key_prefix: str = "") -> list[Job]:
        return [j for j in self._jobs.values() if j.status in ACTIVE and j.key.startswith(key_prefix)]

    def cancel(self, job_id: str) -> Job | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        job._cancel.set()
        if job._proc is not None:
            _kill(job._proc)
        return job


_MANAGER: JobManager | None = None
_MLOCK = threading.Lock()


def manager() -> JobManager:
    global _MANAGER
    with _MLOCK:
        if _MANAGER is None:
            _MANAGER = JobManager()
        return _MANAGER
