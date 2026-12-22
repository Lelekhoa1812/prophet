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


def test_partial_report_names_the_data_files_that_were_downloaded():
    """Mission HOUSING (2026-12-22): a researcher that had downloaded two statistics files was said to have read no source."""
    got = {"kind": "tool", "tool": "download_open_data", "args": {}, "result": {
        "dataset_id": "c5b7", "name": "abs_sdmx_NIM.csv", "source": "abs_sdmx", "row_count": 61}}
    text = partial_report([got], "it ran out of steps")
    assert "abs_sdmx_NIM.csv from abs_sdmx" in text and "read no source" not in text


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


def _run(store, plans, evals, steps=12, done_when=()):
    tools = {"web_research": Tool("web_research", lambda args, key: _research_result(), idempotent=True)}
    brain = Queue(plans, evals)
    seen = {}

    def program(ctx):
        cfg = GoalConfig(max_iterations=steps, tool_budget=20)
        spec = {"agent_type": "researcher", "task": "Read the latest policy decision."}
        if done_when:
            spec["done_when"] = list(done_when)
        seen["obs"] = _one_agent(ctx, brain, spec, 1, tools, cfg, "", [])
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


def test_a_sub_agent_whose_finish_is_judged_short_twice_hands_back_what_it_found(store):
    # Round 20261201-122033 (EPL): lanes finished, were judged short, finished again and ran out of steps with no report.
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    finish = {"action": "finish", "rationale": "done"}
    # Mission 16: the refusal names a call still to make, so the two-refusal rule applies.
    short = {"verdict": "not_met", "answer": "", "reason": "the November minutes were not read",
             "untried_step": {"tool": "web_fetch", "what": "rba.gov.au November 2026 minutes"}}
    obs, brain = _run(store, [call, finish, dict(finish), dict(finish)], [short, dict(short), dict(short)])
    assert obs["status"] == "partial" and brain.asked.count("plan") == 3, brain.asked
    refusal = [h for h in obs["evidence"] if h.get("kind") == "evaluation"][0]["missing"]
    assert "The step still to try: web_fetch: rba.gov.au November 2026 minutes." in refusal
    assert obs["answer"].startswith("PARTIAL REPORT:") and "judged short of the brief twice" in obs["answer"]
    assert "the November minutes were not read" in obs["answer"] and "S1 (2026-11-05)" in obs["answer"]
    assert "write" not in brain.asked


def test_what_a_sub_agent_wrote_down_survives_a_blank_last_assessment(store):
    """Mission HOUSING (2026-12-22): the state's migration figures were in one assessment, the next was blank, and the lead got none."""
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    finish = {"action": "finish", "rationale": "done"}
    todo = {"untried_step": {"tool": "web_fetch", "what": "the visa report"}}
    first = {"verdict": "not_met", "answer": "S1 states the decision.", "findings": ["decision read"], "figures": [], "reason": "visas missing", **todo}
    blank = {"verdict": "not_met", "answer": "", "findings": [], "figures": [], "reason": "visas still missing", **todo}
    obs, _ = _run(store, [call, finish, dict(finish), dict(finish)], [first, blank, dict(blank)])
    assert obs["status"] == "partial" and obs["findings"] == ["decision read"]
    assert "Draft findings:\nS1 states the decision." in obs["answer"]


def test_a_partial_report_gives_its_findings_before_what_is_missing():
    """The lead sees the first part of a long report. BTC, 2026-12-22: more than half of that part was the list of gaps."""
    text = goal.partial_report([], "its budget ran out", assessment="No ETF table.", draft="Hash rate fell 4%.")
    assert text.startswith("PARTIAL REPORT:") and text.index("Hash rate fell 4%.") < text.index("No ETF table.")


def test_a_sub_agent_finish_is_judged_without_the_lead_forecast_write_up(store, monkeypatch):
    # Round 20261201-122033: a lane's pre-written finish came out as the lead's forecast and was judged against its brief.
    monkeypatch.setattr(goal, "_stored_health_verdict", lambda history: "ok")     # the lead's forecast sits in the seed
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    met = {"verdict": "met", "answer": "S1 states the decision.", "reason": "done", "findings": ["decision read"], "figures": []}
    obs, brain = _run(store, [call, {"action": "finish", "rationale": "done"}], [met])
    assert obs["status"] == "met"
    assert brain.asked.index("eval") < brain.asked.index("write"), brain.asked      # judged first, written after


def _short_researcher(monkeypatch, steps=4):
    import dataclasses
    from prophet_agent.runtime import agents
    monkeypatch.setitem(agents.TYPES, "researcher", dataclasses.replace(agents.TYPES["researcher"], steps=steps))


def test_a_sub_agent_still_finding_things_at_its_step_limit_gets_one_more_part(store, monkeypatch):
    _short_researcher(monkeypatch)
    # Claude Code resumes a sub-agent with its own transcript; a Prophet sub-agent that ran out of steps while its calls still
    # found things continues its own loop once, with its history kept.
    calls = [{"action": "call_tool", "tool": "web_research", "args": {**ARGS, "queries": [f"q{k}"]}, "rationale": "search"}
             for k in range(5)]
    finish = {"action": "finish", "rationale": "done"}
    short = {"verdict": "not_met", "answer": "", "reason": "more to find"}
    met = {"verdict": "met", "answer": "S1 states the decision.", "reason": "done", "findings": ["read"], "figures": []}
    obs, brain = _run(store, calls[:4] + [calls[4], finish], [short, met], steps=4)
    assert obs["status"] == "met", (obs["status"], obs.get("reason"))
    marks = [h for h in obs["evidence"] if h.get("kind") == "continued"]
    assert marks and marks[0]["note"] == goal.SUB_CONTINUE_NOTE


def test_a_sub_agent_that_found_nothing_is_not_continued(store, monkeypatch):
    _short_researcher(monkeypatch)
    monkeypatch.setattr(goal, "SUB_PROGRESS_CALLS", 99)
    calls = [{"action": "call_tool", "tool": "web_research", "args": {**ARGS, "queries": [f"q{k}"]}, "rationale": "search"}
             for k in range(4)]
    short = {"verdict": "not_met", "answer": "", "reason": "more to find"}
    obs, brain = _run(store, calls, [short], steps=4)
    assert obs["status"] == "partial" and "no written answer" in obs["reason"]       # its calls found sources
    assert not any(h.get("kind") == "continued" for h in obs["evidence"])
    assert obs["answer"].startswith("PARTIAL REPORT:")


def test_driver_map_reads_a_domain_written_with_a_space_and_explains_probabilities_over_one():
    # Round 20261201-135440 (GOLD): "precious metal" was refused, then the record was refused twice with the same message.
    from prophet_agent.tools import fundamentals_tool as ft
    out = ft._driver_map({"action": "plan", "domain": "precious metal", "target": "Gold price, monthly, 12 months"}, "k")
    assert out["domain"] == "precious_metal"
    with pytest.raises(ValueError, match=r"add to 1\.21 .*Fed hikes 0\.7.*branches of one future"):
        ft._scenario_notes([{"name": "Fed hikes", "probability": 0.7, "impact": "-$50/oz"},
                            {"name": "Fed holds", "probability": 0.25, "impact": "+$100/oz"},
                            {"name": "US recession", "probability": 0.11, "impact": "+$300/oz"},
                            {"name": "Escalation", "probability": 0.15, "impact": "+$200/oz"}])


def test_a_scenario_citing_a_sub_agent_by_id_traces_to_its_own_calls():
    # Round 20261201-135440 (AURATE): "sub-agent a10 (EIA STEO: Brent $86 2027)" was held untraced.
    from prophet_agent.runtime import prediction_quality as pq
    own = {"kind": "tool", "tool": "web_research", "args": {"queries": ["eia steo"]}, "result": {"sources": [{"id": "S51"}]}}
    seeded = {**own, "seeded": True, "args": {"queries": ["lead"]}}
    history = [{"kind": "subagent", "agent_id": "a10", "evidence": [seeded, own]}]
    cited = pq._cited_calls("sub-agent a10 (EIA STEO: Brent $86 2027) + sub-agent a11 (sentiment)", history)
    assert cited == [own]
    assert pq._cited_calls("researcher a7 step 27", [{"kind": "subagent", "agent_id": "a10", "evidence": [own]}]) == []


# Round 20261201-170403 (GOLD): two answer checks misread descriptions as claims.
def test_a_level_shift_finding_that_mentions_volatility_is_not_an_invented_category():
    from prophet_agent.runtime import contracts
    findings = [{"id": "changepoints.level_shift"}, {"id": "outliers.share"}]
    ok = ("- **Level shifts (changepoints.level_shift, major):** Four structural breaks detected at 1979-05-01 and 2009-11-01 "
          "where the series steps up and volatility changes.")
    assert contracts._invented_categories(ok, findings) is None
    assert contracts._invented_categories("- Scan findings: 2 outliers, 1 volatility change.", findings)[0] == "volatility change"


def test_a_fund_flow_date_in_a_driver_row_is_not_the_end_of_the_target_series():
    from prophet_agent.runtime import contracts
    hist = [{"kind": "tool", "tool": "forecast_report", "args": {"horizon": 12},
             "result": {"forecast": {"last_observed": {"date": "2026-10-01", "value": 4100.0}}}}]
    row = "| Investment flows | Researched. GLD outflow 20.4t week to 2026-11-20 (largest since June); CFTC gold rows not parsed. |"
    bad = "The series data run to 2026-11-20 and the last close was recorded then."
    names = lambda a: {c["name"] for c in contracts.check_answer(a, hist) if not c["ok"]}
    assert "answer_data_end" not in names(row)
    assert "answer_data_end" in names(bad)


def test_a_lane_that_only_repeats_is_turned_back_after_a_run_of_repeats_and_ends_partial(store):
    # Round 20261205-080945, AURATE a2 sent the same web_fetch six times. Mission 16: one answered repeat is not a stall (it
    # carries the earlier result and costs no call); SUB_REPEAT_RUN repeats with no progress between them bring the pivot, and
    # once the pivots without progress are spent the lane hands back a partial report.
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    verdict = {"verdict": "not_met", "answer": "", "reason": "the minutes were not found"}
    obs, _ = _run(store, [dict(call) for _ in range(11)], [verdict])
    ev = obs["evidence"]
    first = next(i for i, h in enumerate(ev) if h.get("kind") == "pivot")
    refused = [h for h in ev[:first] if h.get("repeat_of") is not None]
    assert len(refused) == goal.SUB_REPEAT_RUN, [(h.get("kind"), h.get("repeat_of")) for h in ev[:first]]
    assert sum(1 for h in ev if h.get("kind") == "tool" and h.get("repeat_of") is None and "error" not in h) == 1
    assert sum(1 for h in ev if h.get("kind") == "pivot") == goal.MAX_SUB_PIVOTS
    assert obs["status"] == "partial", obs["status"]


def test_mission16_a_pivot_withdraws_no_tool(store):
    # Batch 97 withdrew the re-sent tool at the pivot; the lane survey found 36 of 40 repeat-stopped lanes re-sent it anyway
    # (71 unknown-tool errors). The tool stays offered, and no unknown-tool error follows the pivot.
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    verdict = {"verdict": "not_met", "answer": "", "reason": "the minutes were not found"}
    obs, _ = _run(store, [dict(call) for _ in range(11)], [verdict])
    ev = obs["evidence"]
    assert not any(h.get("kind") == "withdrawn" for h in ev)
    assert not any("unknown tool" in str(h.get("error", "")) for h in ev)


def test_mission16_a_refusal_naming_no_step_is_met_with_limits_on_the_second_finish(store):
    # Lane survey: 22 of 23 twice-refused lanes were refused for data that is not published; they came back partial.
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    finish = {"action": "finish", "rationale": "done"}
    short = {"verdict": "not_met", "answer": "S1 states the decision.", "reason": "November labour force data is not yet released",
             "findings": ["decision read"]}
    obs, brain = _run(store, [call, finish, dict(finish)], [short, dict(short)])
    assert obs["status"] == "met" and obs["limits"] == "November labour force data is not yet released"
    assert brain.asked.count("plan") == 3, brain.asked


def test_mission16_a_refusal_naming_a_call_already_made_is_met_at_once(store):
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    what = str(ARGS["queries"][0])
    short = {"verdict": "not_met", "answer": "S1 states the decision.", "reason": "search again",
             "untried_step": {"tool": "web_research", "what": what}, "findings": []}
    obs, brain = _run(store, [call, {"action": "finish", "rationale": "done"}], [short])
    assert obs["status"] == "met" and obs["limits"] == "search again"


def test_mission16_a_repeat_carries_the_start_of_the_earlier_result():
    earlier = {"kind": "tool", "tool": "web_research", "args": ARGS, "result": {"events": ["x" * (goal.REPEAT_EXCERPT + 2000)]}}
    obs = goal._repeat_obs("web_research", ARGS, [earlier], 1)
    assert obs["earlier_result"].startswith('{"events"') and obs["earlier_result"].endswith("[read_observation pages the rest]")
    assert len(obs["earlier_result"]) <= goal.REPEAT_EXCERPT + 40


def test_mission16_pivots_are_counted_since_the_last_progress():
    ok = {"kind": "tool", "tool": "web_research", "args": ARGS, "result": {"events": []}}
    rep = {"kind": "tool", "tool": "web_research", "args": ARGS, "repeat_of": 1, "result": {"events": []}}
    history = [ok, rep, {"kind": "pivot"}, rep, {"kind": "pivot"}]
    assert goal._repeats_since_progress(history) == 2
    assert not goal._pivot(list(history), "stall", limit=2, since_progress=True)
    history.append(dict(ok, args={"queries": ["new wording"]}))            # a new successful call earns the allowance back
    assert goal._repeats_since_progress(history) == 0
    assert goal._pivot(history, "stall", limit=2, since_progress=True)
    assert not goal._pivot([{"kind": "pivot"}, {"kind": "pivot"}], "stall", limit=2)   # the lead's count is unchanged


def test_mission16_a_lane_repeating_with_progress_between_is_not_stopped_and_nothing_is_withdrawn(store):
    q = lambda k: {"action": "call_tool", "tool": "web_research", "args": {**ARGS, "queries": [f"q{k}"]}, "rationale": "s"}
    plans = [q(0), q(0), q(1), q(1), q(2), q(2), q(3), {"action": "finish", "rationale": "done"}]
    met = {"verdict": "met", "answer": "S1 states the decision.", "reason": "done", "findings": ["read"], "figures": []}
    obs, brain = _run(store, plans, [met])
    assert obs["status"] == "met", (obs["status"], obs.get("reason"))
    assert not [h for h in obs["evidence"] if h.get("kind") in ("withdrawn", "pivot")]
    assert sum(1 for h in obs["evidence"] if h.get("repeat_of")) == 3


def test_a_lane_stopped_for_repeating_resumes_once_with_its_dead_ends_named(store):
    """Panel rounds 20261206-194609 and -214221: 19 of 73 lanes ended partial on repeats; the pivots did not change what the
    model sent. A lane with its own progress gets one more part with the dead ends listed, and may then finish."""
    n = {"k": 0}

    def search(args, key):
        n["k"] += 1
        r = _research_result(2)
        r["sources"][0]["title"] = f"Policy page {n['k']}"          # each call reads a different page, so none is a repeat
        return r

    tools = {"web_research": Tool("web_research", search, idempotent=True),
             "web_fetch": Tool("web_fetch", lambda args, key: (_ for _ in ()).throw(ValueError("HTTP 404")), idempotent=True)}
    distinct = [{"action": "call_tool", "tool": "web_research", "args": {**ARGS, "queries": [f"decision {k}"]},
                 "rationale": "search"} for k in range(4)]
    dead = {"action": "call_tool", "tool": "web_fetch", "args": {"url": "https://bank.example/guessed", "queries": ["x"]},
            "rationale": "read the page"}
    finish = {"action": "finish", "rationale": "found what exists"}
    verdict = {"verdict": "not_met", "answer": "", "reason": "the minutes were not found"}
    met = {"verdict": "met", "answer": "S1 states the decision.", "reason": "done", "findings": ["decision read"], "figures": []}
    brain = Queue(distinct + [dict(dead) for _ in range(8)] + [finish], [verdict, met])

    def program(ctx):
        seen["obs"] = _one_agent(ctx, brain, {"agent_type": "researcher", "task": "Read the latest policy decision."}, 1, tools,
                                 GoalConfig(max_iterations=12, tool_budget=40), "", [])
        return {"status": "done"}

    seen: dict = {}
    mid = store.create_mission("policy research", {"max_tool_calls": 40, "max_seconds": 900})
    Runtime(store, owner="p1").run(mid, program)
    obs = seen["obs"]
    cont = [h for h in obs["evidence"] if h.get("kind") == "continued" and h.get("note")]
    assert len(cont) == 1 and cont[0]["note"].startswith(goal.SUB_STALL_NOTE), cont
    assert "Dead ends:" in cont[0]["note"] and "https://bank.example/guessed" in cont[0]["note"], cont[0]["note"]
    assert obs["status"] == "met", (obs["status"], obs.get("reason"))
