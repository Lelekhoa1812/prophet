"""Long-horizon child loop regression using synthetic data only.

This exercises real goal-loop steps, the SQLite tool-call ledger and child transcript mirror. No model or external data is used.
"""
from __future__ import annotations

from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.goal import GoalConfig, _one_agent
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store


TOTAL_SYNTHETIC_CALLS = 1_001
SYNTHETIC_TOOL_TEXT = "SYNTHETIC fixture output; not observed data. " + ("x" * 650)


class LongHorizonBrain:
    def __init__(self, target: int):
        self.target = target
        self.tool_plans = 0
        self.finish_plans = 0
        self.executed = 0
        self.decision_calls = 0
        self.write_calls = 0
        self.max_prompt_chars = 0
        self.compactions = 0
        self.largest_prompt = ""
        self.prompt_max_by_phase = {}
        self.prompt_max_by_horizon = {"early": 0, "middle": 0, "late": 0}
        self.prompt_evidence_items = 0

    def decide(self, messages, schema, name):
        self.decision_calls += 1
        chars = sum(len(m.get("content", "")) for m in messages)
        phase = name
        self.prompt_max_by_phase[phase] = max(self.prompt_max_by_phase.get(phase, 0), chars)
        horizon = "early" if self.executed <= 100 else "middle" if self.executed <= 200 else "late"
        self.prompt_max_by_horizon[horizon] = max(self.prompt_max_by_horizon[horizon], chars)
        self.prompt_evidence_items = max(self.prompt_evidence_items,
            sum(m.get("content", "").count("SYNTHETIC fixture output") for m in messages))
        if chars > self.max_prompt_chars:
            self.max_prompt_chars = chars
            self.largest_prompt = "\n".join(m.get("content", "") for m in messages)[:400]
        if name == "plan":
            if self.tool_plans < self.target:
                self.tool_plans += 1
                n = self.tool_plans
                return {"action": "call_tool", "tool": "synthetic_step", "args": {"step": n},
                        "rationale": "Process the next synthetic record."}
            self.finish_plans += 1
            return {"action": "finish", "rationale": "The requested synthetic records are complete."}
        assert name == "eval", name
        child = self.executed >= self.target
        if child and self.finish_plans:
            return {"verdict": "met", "reason": "All synthetic records were processed.",
                    "answer": "The synthetic validation task is complete.",
                    "findings": ["All requested synthetic records were processed."], "figures": []}
        return {"verdict": "not_met", "reason": "More synthetic records remain.",
                "answer": "Continue processing the synthetic records.", "findings": [], "figures": []}

    def write(self, messages):
        self.write_calls += 1
        chars = sum(len(m.get("content", "")) for m in messages)
        self.prompt_max_by_phase["write"] = max(self.prompt_max_by_phase.get("write", 0), chars)
        horizon = "early" if self.executed <= 100 else "middle" if self.executed <= 200 else "late"
        self.prompt_max_by_horizon[horizon] = max(self.prompt_max_by_horizon[horizon], chars)
        if chars > self.max_prompt_chars:
            self.max_prompt_chars = chars
            self.largest_prompt = "\n".join(m.get("content", "") for m in messages)[:400]
        if any("new observations to fold in" in m.get("content", "").lower() for m in messages):
            self.compactions += 1
        return "Compact synthetic test evidence; continue until the complete fixture is processed."


def test_child_processes_1001_synthetic_calls_with_bounded_prompts_and_replay(tmp_path):
    store_path = tmp_path / "long-horizon.sqlite"
    store = Store(store_path)
    mission_id = store.create_mission("Process the long synthetic fixture", {"max_delegated_calls": 1_100})
    executed_keys = []
    brain = LongHorizonBrain(TOTAL_SYNTHETIC_CALLS)

    def synthetic_step(args, key):
        brain.executed += 1
        executed_keys.append(key)
        return {"synthetic": True, "step": args["step"], "text": SYNTHETIC_TOOL_TEXT}

    tools = {"synthetic_step": Tool("synthetic_step", synthetic_step, idempotent=True,
                                    doc="synthetic_step(step): return one synthetic fixture record")}

    def program(ctx):
        result = _one_agent(ctx, brain, {"agent_type": "general", "task": "Process every synthetic fixture record."},
                            1, tools, GoalConfig(auto_delegate=False), "", [])
        return {"status": "met" if result["status"] == "met" else result["status"], "child": result}

    first = Runtime(store, owner="long-horizon-first").run(mission_id, program)
    assert first["status"] == "completed", first.get("error")
    report = first["result"]["child"]
    assert report["status"] == "met", report.get("reason")
    assert brain.executed == TOTAL_SYNTHETIC_CALLS
    assert len(executed_keys) == TOTAL_SYNTHETIC_CALLS
    assert brain.finish_plans == 1, "the synthetic agent must not finish before all fixture records run"
    assert len(store.tool_results(mission_id, "synthetic_step")) == TOTAL_SYNTHETIC_CALLS

    raw_evidence_chars = sum(len(str(row.get("result", ""))) for row in report["evidence"] if row.get("kind") == "tool")
    assert raw_evidence_chars > 500_000, raw_evidence_chars
    assert brain.compactions >= 2, brain.compactions
    # The planner keeps a fixed instruction/tool head, a 20K memo, and only the
    # newest six observations verbatim. The prompt therefore has a fixed ceiling
    # and should not grow with the 1001-step synthetic history.
    from prophet_agent.runtime.goal import KEEP_RECENT, MEMORY_CHARS, OBS_CHARS
    prompt_bound = 66_000 + MEMORY_CHARS + KEEP_RECENT * OBS_CHARS
    assert brain.max_prompt_chars < prompt_bound, (brain.max_prompt_chars, brain.prompt_max_by_phase,
                                                   brain.prompt_max_by_horizon, brain.largest_prompt)
    assert brain.prompt_max_by_horizon["late"] < prompt_bound, brain.prompt_max_by_horizon

    sessions = AgentSessions(store)
    step_rows = store.conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT idem_key) FROM child_agent_events "
        "WHERE mission_id=? AND agent_id='a1' AND kind='step'", (mission_id,)).fetchone()
    assert step_rows[0] > TOTAL_SYNTHETIC_CALLS
    assert step_rows[0] == step_rows[1], "every mirrored child step has one stable transcript key"
    report_rows = store.conn.execute(
        "SELECT COUNT(*) FROM child_agent_events WHERE mission_id=? AND agent_id='a1' AND kind='report'",
        (mission_id,)).fetchone()[0]
    assert report_rows == 1

    model_counts = (brain.decision_calls, brain.write_calls)
    completed_tools = len(executed_keys)
    with store._tx() as c:
        c.execute("UPDATE missions SET lease_until=0 WHERE id=?", (mission_id,))
    store.close()

    reopened = Store(store_path)
    replay = Runtime(reopened, owner="long-horizon-replay").run(mission_id, program)
    assert replay["status"] == "completed", replay.get("error")
    assert (brain.decision_calls, brain.write_calls) == model_counts, "completed ledger steps replay without model calls"
    assert len(executed_keys) == completed_tools, "completed idempotent tool calls are not executed again"
    after_rows = reopened.conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT idem_key) FROM child_agent_events "
        "WHERE mission_id=? AND agent_id='a1' AND kind='step'", (mission_id,)).fetchone()
    assert tuple(after_rows) == tuple(step_rows), "replay does not duplicate child transcript steps"
    reopened.close()
