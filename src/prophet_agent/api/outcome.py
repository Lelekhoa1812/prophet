"""Why a mission stopped short of a verified answer, in plain words for the person.

Motivation vs Logic
Motivation: a partial or stopped mission used to carry one label and the planner's note. A person could not tell a failed
check from an untraced figure or a spent allowance, and the planner's note named code (``ps.Ledger()``, tool names).
Logic: the reasons are read from the stored answer, the mission events and the budget. Each reason has one code, one
plain sentence and one next step. Check names map to plain phrases; the planner's own text is kept under ``developer``
and is never shown as a reason. Nothing here changes a status; it only explains the one the runtime recorded.
"""
from __future__ import annotations

from typing import Any

# What a failed check means, in words a person can act on. A check with no entry falls back to a generic phrase, so a
# new check name is never shown raw.
CHECK_PLAIN = {
    "analysis_ledger": "the analysis notes were not saved",
    "answer_file_exists": "the answer names an image that was not made",
    "answer_signal_search": "the forecast line is flat and no outside driver was tested for a direction",
    "baseline_compared": "the forecast did not pass the comparison with a simple baseline",
    "beats_or_reports": "the answer does not say whether the forecast beats a simple baseline",
    "controls_tested": "the controls were not tested",
    "data_inspected": "the data was not inspected first",
    "data_scanned": "the data was not checked for problems",
    "deliverable_exists": "a promised file was not produced",
    "deliverable_hash": "a produced file could not be checksummed",
    "deliverable_kinds": "the files produced are not the kinds promised",
    "forecast_exists": "no forecast was produced",
    "forecast_finite": "the forecast has values that are not numbers",
    "forecast_length": "the forecast length does not match the request",
    "has_baselines": "no simple baseline was run for comparison",
    "health_repaired": "the forecast failed a shape check and was not fixed",
    "horizon_matches_request": "the forecast period differs from the one asked for",
    "horizon_present": "the forecast period is missing",
    "interval_order": "the likely range is not ordered from low to high",
    "metrics_finite": "an accuracy figure is not a number",
    "model_does_not_beat_baseline": "a simple baseline was more accurate than the forecast",
    "non_negative_when_history_is": "the forecast goes below zero where the history cannot",
    "plausible_scale": "the forecast is far from the scale of the history",
    "scan_decisions_recorded": "a data problem was found and no decision was recorded for it",
    "answer_average_range": "the answer leaves out the range for the average that was asked for",
    "answer_band_coverage_matches_report": "a range's past hit rate is credited to the wrong forecast",
    "answer_benchmark_matches": "the answer names a best simple rule that the backtest does not support",
    "answer_blend_described_right": "the answer describes the blended forecast wrongly",
    "answer_causes_cited": "the answer gives a cause for a change without a source or a test",
    "answer_centre_named_right": "the answer names the wrong method for the forecast line",
    "answer_coverage_figures_agree": "the answer gives two different hit rates for the same range",
    "answer_cycle_matches_health": "the answer describes the repeating cycle wrongly",
    "answer_data_end": "the answer says the data runs past its last observation",
    "answer_figures_match_cited_source": "a figure is not in the source the answer cites for it",
    "answer_flat_claim_after_tilt": "the answer calls the forecast flat when it was adjusted",
    "answer_forecast_stored": "the answer states a forecast that no forecast step produced",
    "answer_latest_value": "the latest value in the answer is not the last one observed",
    "answer_level_not_summed": "the answer adds up a price or rate, which means nothing",
    "answer_level_sentence": "the answer does not say why the forecast line is flat",
    "answer_market_price": "a market price in the answer matches no price that was read",
    "answer_measures_match": "a measured figure in the answer was never measured",
    "answer_metric_named": "the answer misnames the accuracy score",
    "answer_probability_figures_agree": "the answer gives two different probabilities for the same event",
    "answer_real_series": "the answer used stand-in data for a real series that was asked for",
    "answer_same_point_figures": "the answer gives two different figures for the same date",
    "answer_scan_consistent": "the answer contradicts what the data check found",
    "answer_scores_match": "an accuracy score in the answer matches none that was computed",
    "answer_series_health_matches": "the answer reports a series' health check wrongly",
    "answer_shift_count_matches": "the answer miscounts the sudden changes in level",
    "answer_shift_dates_match": "the answer misdates a sudden change in level",
    "answer_sports_settings_match": "the answer states season settings that differ from the simulation",
    "answer_table_matches_forecast": "a table in the answer does not match the forecast",
    "answer_team_probability": "a team's probability does not match the simulation",
    "answer_total_range_named": "the range given for the total rests on an assumption the answer does not state",
    "answer_total_withheld": "the answer states a total that was held back",
    "answer_treatment_applied": "the answer says unusual values were adjusted when they were not",
    "forecast_in_level_units": "the forecast is on a transformed scale, not the series' own units",
    "panel_centre_matches_backtest": "the grouped forecast uses a method the backtest scored clearly worse",
    "series_covers_download": "the forecast used only part of the downloaded data",
    "sports_band_expansion_applied": "the sports range was not widened as the settings require",
}
GENERIC_CHECK = "a required check did not pass"

# One next step per reason code. Every code the API can return has one (tested).
NEXT_STEP = {
    "blocked_by_check": "Ask again and name the piece that was missing, or continue the work so the failed checks can be fixed.",
    "unverified_figures": "Check the listed figures against the results. Ask again so they are worked out from the files.",
    "stalled": "Add detail to the request (the column to forecast, the time range, or what the numbers mean) and try again.",
    "answered_now": "Continue the work if the missing parts matter to you.",
    "answered_at_limit": "Ask a follow-up in this notebook to carry the work on.",
    "budget_spent": "Continue to let Prophet keep going, or answer now with what it has found.",
    "not_settled": "Read the answer as partial. Ask again with more detail to close the gap.",
    "impossible": "Add more history or more detail, or change what you are asking for.",
    "failed": "Try again. If it keeps happening, rephrase the request or share your data in a different layout.",
    "outcome_unknown": "Check the result of that step yourself, then start a new request.",
    "cancelled": "Ask it again when you are ready, or change the question.",
}

USER_REASON = {
    "blocked_by_check": "Some required checks did not pass, so the answer is partial.",
    "unverified_figures": "Some figures in the answer could not be traced to the analysis results. They are listed below.",
    "stalled": "Prophet kept repeating the same step, so it stopped with what it had found.",
    "answered_now": "You asked for the answer now, so it was written from the evidence found so far.",
    "answered_at_limit": "This run reached its working time limit, so it was written from the evidence found so far.",
    "budget_spent": "This part of the work used up its allowance. Every step so far is kept.",
    "not_settled": "The checks did not all settle, so the answer says what was established and what was not.",
    "impossible": "The data or the request does not support a reliable forecast.",
    "failed": "Something went wrong while Prophet was working.",
    "outcome_unknown": "Prophet paused because a step may not have finished.",
    "cancelled": "You stopped this question. Nothing more was done after that.",
}

BUDGET_REASON = {
    "max_seconds": "This part of the work used its time allowance.",
    "max_tool_calls": "This part of the work used its tool-call allowance.",
    "model_service": "The language model service failed several times in a row. Every step so far is kept; continuing retries from here.",
}

STALL_MARK = "kept repeating the same step"


def _reason(code: str, **extra: Any) -> dict:
    return {"code": code, "user_reason": USER_REASON[code], "next_step": NEXT_STEP[code], **extra}   # extra may override both


def _partial_reasons(answer: dict, budget: dict) -> list[dict]:
    out: list[dict] = []
    failed = [str(n) for n in answer.get("contract_failures") or [] if n]
    if failed:
        checks = [{"name": n, "plain": CHECK_PLAIN.get(n, GENERIC_CHECK)} for n in failed]
        out.append(_reason("blocked_by_check", checks=checks))
    figures = [str(f) for f in answer.get("unverified") or [] if f not in (None, "")]
    if figures and answer.get("mode") == "quick":
        # Live 2026-12-11: a quick answer's figure missing from its sources was explained as "could not be traced to the
        # analysis results ... worked out from the files". A quick answer has sources, not analysis results or files.
        out.append(_reason("unverified_figures", figures=figures, figures_label="Not found in the sources",
                           user_reason="Some figures in the answer were not found in the sources it cites. They are listed below.",
                           next_step="Open the cited sources to check them, or ask for a full run to work them out."))
    elif figures:
        out.append(_reason("unverified_figures", figures=figures))
    reason_text = answer.get("reason") if isinstance(answer.get("reason"), str) else ""
    if STALL_MARK in reason_text:
        out.append(_reason("stalled"))
    if budget.get("answered_at_limit"):
        out.append(_reason("answered_at_limit"))
    elif budget.get("finish_now"):
        out.append(_reason("answered_now"))
    if not out:
        out.append(_reason("not_settled"))
    return out


def outcome_for(status: str, answer: Any, budget: dict | None, events: list[dict]) -> dict:
    """The named reasons a mission stopped, its developer text, and nothing else.

    ``status`` is the mission status. ``answer`` is the stored answer (a dict, or None while running). ``events`` are the
    mission's events in order, so the last checkpoint names the allowance that ran out."""
    answer = answer if isinstance(answer, dict) else {}
    budget = budget or {}
    kind = str(answer.get("status") or status)
    reasons: list[dict] = []
    if status == "checkpoint":
        last = next((e.get("payload") or {} for e in reversed(events) if e.get("kind") == "mission.checkpoint"), {})
        which = last.get("which")
        extra: dict[str, Any] = {}
        if which == "model_service" and isinstance(last.get("detail"), str) and last["detail"].strip():
            # What the provider said (already redacted when the checkpoint was written), so a person can tell an outage from a
            # refused request. Matilda's "upstream error" on the planner schema read only "HTTP 502" before this, 2026-12-04.
            extra["detail"] = last["detail"].strip()[:300]
        reasons.append(_reason("budget_spent", which=which, user_reason=BUDGET_REASON.get(str(which), USER_REASON["budget_spent"]),
                               **extra))
    elif kind == "partial":
        reasons.extend(_partial_reasons(answer, budget))
    elif kind == "stalled":
        reasons.append(_reason("stalled"))
    elif kind == "impossible":
        reasons.append(_reason("impossible"))
    elif kind == "failed":
        reasons.append(_reason("failed"))
    elif kind == "outcome_unknown":
        reasons.append(_reason("outcome_unknown"))
    elif kind == "cancelled":
        reasons.append(_reason("cancelled"))
    developer = {
        "status": kind,
        "stop_reason": answer.get("stop_reason"),
        "reason": answer.get("reason") if isinstance(answer.get("reason"), str) else None,
        "contract_failures": list(answer.get("contract_failures") or []),
    }
    return {"status": status, "reasons": reasons, "developer": developer}
