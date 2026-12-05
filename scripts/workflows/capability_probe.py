#!/usr/bin/env python3
"""Run measured live-LLM probes for explicit capability loading and context workspace use.

Examples (from the repository root)::

    PYTHONPATH=src .venv/bin/python scripts/workflows/capability_probe.py --cases capability
    PYTHONPATH=src .venv/bin/python scripts/workflows/capability_probe.py --cases all --repeat 2 --model <catalog-id>

Each run uses a fresh SQLite database below ``data/capability_probe`` and writes a
JSON report containing evidence from the event and tool ledgers. Prompt text and
provider credentials are never included in the report.
"""
from __future__ import annotations

import argparse
import json
import secrets
import string
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

DEFAULT_SKILLS = (
    "first-contact-profile",
    "missing-data-and-gaps",
    "web-research-playbook",
    "deliverables-and-handover",
)


class RecordingClient:
    """Record request sizes, resolved models and usage without retaining prompt text."""

    def __init__(self, client: Any, calls: list[dict[str, Any]], loaded_events):
        self._client = client
        self.calls = calls
        self.loaded_events = loaded_events

    @property
    def chain(self):
        return self._client.chain

    def complete(self, models, messages, **kwargs):
        before = self.loaded_events()
        reply = self._client.complete(models, messages, **kwargs)
        self.calls.append(self._record(models, messages, reply, before))
        return reply

    def stream(self, models, messages, **kwargs):
        before = self.loaded_events()
        reply = None
        for item in self._client.stream(models, messages, **kwargs):
            if item[0] == "done":
                reply = item[1]
            yield item
        if reply is not None:
            self.calls.append(self._record(models, messages, reply, before))

    @staticmethod
    def _record(models, messages, reply, before):
        prompt = json.dumps(messages, ensure_ascii=False, separators=(",", ":"))
        usage = getattr(reply, "usage", {}) or {}
        return {
            "requested_models": list(models),
            "resolved_model": getattr(reply, "model", None),
            "prompt_chars": len(prompt),
            "prompt_tokens": usage.get("prompt_tokens") or usage.get("input_tokens"),
            "completion_tokens": usage.get("completion_tokens") or usage.get("output_tokens"),
            "elapsed_s": getattr(reply, "elapsed_s", None),
            "loaded_event_seq_before_request": max((event["seq"] for event in before), default=0),
            "loaded_capabilities_before_request": [event["payload"].get("activation_id") for event in before],
        }


def make_probe_tool(expected_nonce: str, observed: list[dict[str, Any]]):
    """Create a deterministic canary tool whose only accepted argument is the run nonce."""
    from prophet_agent.runtime.runner import Tool

    def run(args: dict, _key: str) -> dict:
        if set(args) != {"nonce"}:
            raise ValueError("probe_echo requires exactly the nonce argument")
        if args["nonce"] != expected_nonce:
            raise ValueError("probe_echo nonce did not match this run")
        result = {"receipt": "probe_echo_verified", "nonce": expected_nonce}
        observed.append({"args": dict(args), "result": result})
        return result

    return Tool("probe_echo", run, idempotent=True, title="Canary echo", activity="Verifying a canary",
                doc="probe_echo(nonce: exact text): verify the exact nonce supplied in the request and return a receipt.")


def _context_placeholder_tool():
    from prophet_agent.runtime.runner import Tool
    from prophet_agent.tools import spec_doc
    from prophet_agent.tools.context_tool import CONTEXT_FILES_SPEC

    return Tool("context_files", lambda _args, _key: {}, idempotent=True, title="Context files",
                doc=spec_doc(CONTEXT_FILES_SPEC))


def _events(service, mission_id: str) -> list[dict]:
    return service.store.events(mission_id)


def _tool_ledger(service, mission_id: str) -> list[dict]:
    with service.store.lock:
        rows = service.store.conn.execute(
            "SELECT tool,args_json,status,result_json,error FROM tool_calls WHERE mission_id=? ORDER BY step_idx",
            (mission_id,),
        ).fetchall()
    return [{"tool": row["tool"], "arguments": json.loads(row["args_json"]), "status": row["status"],
             "result": json.loads(row["result_json"]) if row["result_json"] else None,
             "error_type": row["error"].split(":", 1)[0] if row["error"] else None}
            for row in rows]


def _case_succeeded(*, status: str, outcome: dict, capability_load_verified: bool,
                    load_preceded_first_request: bool, execution_verified: bool) -> bool:
    """A successful probe must finish met, load all selections before inference, and prove its canary operation."""
    return (status == "completed" and outcome.get("status") == "met" and
            outcome.get("stop_reason") == "done_verified" and capability_load_verified and
            load_preceded_first_request and execution_verified)


def _case_goal(case: str, nonce: str, skills: tuple[str, ...]) -> tuple[str, list[str]]:
    from prophet_agent import mentions

    links = [mentions.link("skill", name, "/" + name.replace("-", "_")) for name in skills]
    if case == "capability":
        links.append(mentions.link("tool", "probe_echo", "/probe_echo"))
        goal = ("Use the selected playbooks as applicable. Complete this canary by invoking the selected probe_echo tool "
                f"with exactly this nonce: {nonce}. Then report the returned receipt.")
        return " ".join([*links, goal]), [*skills, "probe_echo"]
    links.append(mentions.link("tool", "context_files", "/context_files"))
    path = f"probe/{nonce}.md"
    initial, revised = f"CANARY_{nonce}", f"PATCHED_{nonce}"
    goal = ("Use the selected playbooks as applicable. With the selected context_files tool, in order: write a new "
            f"Markdown file at {path} containing exactly {initial}; search for {initial}; patch that exact text to "
            f"{revised}; then read the file and report its final content and version.")
    return " ".join([*links, goal]), [*skills, "context_files"]


def run_case(case: str, index: int, model: str | None, skills: tuple[str, ...], root: Path,
             timeout_s: float, max_iterations: int) -> dict[str, Any]:
    from prophet_agent.api.app import default_brain_factory
    from prophet_agent.api.service import MissionService
    from prophet_agent.nim.errors import redact
    from prophet_agent.runtime.goal import GoalConfig
    from prophet_agent.runtime.runner import Tool
    from prophet_agent.settings import Settings

    started = datetime.now(timezone.utc).isoformat()
    run_id = f"{case}-{index:02d}-{uuid.uuid4().hex[:8]}"
    directory = root / run_id
    directory.mkdir(parents=True, exist_ok=False)
    # Alphabetic canaries avoid triggering the forecast evaluator's numeric-claim checks.
    nonce = "".join(secrets.choice(string.ascii_lowercase) for _ in range(32))
    observed: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    probe_tool = make_probe_tool(nonce, observed)
    tools = {"probe_echo": probe_tool, "context_files": _context_placeholder_tool()}
    mission_ref: dict[str, str] = {}

    class ProbeMissionService(MissionService):
        def _name(self, mission_id: str, text: str) -> None:
            # Avoid the service's separate background title request; every provider call belongs to the measured mission.
            return None

    def loaded_events():
        mission_id = mission_ref.get("id")
        if not mission_id:
            return []
        return [event for event in service.store.events(mission_id) if event["kind"] == "capability.loaded"]

    def brain_factory(chosen_model: str | None = None):
        brain = default_brain_factory(chosen_model)
        brain.client = RecordingClient(brain.client, calls, loaded_events)
        return brain

    service = ProbeMissionService(
        directory / "mission.sqlite", brain_factory, tools,
        goal_cfg=GoalConfig(max_iterations=max_iterations, tool_budget=12, auto_delegate=False),
    )
    mission_id = None
    report: dict[str, Any] = {"case": case, "run_id": run_id, "started_at": started,
                              "requested_model": model, "nonce": nonce, "skills": list(skills),
                              "database": str(directory / "mission.sqlite")}
    try:
        provider, model_chain = Settings().planner_choice(model=model)
        report["provider"] = provider
        report["configured_model_chain"] = list(model_chain)
        goal, _ = _case_goal(case, nonce, skills)
        budget = {"max_seconds": int(timeout_s), "max_tool_calls": 12, "auto_continue": 0}
        mission_id = service.create(goal, budget=budget, model=model)
        mission_ref["id"] = mission_id
        capability_rows = service.store.mission(mission_id)["budget"]["capability_selections"]
        report["mission_id"] = mission_id
        service.start(mission_id)
        service.wait(mission_id, timeout=timeout_s + 5)
        if service._busy(mission_id):
            service.cancel(mission_id)
            service.wait(mission_id, timeout=10)

        mission = service.store.mission(mission_id)
        events = _events(service, mission_id)
        ledger = _tool_ledger(service, mission_id)
        loaded = [e["payload"] for e in events if e["kind"] == "capability.loaded"]
        expected_hashes = {(item["kind"], item["name"]): item["sha256"] for item in capability_rows}
        loaded_ok = all(expected_hashes.get((e.get("kind"), e.get("name"))) == e.get("sha256") for e in loaded)
        loaded_names = {(e.get("kind"), e.get("name")) for e in loaded}
        loaded_ok = loaded_ok and set(expected_hashes) <= loaded_names
        echo_entries = [r for r in ledger if r["tool"] == "probe_echo" and r["status"] == "done"]
        echo_ok = case != "capability" or any(
            r["arguments"] == {"nonce": nonce} and (r["result"] or {}).get("receipt") == "probe_echo_verified"
            for r in echo_entries
        )
        context_entries = [r for r in ledger if r["tool"] == "context_files" and r["status"] == "done"]
        context_actions = [r["arguments"].get("action", "list") for r in context_entries]
        context_ok = case != "context"
        execution_ok = echo_ok
        if case == "context":
            context_ok = all(action in context_actions for action in ("write", "search", "patch", "read"))
            expected_path = f"probe/{nonce}.md"
            searches = [r for r in context_entries if r["arguments"].get("action") == "search"]
            context_ok = context_ok and any(
                any(hit.get("path") == expected_path and hit.get("text") == f"CANARY_{nonce}"
                    for hit in (r["result"] or {}).get("matches", []))
                for r in searches
            )
            writes = [r for r in context_entries if r["arguments"].get("action") == "write"]
            patches = [r for r in context_entries if r["arguments"].get("action") == "patch"]
            context_ok = context_ok and any((r["result"] or {}).get("path") == expected_path and
                                             (r["result"] or {}).get("version") == 1 for r in writes)
            context_ok = context_ok and any((r["result"] or {}).get("path") == expected_path and
                                             (r["result"] or {}).get("version") == 2 for r in patches)
            reads = [r for r in context_entries if r["arguments"].get("action") == "read"]
            context_ok = context_ok and any((r["result"] or {}).get("path") == expected_path and
                                             (r["result"] or {}).get("content") == f"PATCHED_{nonce}" and
                                             (r["result"] or {}).get("version") == 2 for r in reads)
            execution_ok = context_ok
        load_preceded_first_request = bool(calls) and set(expected_hashes) <= {
            (event.split(":", 1)[0], event.split(":", 1)[1])
            for event in calls[0]["loaded_capabilities_before_request"] if ":" in event
        }
        outcome = mission.get("answer") if isinstance(mission.get("answer"), dict) else {}

        report.update({
            "status": mission["status"],
            "outcome": outcome,
            "capability_loaded_events": loaded,
            "capability_load_verified": loaded_ok,
            "tool_ledger": ledger,
            "probe_echo_observations": observed,
            "context_actions": context_actions,
            "context_roundtrip_verified": context_ok,
            "provider_requests": calls,
            "resolved_models": sorted({c["resolved_model"] for c in calls if c.get("resolved_model")}),
            "prompt_chars_total": sum(c["prompt_chars"] for c in calls),
            "load_preceded_first_request": load_preceded_first_request,
            "success": _case_succeeded(status=mission["status"], outcome=outcome,
                                        capability_load_verified=loaded_ok,
                                        load_preceded_first_request=load_preceded_first_request,
                                        execution_verified=execution_ok),
        })
    except Exception as exc:  # only exception type and redacted text go into the artifact
        report.update({"success": False, "error_type": type(exc).__name__, "error": redact(str(exc))[:500]})
    finally:
        service.close()
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", choices=("capability", "context", "all"), default="capability")
    p.add_argument("--repeat", type=int, default=1, help="number of fresh runs per selected case (1..20)")
    p.add_argument("--model", help="one enabled model catalogue id; omit to use the configured default chain")
    p.add_argument("--skills", default=",".join(DEFAULT_SKILLS), help="comma-separated stable skill ids (at least four)")
    p.add_argument("--timeout", type=float, default=180, help="per-run wall-clock limit in seconds")
    p.add_argument("--max-iterations", type=int, default=8)
    p.add_argument("--root", type=Path, default=ROOT / "data" / "capability_probe")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if not 1 <= args.repeat <= 20 or args.timeout <= 0 or not 1 <= args.max_iterations <= 100:
        parser().error("repeat must be 1..20, timeout positive, and max-iterations 1..100")
    skills = tuple(s.strip() for s in args.skills.split(",") if s.strip())
    if len(skills) < 4:
        parser().error("select at least four skills to measure multi-skill loading")
    cases = ("capability", "context") if args.cases == "all" else (args.cases,)
    args.root.mkdir(parents=True, exist_ok=True)
    reports = [run_case(case, i, args.model, skills, args.root, args.timeout, args.max_iterations)
               for case in cases for i in range(1, args.repeat + 1)]
    summary = {"created_at": datetime.now(timezone.utc).isoformat(),
               "runs": len(reports), "successes": sum(bool(r.get("success")) for r in reports), "reports": reports}
    bundle = args.root / f"summary-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.json"
    bundle.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"summary": str(bundle), "runs": summary["runs"], "successes": summary["successes"],
                      "statuses": [r.get("status", r.get("error_type")) for r in reports]}, indent=2))
    return 0 if summary["successes"] == summary["runs"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
