"""Routes for the forecast scorecard and forecast watches.

Motivation: the console needs the scorecard, and a way to pick a saved forecast to watch and to stop watching it, without the
other routes in app.py changing shape. Logic: thin routes over runtime.scorecard and runtime.forecast_watch. Reads of the
scorecard touch files only. Watches are checked on each read against the figures the daily refresh last fetched, so the console
shows the state without waiting on the network. Writes (POST, DELETE) go through the same-origin rule that app.py applies to every write.
"""
from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from prophet_agent.api.stored_forecasts import stored_forecasts
from prophet_agent.runtime import forecast_watch, scorecard, scorecard_refresh, track_record
from prophet_agent.tools.series_io import resolve_series


class WatchIn(BaseModel):
    mission_id: str = Field(min_length=1, max_length=64)
    step: int = Field(ge=0)


def add_routes(app: FastAPI, service: Any, *, now: Callable[[], float] = time.time, watch_path=None,
               scorecard_path=None, refresh_state_path=None, record_path=None, first_path=None) -> None:
    def mission_exists(mission_id: str) -> bool:
        try:
            service.store.mission(mission_id)
            return True
        except KeyError:
            return False

    def entry_for(mission_id: str, step: int) -> dict[str, Any] | None:
        with service.store.lock:
            return stored_forecasts(service.store.conn, mission_id, step).get(step)

    def record_for(mission_id: str) -> tuple[dict, dict[str, float]] | None:
        """The mission's newest recorded forecast that has a source to read again, with the values published for it."""
        rows = [r for r in track_record._read(record_path or track_record.PATH) if r.get("mission_id") == mission_id and r.get("source")]
        return (rows[-1], scorecard.published_for(rows[-1], first_path)) if rows else None

    def titled(w: dict) -> dict:
        try:
            m = service.store.mission(w["mission_id"])
        except KeyError:
            return w
        return {**w, "title": m.get("title") or " ".join((m.get("goal") or "").split())[:120]}

    @app.get("/api/scorecard")
    def get_scorecard() -> dict:
        """The forecast scorecard as last written: skill against a no-change guess, the 10-90 range, the interval score,
        forecasts and distinct target-months, by months ahead, with 'too few to judge' where the months are too few. Measured
        from files; the daily refresh (or scripts/score_track_record.py) writes it."""
        return {**scorecard.summary(scorecard_path, record_path), "refresh": scorecard_refresh.state_summary(refresh_state_path)}

    @app.get("/api/forecast-watches")
    def list_watches() -> list[dict]:
        """Each watched forecast step, checked against the figures published since: inside, outside (which step, by
        how much), waiting (with the next expected date), or unavailable (with the reason). A notice is kept per change of state."""
        return [titled(w) for w in forecast_watch.check_all(entry_for=entry_for, mission_exists=mission_exists, record_for=record_for,
                                                            resolve=resolve_series, now=now(), path=watch_path)]

    @app.post("/api/forecast-watches")
    def add_watch(body: WatchIn) -> dict:
        """Watch one stored forecast step. Adding the same step again returns the existing watch."""
        if not mission_exists(body.mission_id):
            raise HTTPException(404, "no such mission")
        if entry_for(body.mission_id, body.step) is None:
            raise HTTPException(404, "no stored forecast at that step in this mission")
        return forecast_watch.add(body.mission_id, body.step, path=watch_path, now=now())

    @app.delete("/api/forecast-watches/{watch_id}")
    def remove_watch(watch_id: str) -> dict:
        """Stop watching a forecast step. Removing one that is not watched is not an error."""
        return {"removed": int(forecast_watch.remove(watch_id, path=watch_path))}
