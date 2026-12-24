"""Refresh the forecast scorecard once a day, from inside the API process, without ever blocking a request.

Motivation: the scorecard was refreshed by hand and last ran on 11 December, so publications since then were never scored.
Logic: a daemon thread started with the API wakes every few minutes. When a day has passed since the last success (and any
back-off has ended) it reads the public series with a time limit and writes the scorecard. A failure waits 15 minutes, then
doubles each time, up to a day. The thread is off when PROPHET_SCORECARD_REFRESH=0 and under the test runner, so the suite
never fetches. State is kept in a small file beside the record. Requests never wait on this thread.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from prophet_agent.config import DATA
from prophet_agent.runtime import scorecard, scorecard_sources, track_record
from prophet_agent.runtime import outcome_record

ENV = "PROPHET_SCORECARD_REFRESH"
DAY_S = 86400.0
BACKOFF_BASE_S = 900.0          # 15 minutes after the first failure
BACKOFF_MAX_S = DAY_S
TIME_LIMIT_S = 240.0            # the readers stop starting after this; each has its own 60 second download limit
FIRST_DELAY_S = 60.0            # let the API start before the first read
POLL_S = 300.0
STATE = DATA / "track_record" / "scorecard_refresh.json"


def is_under_test() -> bool:
    return "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ


def enabled(env: Any = None, under_test: bool | None = None) -> bool:
    env = os.environ if env is None else env
    if str(env.get(ENV, "1")).strip() == "0":
        return False
    return not (is_under_test() if under_test is None else under_test)


def backoff_s(failures: int) -> float:
    return min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** max(0, failures - 1))


def due(state: dict[str, Any], now: float) -> bool:
    return now >= float(state.get("next_attempt_at") or 0.0)


def after_attempt(state: dict[str, Any], now: float, ok: bool, error: str | None = None) -> dict[str, Any]:
    if ok:
        return {"last_attempt_at": now, "last_success_at": now, "next_attempt_at": now + DAY_S, "failures": 0,
                "last_error": None}
    failures = int(state.get("failures") or 0) + 1
    return {**state, "last_attempt_at": now, "failures": failures, "last_error": error,
            "next_attempt_at": now + backoff_s(failures)}


def _load(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        return {}


def _save(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


class Refresher:
    """Holds the thread and the paths. ``observe(deadline)`` returns (observed, failed); tests pass their own."""

    def __init__(self, observe: Callable[[float], tuple[dict, dict]] | None = None, *, state_path: Path | None = None,
                 clock: Callable[[], float] = time.time, time_limit_s: float = TIME_LIMIT_S,
                 scorecard_kw: dict[str, Any] | None = None,
                 outcomes: Callable[[float], dict] | None = None) -> None:
        # The default reads the five bespoke series and every recorded open-data source, oldest-checked first.
        self.observe = observe or (lambda deadline: scorecard_sources.observe_all(deadline, clock))
        # Match forecasts are read again only by the default refresher: a caller with its own observe passes its own too.
        self.outcomes = outcomes or (lambda deadline: {} if observe else
                                     outcome_record.score(outcome_record.read(), scorecard_sources._get, deadline, clock))
        self.state_path = state_path or STATE
        self.clock = clock
        self.time_limit_s = time_limit_s
        # The older scores file that /api/track-record reads is kept current too, unless the caller names other paths.
        self.scorecard_kw = {"legacy_path": track_record.SCORES} if scorecard_kw is None else scorecard_kw
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> dict[str, Any]:
        """One attempt now: read, score, write, and record the outcome. Never raises."""
        now = self.clock()
        state = _load(self.state_path)
        try:
            observed, failed = self.observe(now + self.time_limit_s)
            outcomes = self.outcomes(now + self.time_limit_s)
            scorecard.run(observed, failed, now=_iso(self.clock()), outcomes=outcomes, **self.scorecard_kw)
            ok = bool(observed)
            error = None if ok else "no source could be read: " + "; ".join(f"{k}: {v}" for k, v in failed.items())[:300]
        except Exception as exc:       # noqa: BLE001 - the refresh is a side effect: its failure is recorded, never raised
            ok, error = False, f"{type(exc).__name__}: {str(exc)[:200]}"
        state = after_attempt(state, now, ok, error)
        _save(self.state_path, state)
        return state

    def start(self, *, force: bool = False) -> bool:
        """Start the daemon thread. Returns False, and starts nothing, when refresh is off (env, or under test)."""
        if not force and not enabled():
            return False
        if self._thread is not None:
            return True
        self._thread = threading.Thread(target=self._loop, name="scorecard-refresh", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        if self._stop.wait(FIRST_DELAY_S):
            return
        while not self._stop.is_set():
            try:
                if due(_load(self.state_path), self.clock()):
                    self.run_once()
            except Exception:          # noqa: BLE001 - keep the thread alive; the next poll tries again
                pass
            if self._stop.wait(POLL_S):
                return


def _iso(ts: float) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat(timespec="seconds")


def state_summary(state_path: Path | None = None) -> dict[str, Any]:
    st = _load(state_path or STATE)
    return {k: st.get(k) for k in ("last_success_at", "last_attempt_at", "next_attempt_at", "failures", "last_error")}
