"""Routes for the forecast scorecard and forecast watches.

Motivation: the console needs the scorecard, and a way to pick a saved forecast to watch and to stop watching it, without the
other routes in app.py changing shape. Logic: thin routes over runtime.scorecard and runtime.forecast_watch. Reads of the
scorecard touch files only. Watches are checked against their local source runs on each read, so the console shows the state
without any network call. Writes (POST, DELETE) go through the same-origin rule that app.py applies to every write.
"""
from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from prophet_agent.api.stored_forecasts import stored_forecasts
from prophet_agent.runtime import forecast_watch, scorecard, scorecard_refresh
from prophet_agent.tools.series_io import resolve_series


class WatchIn(BaseModel):
    mission_id: str = Field(min_length=1, max_length=64)
    step: int = Field(ge=0, le=10000)


def add_routes(app: FastAPI, service: Any, *, now: Callable[[], float] = time.time, watch_path=None,
               scorecard_path=None, refresh_state_path=None) -> None:
    def mission_exists(mission_id: str) -> bool:
        try:
            service.store.mission(mission_id)
            return True
        except KeyError:
            return False

    def entry_for(mission_id: str, step: int) -> dict[str, Any] | None:
        with service.store.lock:
            return stored_forecasts(service.store.conn, mission_id, step).get(step)

    @app.get("/api/scorecard")
    def get_scorecard() -> dict:
        """The forecast scorecard as last written: skill against a no-change guess, the 10-90 range, the interval score,
        forecasts and distinct target-months, by months ahead, with 'too few to judge' where the months are too few. Measured
        from files; the daily refresh (or scripts/score_track_record.py) writes it."""
        return {**scorecard.summary(scorecard_path), "refresh": scorecard_refresh.state_summary(refresh_state_path)}

    @app.get("/api/forecast-watches")
    def list_watches() -> list[dict]:
        """Each watched forecast step, checked against the actuals its source run now holds: inside, outside (which step, by
        how much), waiting (with the next expected date), or unavailable (with the reason). A notice is kept per change of state."""
        return forecast_watch.check_all(entry_for=entry_for, mission_exists=mission_exists, resolve=resolve_series,
                                        now=now(), path=watch_path)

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
