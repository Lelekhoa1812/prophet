"""The forecasts a mission holds that the drift check can read, one per step, each naming where its band came from.

Motivation: the drift check and its panel read only timesfm_forecast results, and no real mission has recorded one: the
store holds 27 forecasting missions with a delivered forecast_report, and none with a timesfm_forecast. The panel was
therefore empty on real data. The delivered band sits nested under forecast.point and forecast.quantiles.
Logic: the delivered forecast is read first, because it is the band the answer delivers. A timesfm_forecast is the raw
model output, a diagnostic that goal.py says does not replace the delivered forecast, so it is the fallback for a step
that has no delivered band. Within one source the newest result for a step wins. A forecast_report without the nested
band (an older shape) is not a forecast the drift check can read, so it is skipped and the fallback applies.
"""
from __future__ import annotations

import json
from typing import Any

DELIVERED = "forecast_report"
RAW = "timesfm_forecast"


def delivered_band(result: Any) -> dict[str, Any] | None:
    """The delivered forecast inside a forecast_report result, or None when it carries no point and quantile bands."""
    forecast = result.get("forecast") if isinstance(result, dict) else None
    if isinstance(forecast, dict) and isinstance(forecast.get("point"), list) and isinstance(forecast.get("quantiles"), dict):
        return forecast
    return None


def stored_forecasts(conn: Any, mission_id: str, step: int | None = None) -> dict[int, dict[str, Any]]:
    """Each step's forecast: {step: {"source": "delivered" | "timesfm", "result": ..., "args": ...}}, for one step if given."""
    sql = ("SELECT tool, step_idx, args_json, result_json FROM tool_calls WHERE mission_id=? AND tool IN (?,?) "
           "AND status='done'")
    params: list[Any] = [mission_id, DELIVERED, RAW]
    if step is not None:
        sql += " AND step_idx=?"
        params.append(step)
    rows = conn.execute(sql + " ORDER BY updated DESC", params).fetchall()
    chosen: dict[int, dict[str, Any]] = {}
    for row in rows:                                  # newest first, so the first row seen for a source is its newest
        res = json.loads(row["result_json"] or "null") or {}
        if row["tool"] == DELIVERED:
            body = delivered_band(res)
            if body is None:
                continue
            source = "delivered"
        else:
            body, source = res, "timesfm"
        current = chosen.get(row["step_idx"])
        if current is not None and (current["source"] == "delivered" or source == "timesfm"):
            continue                                  # the delivered band beats TimesFM; a newer result of a source beats an older
        chosen[row["step_idx"]] = {"source": source, "result": body,
                                   "args": json.loads(row["args_json"] or "null") or {}}
    return chosen


def own_forecasts(chosen: dict[int, dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The forecasts Prophet itself made, without its researchers' working ones, when it made any.

    Motivation: the console offered a researcher's trial forecast at "step 1101923" beside the delivered one, and the watch
    button picked it (browser check, 2026-12-23). Logic: a researcher's steps are numbered from BRANCH_BLOCK upwards. When the
    answer rests on a researcher's forecast alone, those are kept, because there is no other."""
    from prophet_agent.runtime.goal import BRANCH_BLOCK
    own = {step: entry for step, entry in chosen.items() if step < BRANCH_BLOCK}
    return own or chosen
