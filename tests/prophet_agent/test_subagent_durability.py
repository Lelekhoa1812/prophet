"""Sub-agents see what their calls found, are turned back from a repeat before they are stopped, and always hand back a report.

Audit of rounds 20261201-100524 and -105237: of 67 sub-agents, 14 met their brief, 31 were stopped as stalled after sending the
same call again (the clipped observation had lost the sources and the tool's name), and five handed back no report.
Synthetic results only.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime import goal
from prophet_agent.runtime.goal import GoalConfig, _one_agent, partial_report
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

ARGS = {"queries": ["fomc statement november"], "family": "rates"}


def _research_result(n_events: int = 60) -> dict:
    return {"dropped_queries": [], "duplicate_sources": 0,
            "events": [{"date": f"2003-01-{(k % 28) + 1:02d}", "event": "an old dated sentence from a release page " * 2,
                        "source_id": "S1"} for k in range(n_events)],
            "failed": [{"origin": "search", "url": "https://example.org/blocked", "why": "interstitial bot_check"}],
            "metrics": {"new_sources": 2, "tier1_sources": 1},
            "new_sources": 2,
            "sources": [{"id": "S1", "date": "2026-11-05", "title": "Policy decision November", "url": "https://bank.example/decision",
                         "passages": [{"text": "x" * 400}], "sha256": "ab" * 32},
                        {"id": "S2", "date": None, "title": "Meeting calendar", "url": "https://bank.example/calendar",
                         "passages": [], "sha256": "cd" * 32}]}


def test_a_clipped_research_observation_keeps_its_tool_name_and_sources():
    obs = {"kind": "tool", "tool": "web_research", "args": ARGS, "result": _research_result(), "step": 13}
    shown = goal._clip(goal._view(obs), 13)
    assert shown.startswith("[web_research] "), shown[:80]
    head = shown[:goal.OBS_CHARS]
    assert "sources_read" in head and "S1 (2026-11-05) Policy decision November [bank.example]" in head, head
    assert "S2 (undated) Meeting calendar" in head
    assert "https://example.org/blocked" in head        # the page it could not read is shown too


def test_a_digest_is_cut_to_its_limit():
    res = _research_result()
    res["sources"] = [{"id": f"S{k}", "date": "2026-11-01", "title": "t" * 90, "url": f"https://site{k}.example/p"}
                      for k in range(40)]
    out = goal._research_delivered(res)
    assert len(goal.canonical(out)) <= goal.DELIVERED_CHARS
    assert out["sources_more"] == 30


def test_a_backtest_verdict_is_shown_before_the_clip():
    obs = {"kind": "tool", "tool": "backtest_series", "args": {"horizon": 12},
           "result": {"best_baseline": "seasonal_naive", "combination": {"detail": "y" * 6000}, "reading": "TimesFM loses",
                      "wins_out_of": "3 of 12"}}
    head = goal._clip(goal._view(obs), 4)[:goal.OBS_CHARS]
    assert '"best_baseline":"seasonal_naive"' in head and "TimesFM loses" in head, head[:400]


def test_partial_report_lists_only_the_sub_agents_own_sources():
    seeded = {"kind": "tool", "tool": "web_research", "seeded": True, "args": {},
              "result": {"sources": [{"id": "S9", "title": "lead page", "url": "https://lead.example"}]}}
    own = {"kind": "tool", "tool": "web_research", "args": ARGS, "result": _research_result(2)}
    repeat = {"kind": "tool", "tool": "web_research", "args": ARGS, "note": "this call was already made at step 2; ...",
              "result": _research_result(2)}
    text = partial_report([seeded, own, repeat], "it ran out of steps", "the November minutes were not read")
    assert text.startswith("PARTIAL REPORT:") and "ran out of steps" in text
    assert "S1 (2026-11-05) Policy decision November https://bank.example/decision" in text
    assert "S9" not in text and text.count("S1 (") == 1
    assert "https://example.org/blocked" in text and "the November minutes were not read" in text


def test_partial_report_says_when_nothing_was_called():
    assert "made no tool call of its own" in partial_report([], "it ended without writing a report")


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "subagent_durability.sqlite")
    yield s
    s.close()


class Queue:
    def __init__(self, plans, evals):
        self.plans, self.evals = list(plans), list(evals)
        self.asked: list[str] = []

    def decide(self, messages, schema, name):
        self.asked.append(name)
        queue = self.plans if name == "plan" else self.evals
        if not queue:
            raise AssertionError(f"the brain was asked for {name} but no decision is scripted")
        return queue.pop(0)

    def write(self, messages):          # the answer writer: a sub-agent's stalled report must not come from it
        self.asked.append("write")
        return "S1 states the decision."


def _run(store, plans, evals, steps=12):
    tools = {"web_research": Tool("web_research", lambda args, key: _research_result(), idempotent=True)}
    brain = Queue(plans, evals)
    seen = {}

    def program(ctx):
        cfg = GoalConfig(max_iterations=steps, tool_budget=20)
        seen["obs"] = _one_agent(ctx, brain, {"agent_type": "researcher", "task": "Read the latest policy decision."}, 1,
                                 tools, cfg, "", [])
        return {"status": "done"}

    mid = store.create_mission("policy research", {"max_tool_calls": 20, "max_seconds": 900})
    Runtime(store, owner="p1").run(mid, program)
    return seen["obs"], brain


def test_a_repeating_sub_agent_is_turned_back_twice_then_reports_what_it_read(store):
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    verdict = {"verdict": "not_met", "answer": "", "reason": "the minutes were not found"}
    obs, brain = _run(store, [dict(call) for _ in range(11)], [verdict])
    pivots = [h for h in obs["evidence"] if h.get("kind") == "pivot"]
    assert len(pivots) == goal.MAX_SUB_PIVOTS and pivots[0]["note"] == goal.SUB_PIVOT_NOTE
    assert obs["status"] == "partial", obs["status"]
    assert obs["answer"].startswith("PARTIAL REPORT:") and "S1 (2026-11-05)" in obs["answer"], obs["answer"][:300]
    assert "the minutes were not found" in obs["answer"]
    assert "write" not in brain.asked        # the lead's answer writer turned a stalled SPX lane into a forecast


def test_a_sub_agent_that_changes_course_after_the_pivot_finishes_normally(store):
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    other = {"action": "call_tool", "tool": "web_research", "args": {**ARGS, "queries": ["fomc minutes"]}, "rationale": "new"}
    finish = {"action": "finish", "rationale": "found it"}
    met = {"verdict": "met", "answer": "S1 states the decision.", "reason": "done", "findings": ["decision read"], "figures": []}
    obs, _ = _run(store, [call, dict(call), dict(call), other, finish], [met])
    assert obs["status"] == "met", obs.get("reason")
    assert any(h.get("kind") == "pivot" for h in obs["evidence"])


def test_a_call_of_another_tool_after_a_run_of_failing_cells_is_not_a_stall():
    # Round 20261201-105237 (AURATE): after three failing cells, backtest_series, driver_scan and forecast_report were each
    # judged a stall, because the newest cells were still the near-duplicate run.
    cell = lambda k: {"kind": "tool", "tool": "sandbox_python", "step": k, "args": {"code": "print(len(plateau))"},
                      "result": {"ok": False, "stderr_tail": "NameError: name 'plateau' is not defined"}}
    history = [cell(1), cell(2), cell(3)]
    assert goal._stalled(history, 3)
    history.append({"kind": "tool", "tool": "backtest_series", "step": 4, "args": {"horizon": 12}, "result": {"ok": True}})
    assert not goal._stalled(history, 3)


def test_a_mission_file_named_with_its_sandbox_folder_is_that_file(tmp_path):
    # Round 20261201-113319 (EPL): "in/epl-2026-GMTStandardTime.csv" was refused three times and the mission stalled.
    from prophet_agent.tools import sports_tool
    f = tmp_path / "epl.csv"
    f.write_text("Round Number,Home Team\n1,Arsenal\n", encoding="utf-8")
    datasets = {"epl-2026-GMTStandardTime.csv": f}
    text, name = sports_tool._named_text("in/epl-2026-GMTStandardTime.csv", datasets, "fixtures")
    assert name == "epl-2026-GMTStandardTime.csv" and "Arsenal" in text
    with pytest.raises(ValueError):
        sports_tool._named_text("in/other.csv", datasets, "fixtures")
