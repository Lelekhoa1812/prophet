"""Partials of the 2026-12-14 panel rounds: GOLD 125551 (model probability), SPX 060629 (refused call re-sent) and EPL 110653
(a standings table passed as results). Owner decisions 2026-12-14, all three recommended options chosen in AskUserQuestion."""
import pytest

from prophet_agent.forecast import sports
from prophet_agent.runtime import goal as gl
from prophet_agent.runtime import prediction_quality as pq


def _rp(prob, usable=True):
    return {"kind": "tool", "tool": "recession_probability", "args": {}, "result": {"usable": usable, "probability": prob}}


def _scen(source, prob, evidence):
    return {"name": "Fed cuts aggressively in 2027", "probability": prob, "shift_pct": -10, "start": 1,
            "probability_source": source, "evidence": evidence}


# ---- GOLD 125551: a 'model' probability with no recession_probability call is refused at the call, not only at the finish.

def test_a_model_probability_with_no_recession_call_is_refused_at_the_call():
    detail = pq.scenario_model_label_refusal([_scen("model", 0.25, "my own reading")], [])
    assert detail and "no recession_probability call" in detail


def test_a_model_probability_that_matches_the_usable_call_is_not_refused():
    assert pq.scenario_model_label_refusal([_scen("model", 0.25, "recession_probability step 1")], [_rp(0.25)]) is None


def test_a_model_probability_far_from_the_call_is_refused_with_its_value():
    detail = pq.scenario_model_label_refusal([_scen("model", 0.25, "recession_probability step 1")], [_rp(0.114)])
    assert detail and "0.114" in detail


def test_the_model_refusal_is_silent_without_model_scenarios():
    assert pq.scenario_model_label_refusal([_scen("judgement", 0.1, "x")], []) is None
    assert pq.scenario_model_label_refusal([], []) is None


# ---- SPX 060629: a refused call sent again unchanged is named as such, so the lead changes it or drops the branch.

def _rejected(name, args):
    return {"kind": "tool", "tool": name, "args": args, "error": "refused", "rejected": True}


def test_the_same_refused_call_sent_again_with_nothing_run_since_is_recognised():
    args = {"scenarios": [{"name": "a", "probability": 0.6}]}
    assert gl._refused_unchanged("scenario_forecast", args, [_rejected("scenario_forecast", args)]) is True


def test_a_refused_call_with_different_arguments_is_not_the_same_call():
    history = [_rejected("scenario_forecast", {"scenarios": [{"name": "a", "probability": 0.6}]})]
    assert gl._refused_unchanged("scenario_forecast", {"scenarios": [{"name": "a", "probability": 0.4}]}, history) is False


def test_a_refusal_followed_by_any_other_step_is_not_the_same_call():
    args = {"scenarios": [{"name": "a", "probability": 0.6}]}
    history = [_rejected("scenario_forecast", args),
               {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://x"}, "result": {"ok": True}}]
    assert gl._refused_unchanged("scenario_forecast", args, history) is False
    assert gl._refused_unchanged("scenario_forecast", args, []) is False


# ---- EPL 110653: a standings table is named as a standings table, not as a CSV with missing columns.

STANDINGS = "Pos,Team,Pld,W,D,L,GF,GA,Pts\n1,Arsenal,10,7,2,1,20,8,23\n2,Chelsea,10,6,2,2,18,10,20\n"


def test_a_standings_table_passed_as_results_is_refused_as_a_standings_table():
    with pytest.raises(ValueError, match="standings table"):
        sports.read_matches_csv(STANDINGS)


def test_a_match_file_still_reads():
    matches = sports.read_matches_csv("date,home,away,home_goals,away_goals\n2026-08-15,Arsenal,Chelsea,2,1\n")
    assert len(matches) == 1


def test_a_file_with_a_team_column_and_no_totals_keeps_the_generic_message():
    with pytest.raises(ValueError, match="needs columns home and away") as err:
        sports.read_matches_csv("team\nArsenal\nChelsea\n")
    assert "standings table" not in str(err.value)


# ---- C3 (open audit item, GAP_ANALYSIS_20261211): a scenario's shift runs against the direction its own evidence states.

def _sf(*rows):
    return [{"kind": "tool", "tool": "scenario_forecast", "args": {"scenarios": list(rows)}, "result": {"ok": True}}]


def test_a_positive_shift_on_evidence_that_calls_the_input_bearish_is_flagged_as_advisory():
    row = {"name": "Geopolitical escalation", "probability": 0.2, "probability_source": "judgement", "shift_pct": 20,
           "evidence": "the source calls the war a bearish input"}
    out = pq.check_scenario_sign_consistent(_sf(row))
    assert out["ok"] is False and out["severity"] == "note" and "Geopolitical" in out["detail"]
    assert any(c["name"] == "scenario_sign_consistent" for c in pq.prediction_checks(_sf(row)))


def test_a_negative_shift_on_bearish_evidence_agrees_and_passes():
    row = {"name": "Geopolitical escalation", "probability": 0.2, "probability_source": "judgement", "shift_pct": -20,
           "evidence": "a bearish input"}
    assert pq.check_scenario_sign_consistent(_sf(row))["ok"] is True


def test_negated_or_mixed_cues_are_not_read():
    base = {"name": "x", "probability": 0.2, "probability_source": "judgement", "shift_pct": 20}
    assert pq.check_scenario_sign_consistent(_sf({**base, "evidence": "not bearish, a tailwind"}))["ok"] is True
    assert pq.check_scenario_sign_consistent(_sf({**base, "evidence": "bearish and bullish both"}))["ok"] is True
    assert pq.check_scenario_sign_consistent(_sf({**base, "evidence": "cuts and rises in the source"}))["ok"] is True


def test_a_zero_or_missing_shift_and_no_forecast_are_not_read():
    assert pq.check_scenario_sign_consistent(_sf({"name": "x", "shift_pct": 0, "evidence": "bearish"}))["ok"] is True
    assert pq.check_scenario_sign_consistent(_sf({"name": "x", "evidence": "bearish"}))["ok"] is True
    assert pq.check_scenario_sign_consistent([]) is None
