#!/usr/bin/env python3
"""Bounded live-provider probe for /agents orchestration and concurrent /btw side requests.

Reports contain ledger evidence and prompt sizes, never prompt text or provider credentials. Each scenario uses a new
SQLite database below data/agent_commands_probe.
"""
from __future__ import annotations

import argparse
import json
import secrets
import string
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


class RecordingClient:
    def __init__(self, client, calls):
        self._client, self.calls = client, calls

    @property
    def chain(self):
        return self._client.chain

    def complete(self, models, messages, **kwargs):
        reply = self._client.complete(models, messages, **kwargs)
        self._record(models, messages, reply)
        return reply

    def stream(self, models, messages, **kwargs):
        reply = None
        for item in self._client.stream(models, messages, **kwargs):
            if item[0] == "done":
                reply = item[1]
            yield item
        if reply is not None:
            self._record(models, messages, reply)

    def _record(self, models, messages, reply):
        prompt = json.dumps(messages, ensure_ascii=False, separators=(",", ":"))
        usage = getattr(reply, "usage", {}) or {}
        self.calls.append({"requested_models": list(models), "resolved_model": getattr(reply, "model", None),
                           "prompt_chars": len(prompt), "prompt_tokens": usage.get("prompt_tokens") or usage.get("input_tokens"),
                           "completion_tokens": usage.get("completion_tokens") or usage.get("output_tokens"),
                           "elapsed_s": getattr(reply, "elapsed_s", None)})


def nonce():
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(30))


def echo_tool(expected, receipts):
    from prophet_agent.runtime.runner import Tool

    def run(args, _key):
        if set(args) != {"nonce", "task"} or args != {"nonce": expected[args.get("task")], "task": args.get("task")}:
            raise ValueError("probe_echo arguments did not match the task-scoped canary")
        receipt = {"receipt": "probe_echo_verified", "task": args["task"], "nonce": args["nonce"]}
        receipts.append(receipt)
        return receipt

    return Tool("probe_echo", run, idempotent=True, title="Canary echo", activity="Verifying canary",
                doc="probe_echo(task: exact task label, nonce: exact task-scoped canary): verify and return the receipt.")


def wait_tool(entered: threading.Event, release: threading.Event):
    from prophet_agent.runtime.runner import Tool

    def run(args, _key):
        if args != {"signal": "hold"}:
            raise ValueError("probe_wait requires signal=hold")
        entered.set()
        if not release.wait(65):
            raise TimeoutError("harness did not release probe_wait")
        return {"released": True}

    return Tool("probe_wait", run, idempotent=True, title="Wait canary", activity="Waiting for side request",
                doc="probe_wait(signal: hold): pause until the live concurrency harness releases the canary.")


def tool_rows(service, mid):
    with service.store.lock:
        rows = service.store.conn.execute("SELECT tool,args_json,status,result_json,error FROM tool_calls WHERE mission_id=? ORDER BY step_idx", (mid,)).fetchall()
    return [{"tool": r["tool"], "arguments": json.loads(r["args_json"]), "status": r["status"],
             "result": json.loads(r["result_json"]) if r["result_json"] else None,
             "error_type": r["error"].split(":", 1)[0] if r["error"] else None} for r in rows]


def create_service(directory, model, tools, calls):
    from prophet_agent.api.app import default_brain_factory
    from prophet_agent.api.service import MissionService
    from prophet_agent.runtime.goal import GoalConfig

    class ProbeService(MissionService):
        def _name(self, _mid, _text):
            return None  # avoid the unrelated title-generation request

    def brain_factory(chosen=None):
        brain = default_brain_factory(chosen)
        brain.client = RecordingClient(brain.client, calls)
        return brain

    return ProbeService(directory / "mission.sqlite", brain_factory, tools,
                        goal_cfg=GoalConfig(max_iterations=12, tool_budget=12, auto_delegate=False))


def outcome(service, mid):
    from prophet_agent.api.outcome import outcome_for
    m = service.store.mission(mid)
    return outcome_for(m["status"], m.get("answer"), m.get("budget"), service.store.events(mid))


def outcome_is_met(value: dict[str, Any]) -> bool:
    """The API's outcome status is mission lifecycle; the answer contract lives under developer.status."""
    return (value.get("status") == "completed" and value.get("developer", {}).get("status") == "met" and
            value.get("developer", {}).get("stop_reason") == "done_verified")


def consumed_side_notification(answer: dict[str, Any], side_id: str) -> bool:
    return any(ev.get("kind") == "agent_inbox" and any(
        item.get("body", {}).get("side_mission_id") == side_id for item in ev.get("items", []))
        for ev in answer.get("evidence", []))


def run_agents(directory: Path, model: str | None, timeout: float) -> dict[str, Any]:
    from prophet_agent import mentions
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.settings import Settings

    expected = {"alpha": nonce(), "beta": nonce()}
    receipts: list[dict] = []
    calls: list[dict] = []
    tool = echo_tool(expected, receipts)
    service = create_service(directory, model, {"probe_echo": tool}, calls)
    goal = ("/agents Assign two distinct child tasks: task alpha must invoke probe_echo with task='alpha' and its exact "
            f"nonce {expected['alpha']}; task beta must invoke probe_echo with task='beta' and its exact nonce {expected['beta']}. "
            "Collect both receipts and report the two distinct results. " +
            mentions.link("tool", "probe_echo", "/probe_echo"))
    mid = None
    report: dict[str, Any] = {"case": "agents", "requested_model": model, "nonces": expected,
                              "database": str(directory / "mission.sqlite"), "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        report["provider_choice"] = Settings().planner_choice(model=model)
        mid = service.create(goal, budget={"max_seconds": int(timeout), "auto_continue": 0}, model=model)
        report["mission_id"] = mid
        service.start(mid)
        service.wait(mid, timeout=timeout + 5)
        if service._busy(mid):
            service.cancel(mid)
            service.wait(mid, timeout=5)
        m = service.store.mission(mid)
        sessions = AgentSessions(service.store)
        roster = sessions.list(mid, limit=20)["items"]
        transcripts = {a["agent_id"]: sessions.transcript(mid, a["agent_id"], limit=200) for a in roster}
        ledger = tool_rows(service, mid)
        echo = [r for r in ledger if r["tool"] == "probe_echo" and r["status"] == "done"]
        verified = {task: any(r["arguments"] == {"task": task, "nonce": value} and r["result"] ==
                              {"receipt": "probe_echo_verified", "task": task, "nonce": value} for r in echo)
                    for task, value in expected.items()}
        report.update({"status": m["status"], "outcome": outcome(service, mid), "answer": m.get("answer"),
                       "roster": roster, "child_transcripts": transcripts, "tool_ledger": ledger,
                       "provider_calls": calls, "verified_task_receipts": verified,
                       "success": m["status"] == "completed" and outcome_is_met(outcome(service, mid)) and
                       len(roster) >= 2 and all(verified.values()) and all(transcripts[a["agent_id"]]["items"] for a in roster)})
    except Exception as exc:
        report.update({"success": False, "error_type": type(exc).__name__, "error": str(exc)[:500], "provider_calls": calls})
    finally:
        service.close()
    return report


def run_btw(directory: Path, model: str | None, timeout: float) -> dict[str, Any]:
    from fastapi.testclient import TestClient
    from prophet_agent import mentions
    from prophet_agent.api.app import create_app
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.settings import Settings

    expected = {"side": nonce()}
    receipts: list[dict] = []
    calls: list[dict] = []
    entered, release = threading.Event(), threading.Event()
    tools = {"probe_echo": echo_tool(expected, receipts), "probe_wait": wait_tool(entered, release)}
    service = create_service(directory, model, tools, calls)
    parent_goal = ("This task must invoke probe_wait with signal='hold'. While held, receive and read the side-mission "
                   "completion notification, then report it and finish. " + mentions.link("tool", "probe_wait", "/probe_wait"))
    parent_id = None
    report: dict[str, Any] = {"case": "btw", "requested_model": model, "nonce": expected["side"],
                              "database": str(directory / "mission.sqlite"), "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        report["provider_choice"] = Settings().planner_choice(model=model)
        parent_id = service.create(parent_goal, budget={"max_seconds": int(timeout), "auto_continue": 0}, model=model)
        before = service.store.mission(parent_id)
        report["parent_mission_id"] = parent_id
        service.start(parent_id)
        if not entered.wait(min(65, timeout)):
            raise TimeoutError("lead did not enter probe_wait within the bounded wait")
        during = service.store.mission(parent_id)
        report["parent_was_running_while_waiting"] = during["status"] == "running" and service._busy(parent_id)
        original_identity = (before["id"], before["goal"], before["notebook_id"])
        api = create_app(service)
        request_key = "probe-" + uuid.uuid4().hex
        side_goal = (f"/btw Verify this exact task-scoped nonce by calling probe_echo with task='side' and nonce {expected['side']}; "
                     "then report the exact receipt. " + mentions.link("tool", "probe_echo", "/probe_echo"))
        with TestClient(api) as client:
            response = client.post(f"/api/missions/{parent_id}/sides", json={"goal": side_goal, "request_key": request_key, "model": model})
            report["side_api_status"] = response.status_code
            response.raise_for_status()
            side_id = response.json()["id"]
            duplicate = client.post(f"/api/missions/{parent_id}/sides", json={"goal": side_goal, "request_key": request_key, "model": model})
            report["duplicate_api_status"] = duplicate.status_code
            duplicate.raise_for_status()
            duplicate_id = duplicate.json()["id"]
            side_link = service.store.side_link(side_id)
            side_mission = service.store.mission(side_id)
            service.wait(side_id, timeout=timeout + 5)
            side_after = service.store.mission(side_id)
            listed = client.get(f"/api/missions/{parent_id}/sides")
            listed.raise_for_status()
            api_sides = listed.json()
            side_ledger = tool_rows(service, side_id)
            side_echo = any(r["tool"] == "probe_echo" and r["status"] == "done" and
                            r["arguments"] == {"task": "side", "nonce": expected["side"]} and
                            r["result"] == {"receipt": "probe_echo_verified", "task": "side", "nonce": expected["side"]}
                            for r in side_ledger)
            sessions = AgentSessions(service.store)
            inbox = sessions.inbox(parent_id, "main", limit=100)
            report.update({"side_id": side_id, "duplicate_side_id": duplicate_id, "side_link": side_link,
                           "side_initial_notebook_id": side_mission.get("notebook_id"), "side_status": side_after["status"],
                           "side_outcome": outcome(service, side_id), "side_answer": side_after.get("answer"),
                           "side_ledger": side_ledger, "side_receipt_verified": side_echo,
                           "api_side_roster": api_sides, "parent_inbox": inbox,
                           "parent_identity_unchanged": original_identity == (service.store.mission(parent_id)["id"],
                               service.store.mission(parent_id)["goal"], service.store.mission(parent_id)["notebook_id"]),
                           "provider_calls_before_release": calls})
            side_row = next((row for row in api_sides if row.get("id") == side_id), {})
            report["side_link_after_completion"] = service.store.side_link(side_id)
            report["side_completed_and_notified"] = (side_after["status"] == "completed" and
                outcome_is_met(outcome(service, side_id)) and side_echo and duplicate_id == side_id and
                side_link.get("parent_mission_id") == parent_id and side_mission.get("notebook_id") is None and
                bool(side_row.get("notified_at")) and
                any("side" in json.dumps(item, ensure_ascii=False).casefold() or side_id in json.dumps(item) for item in inbox["items"]))
        release.set()
        service.wait(parent_id, timeout=timeout + 5)
        if service._busy(parent_id):
            service.cancel(parent_id)
            service.wait(parent_id, timeout=5)
        parent_after = service.store.mission(parent_id)
        parent_ledger = tool_rows(service, parent_id)
        parent_answer = parent_after.get("answer") or {}
        consumed = consumed_side_notification(parent_answer, report.get("side_id", ""))
        report.update({"parent_status": parent_after["status"], "parent_outcome": outcome(service, parent_id),
                       "parent_answer": parent_after.get("answer"), "parent_ledger": parent_ledger,
                       "provider_calls": calls,
                       "parent_consumed_notification": consumed,
                       "success": report.get("parent_was_running_while_waiting", False) and
                           report.get("side_completed_and_notified", False) and report.get("parent_identity_unchanged", False) and
                           consumed and
                           any(r["tool"] == "probe_wait" and r["status"] == "done" and r["result"] == {"released": True}
                               for r in parent_ledger) and parent_after["status"] == "completed" and
                           outcome_is_met(outcome(service, parent_id))})
    except Exception as exc:
        report.update({"success": False, "error_type": type(exc).__name__, "error": str(exc)[:500], "provider_calls": calls})
    finally:
        release.set()
        if parent_id:
            service.wait(parent_id, timeout=10)
        service.close()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("agents", "btw", "all"), default="all")
    parser.add_argument("--model", help="Optional enabled planner catalogue ID")
    parser.add_argument("--timeout", type=int, default=150, help="Per mission timeout in seconds (max 240)")
    parser.add_argument("--output", type=Path, help="Optional JSON report path")
    args = parser.parse_args()
    if not 30 <= args.timeout <= 240:
        parser.error("--timeout must be between 30 and 240 seconds")
    root = ROOT / "data" / "agent_commands_probe"
    root.mkdir(parents=True, exist_ok=True)
    cases = ("agents", "btw") if args.case == "all" else (args.case,)
    reports = []
    for case in cases:
        run_id = f"{case}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        directory = root / run_id
        directory.mkdir(parents=True, exist_ok=False)
        result = run_agents(directory, args.model, args.timeout) if case == "agents" else run_btw(directory, args.model, args.timeout)
        reports.append(result)
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "cases": reports,
              "success": bool(reports) and all(item.get("success") is True for item in reports)}
    encoded = json.dumps(report, indent=2, ensure_ascii=False, default=str)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
    print(encoded)
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
