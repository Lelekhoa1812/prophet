"""A checkpoint caused by the language model service carries what the provider said, so a person can tell an outage from a
refused request (Matilda, 2026-12-04: the card said only "HTTP 502")."""
from prophet_agent.api.outcome import outcome_for


def checkpoint(which, detail=None):
    payload = {"which": which}
    if detail is not None:
        payload["detail"] = detail
    return {"kind": "mission.checkpoint", "payload": payload}


def test_model_service_reason_carries_the_provider_detail():
    out = outcome_for("checkpoint", None, {}, [checkpoint("model_service", "nim-exhausted: matilda: HTTP 502 (upstream error)")])
    reason = out["reasons"][0]
    assert reason["which"] == "model_service"
    assert reason["detail"] == "nim-exhausted: matilda: HTTP 502 (upstream error)"
    assert "language model service" in reason["user_reason"]


def test_other_allowances_carry_no_detail():
    for which in ("max_seconds", "max_tool_calls"):
        reason = outcome_for("checkpoint", None, {}, [checkpoint(which, "budget spent")])["reasons"][0]
        assert "detail" not in reason


def test_a_missing_or_blank_detail_is_left_out():
    assert "detail" not in outcome_for("checkpoint", None, {}, [checkpoint("model_service")])["reasons"][0]
    assert "detail" not in outcome_for("checkpoint", None, {}, [checkpoint("model_service", "   ")])["reasons"][0]


def test_the_latest_checkpoint_wins():
    events = [checkpoint("model_service", "first"), checkpoint("max_seconds", "x"), checkpoint("model_service", "latest")]
    assert outcome_for("checkpoint", None, {}, events)["reasons"][0]["detail"] == "latest"
