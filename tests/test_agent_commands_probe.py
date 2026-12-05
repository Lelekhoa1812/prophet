"""Offline checks for the live command harness's exact canary contracts."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "workflows" / "agent_commands_probe.py"
SPEC = importlib.util.spec_from_file_location("agent_commands_probe", SCRIPT)
probe = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(probe)


def test_echo_canaries_are_scoped_to_exact_task_and_nonce():
    expected = {"alpha": "a" * 30, "beta": "b" * 30}
    receipts = []
    tool = probe.echo_tool(expected, receipts)

    assert tool.fn({"task": "alpha", "nonce": expected["alpha"]}, "alpha-key") == {
        "receipt": "probe_echo_verified", "task": "alpha", "nonce": expected["alpha"]}
    with pytest.raises(ValueError, match="task-scoped"):
        tool.fn({"task": "beta", "nonce": expected["alpha"]}, "wrong-scope")
    with pytest.raises(ValueError, match="task-scoped"):
        tool.fn({"task": "alpha", "nonce": expected["alpha"], "extra": True}, "extra-arg")
    assert len(receipts) == 1


def test_nonce_uses_letters_only_to_avoid_numeric_claim_grounding():
    value = probe.nonce()
    assert len(value) == 30
    assert value.isalpha() and value.islower()


def test_met_is_the_completed_answer_contract_not_the_api_lifecycle_status():
    assert probe.outcome_is_met({"status": "completed", "developer": {
        "status": "met", "stop_reason": "done_verified"}})
    assert not probe.outcome_is_met({"status": "completed", "developer": {
        "status": "partial", "stop_reason": "done_verified"}})
    assert not probe.outcome_is_met({"status": "checkpoint", "developer": {
        "status": "met", "stop_reason": "done_verified"}})


def test_notification_requires_the_expected_side_id_in_parent_evidence():
    answer = {"evidence": [{"kind": "agent_inbox", "items": [
        {"body": {"side_mission_id": "side-1"}}]}]}
    assert probe.consumed_side_notification(answer, "side-1")
    assert not probe.consumed_side_notification(answer, "side-2")
