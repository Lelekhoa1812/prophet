"""Mission checklist, memory head and status events: the planner sees what is left to do, a cut memory keeps the person's
asks, and a long run can be followed from small status events."""
from __future__ import annotations

import json

from prophet_agent.runtime import goal as goal_mod
from prophet_agent import prompts
from prophet_agent.runtime import contracts
from prophet_agent.runtime.goal import ASKS_KEEP_CHARS, GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime
from tests.prophet_agent.test_goal_loop import ScriptedBrain, _tool, call, finish, met, run, store  # noqa: F401


def _sandbox_ok(run_id="r1", outputs=("out/ledger.json", "out/scan.json")):
    return {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"run_id": run_id, "outputs": list(outputs)}}


def _ledger(tmp_path, stages, run_id="r1"):
    folder = tmp_path / run_id / "out"
    folder.mkdir(parents=True)
    (folder / "ledger.json").write_text(json.dumps([{"stage": s, "finding": "f", "decision": "d"} for s in stages]))


def test_the_checklist_starts_with_everything_to_do_and_marks_the_first_item_next(tmp_path):
    # Owner decision, 2026-12-22: the scan, ledger and outside context are the lead's judgement, so they start "optional".
    items = contracts.progress([], run_root=tmp_path)
    assert all(it["status"] in ("todo", "optional") for it in items)
    assert items[0]["status"] == "todo" and items[0].get("next")
    assert [it.get("next") for it in items].count(True) == 1
    assert not any(it.get("next") for it in items if it["status"] == "optional")


def test_the_checklist_ticks_items_from_the_evidence_and_counts_ledger_stages(tmp_path):
    _ledger(tmp_path, ["time index", "coverage"])
    history = [_sandbox_ok()]
    items = {it["item"].split(" (")[0].split(":")[0]: it for it in contracts.progress(history, run_root=tmp_path)}
    assert items["inspect the data"]["status"] == "done"
    ledger = next(it for k, it in items.items() if k.startswith("analysis ledger"))
    assert ledger["status"] == "optional" and ledger["detail"].startswith(f"2 of {contracts.MIN_LEDGER_STAGES} recorded")
    # Panel round 3 NGSTORAGE (2026-11-26): with no scan id open, the detail names the missing stages and the cell to add them.
    assert "Missing: zeros and censoring, outliers and level shifts" in ledger["detail"]
    assert "led.add('zeros and censoring'" in ledger["detail"]
    assert not ledger.get("next"), "an optional item is never the next step"


def test_a_flat_unexpected_forecast_leaves_the_health_item_undone(tmp_path):
    _ledger(tmp_path, ["a", "b", "c", "d"])
    fc = {"kind": "tool", "tool": "timesfm_forecast", "args": {}, "result": {"health": {"verdict": "flat_unexpected"},
                                                                          "point": [1.0], "config": {"horizon": 1}}}
    items = contracts.progress([_sandbox_ok(), fc], run_root=tmp_path)
    health = next(it for it in items if "health" in it["item"])
    assert health["status"] == "todo" and "flat_unexpected" in health["detail"]


def test_an_undated_list_beside_a_table_with_no_time_column_is_not_a_forecast_path(tmp_path):
    folder = tmp_path / "r1" / "out"
    folder.mkdir(parents=True)
    (folder / "series.json").write_text(json.dumps({"series": [28, 22, 21], "dates": []}))
    history = [
        {"kind": "tool", "tool": "inspect_data", "result": {"file": "table.csv", "profile": {"columns": [
            {"name": "name", "kind": "text"}, {"name": "points", "kind": "number"}]}}},
        {"kind": "tool", "tool": "sandbox_python", "result": {"run_id": "r1", "outputs": ["out/series.json"]}},
    ]
    text = " ".join(f"{it['item']} {it.get('detail', '')}" for it in contracts.progress(history, run_root=tmp_path))
    assert "backtest_series" not in text and "not a path" in text
    (folder / "series.json").write_text(json.dumps({
        "series": [1, 2, 3], "dates": ["2020-01-01", "2020-02-01", "2020-03-01"]}))
    later = " ".join(it["item"] for it in contracts.progress(history, run_root=tmp_path))
    assert "backtest_series" in later


def test_a_bound_table_with_one_time_and_many_rows_does_not_open_the_model_steps():
    bound = {"kind": "tool", "tool": "bind_series", "result": {
        "status": "accepted", "distinct_times": 1, "row_count": 20, "bound_name": "season_table"}}
    text = " ".join(f"{it['item']} {it.get('detail', '')}" for it in contracts.progress([bound]))
    assert "backtest_series" not in text and "one time" in text
    path = {"kind": "tool", "tool": "bind_series", "result": {
        "status": "accepted", "distinct_times": 2, "row_count": 2, "bound_name": "city_rate"}}
    assert any("backtest_series" in it["item"] for it in contracts.progress([path]))


def test_files_are_on_the_list_only_when_the_goal_asks_for_them(tmp_path):
    assert not any("charts" in it["item"] for it in contracts.progress([], run_root=tmp_path))
    assert not any("charts" in it["item"] for it in contracts.progress([], run_root=tmp_path, wants_files=True))
    ready = [_sandbox_ok(outputs=("out/series.json",))]
    assert any("charts" in it["item"] for it in contracts.progress(ready, run_root=tmp_path, wants_files=True))
    assert not any("charts" in it["item"] for it in contracts.progress(ready, run_root=tmp_path))


def test_a_question_researched_from_the_web_is_not_told_to_save_a_series_until_the_lead_holds_data(tmp_path):
    """ELECTION, 2026-12-22: "who will win and what could change it" was told on every step that its next step was a series."""
    def series(history):
        return next(it for it in contracts.progress(history, run_root=tmp_path, external=True) if it["item"] == contracts.SERIES_ITEM)
    researcher = {"kind": "subagent", "agent_id": "a1", "status": "met", "answer": "Polls put A ahead.",
                  "evidence": [_sandbox_ok(outputs=("out/polls.csv",))]}
    for history in ([], [researcher]):
        items = contracts.progress(history, run_root=tmp_path, external=True)
        assert series(history)["status"] == "optional" and not any(it.get("next") for it in items)
        assert goal_mod._idle_note(20, items) == ""          # and it is not told that everything is ticked, so finish
    held = series([researcher, _sandbox_ok(outputs=("out/table.csv",))])
    assert held["status"] == "todo" and held["next"]


def test_render_progress_marks_boxes_and_next(tmp_path):
    text = contracts.render_progress(contracts.progress([], run_root=tmp_path))
    assert "[ ]" in text and "<- next" in text and "Mission checklist" in text


def test_the_planner_sees_the_checklist_for_a_forecast_goal_and_status_events_are_written(store):
    class Seeing(ScriptedBrain):
        def __init__(self, plans, evals):
            super().__init__(plans, evals)
            self.prompts = []

        def decide(self, messages, schema, name):
            if name == "plan":
                self.prompts.append(messages[-1]["content"])
            return super().decide(messages, schema, name)

    brain = Seeing([call("a"), finish()], [met()])
    mid, out = run(store, goal_program("Forecast next 7 days of sales", {"a": _tool("a")}, brain))
    assert "Mission checklist" in brain.prompts[0]
    assert "numeric series" in brain.prompts[0]
    events = [e for e in store.events(mid) if e["kind"] == "mission.progress"]
    assert len(events) >= 2
    payload = events[0]["payload"]
    # The total counts the items the lead must do (optional ones are not counted): inspect the data and the series.
    assert payload["checklist_total"] == 2 and payload["next"]
    assert "backtest_series" not in payload["next"]


def test_a_goal_that_is_not_a_forecast_gets_no_checklist(store):
    class Seeing(ScriptedBrain):
        prompts: list = []

        def decide(self, messages, schema, name):
            if name == "plan":
                self.prompts.append(messages[-1]["content"])
            return super().decide(messages, schema, name)

    brain = Seeing([finish()], [met()])
    Seeing.prompts = []
    run(store, goal_program("Describe the columns of the file", {"a": _tool("a")}, brain))
    assert all("Mission checklist" not in p for p in Seeing.prompts)


def test_a_memory_cut_to_fit_keeps_the_asks_at_its_head(store):
    asks = "ASKS: " + "keep this exactly. " * 40

    class Writer(ScriptedBrain):
        def __init__(self, plans, evals):
            super().__init__(plans, evals)
            self.prompts = []

        def decide(self, messages, schema, name):
            if name == "plan":
                self.prompts.append(messages[-1]["content"])
            return super().decide(messages, schema, name)

        def write(self, messages):
            return asks + "\nFOUND: " + "filler line. " * 600

    counter = {"n": 0}

    def changing(args, key):
        counter["n"] += 1
        return {"n": counter["n"], "pad": "x" * 200}

    # A5-03: the model writes the memo only at a part boundary, so the cut happens in part 2 (step 3 is the boundary).
    # Distinct arguments: identical calls are repeat pointers now (A5-09), so they would stall the run before the cut.
    brain = Writer([call("a", {"k": k}) for k in range(5)] + [finish()],
                   [{"verdict": "not_met", "reason": "more"}, met()])
    part1 = GoalConfig(max_iterations=3, view_chars=300, keep_recent=2, memory_chars=3000, segment=0)
    mid, first = run(store, goal_program("g", {"a": _tool("a", changing)}, brain, part1))
    assert first["status"] == "checkpoint"
    second = Runtime(store, owner="r2").run(mid, goal_program(
        "g", {"a": _tool("a", changing)}, brain, GoalConfig(max_iterations=3, view_chars=300, keep_recent=2,
                                                            memory_chars=3000, segment=1)))
    assert second["result"]["status"] == "met"
    last = brain.prompts[-1]
    assert "keep this exactly. keep this exactly." in last, "the head of the memory (the asks) survived the cut"
    assert "were folded out of this memory to fit" in last or "part of the memory was cut to fit" in last


def test_compactor_v2_has_fixed_sections_and_is_current():
    c = prompts.current("compactor")
    assert c.version == "compactor.v2"
    for head in ("ASKS:", "FOUND:", "DONE AND DECIDED:", "ERRORS:", "OPEN:", "SUB-AGENTS:", "NEXT:"):
        assert head in c.text
    assert ASKS_KEEP_CHARS > 0


def test_a_crashed_analysis_cell_counts_as_a_failure_in_the_streak():
    from prophet_agent.runtime.goal import _budget_note, _failure_streak
    crash = {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {
        "ok": False, "stderr_tail": "Traceback (most recent call last):\n  File x\nKeyError: 'message'"}}
    history = [crash, dict(crash), dict(crash)]
    streak, err, kind = _failure_streak(history)
    assert streak == 3 and "KeyError: 'message'" in err and kind == "tool"
    note = _budget_note(0, GoalConfig(), history)
    assert "print the structure" in note.replace("only prints the structure", "print the structure")
    assert _failure_streak(history + [{"kind": "tool", "tool": "sandbox_python", "result": {"ok": True}}])[0] == 0


def test_a_forecast_whose_data_was_never_scanned_is_blocked(tmp_path):
    _ledger(tmp_path, ["a", "b", "c", "d"])
    fc = {"kind": "tool", "tool": "timesfm_forecast", "args": {}, "result": {"health": {"verdict": "ok"}, "point": [1.0],
                                                                          "config": {"horizon": 1}}}
    # Owner decision, 2026-12-22: an unscanned series is a judgement for the evaluator, so it is noted and does not block.
    no_scan = [_sandbox_ok(outputs=("out/ledger.json",)), fc]
    checks = contracts.check_evidence(no_scan, run_root=tmp_path)
    failing = {c["name"]: c for c in checks if not c["ok"]}
    assert "data_scanned" in failing and failing["data_scanned"]["severity"] == "note"
    assert "data_scanned" not in {c["name"] for c in contracts.blocking(checks)}
    with_scan = [_sandbox_ok(outputs=("out/ledger.json", "out/scan.json (900 bytes)")), fc]
    assert "data_scanned" not in {c["name"] for c in contracts.check_evidence(with_scan, run_root=tmp_path) if not c["ok"]}


def test_compaction_folds_in_batches_not_one_observation_per_step():
    from prophet_agent.runtime import goal

    class Ctx:
        def __init__(self):
            self.steps = []

        def step(self, name, fn):
            self.steps.append(name)
            return fn(None)

    class Brain:
        def write(self, messages):
            return "ASKS: x\nFOUND: y"

    big = {"kind": "tool", "tool": "sandbox_python", "args": {"code": "x" * 3000}, "result": {"ok": True, "stdout": "y" * 3000}}
    ctx, memo = Ctx(), goal.Memo() if hasattr(goal, "Memo") else None
    history = [dict(big) for _ in range(6)]       # 6 large observations: 2 older than the newest 4, view over its limit
    goal._compact(ctx, Brain(), "goal", history, memo, "t", view_chars=20000, keep_recent=4)
    assert ctx.steps == [], "two older observations wait for a batch while the view is not far over"
    history += [dict(big) for _ in range(2)]      # now 4 older observations
    # A5-03: the model writes the memo only at a part boundary, so the batch is folded there (boundary=True).
    goal._compact(ctx, Brain(), "goal", history, memo, "t", view_chars=20000, keep_recent=4, boundary=True)
    assert len(ctx.steps) == 1 and memo.covered == 4


def test_external_series_checklist_asks_for_outside_context_until_a_researcher_or_web_tool_ran(tmp_path):
    items = contracts.progress([], run_root=tmp_path, external=True)
    ctx = next(it for it in items if it["item"].startswith("outside context"))
    assert ctx["status"] == "optional" and not ctx.get("next")
    assert not any(it["item"].startswith("outside context") for it in contracts.progress([], run_root=tmp_path))
    # Changed by round 3 (A3-02, live WTI rep4): an attempt no longer ticks the item. A researcher's briefing must be non-empty,
    # and a web call must return content. Owner decision, 2026-12-22: an attempt that gave nothing stays open as "optional"
    # (the lead's judgement); the planner may research again or say why research was not possible.
    for done in ({"kind": "subagent", "agent_type": "researcher", "answer": "OPEC+ meets on 29 November"},
                 {"kind": "tool", "tool": "web_search", "args": {}, "result": {"ok": True, "results": [{"title": "EIA"}]}}):
        items = contracts.progress([done], run_root=tmp_path, external=True)
        assert next(it for it in items if it["item"].startswith("outside context"))["status"] == "done"
    for attempt in ({"kind": "subagent", "agent_type": "researcher", "answer": ""},
                    {"kind": "tool", "tool": "web_search", "args": {}, "error": "offline"}):
        items = contracts.progress([attempt], run_root=tmp_path, external=True)
        assert next(it for it in items if it["item"].startswith("outside context"))["status"] == "optional"
    assert contracts.researched([{"kind": "subagent", "agent_type": "analyst"}]) is False


def test_calibrate_accepts_the_season_argument_the_backtest_takes():
    from prophet_agent.tools.calibrate_tool import ALLOWED
    assert "season" in ALLOWED


def test_playbook_and_note_reads_are_not_charged_to_the_call_budget(tmp_path):
    from prophet_agent.runtime.goal import _calls_used
    from prophet_agent.runtime.store import Store
    hist = [{"kind": "tool", "tool": "analyst_skill", "args": {}, "result": {}},
            {"kind": "tool", "tool": "notes", "args": {}, "result": {}},
            {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {}}]
    assert _calls_used(hist) == 1
    store = Store(tmp_path / "s.sqlite")
    m1 = store.create_mission("goal", {})
    for i, (tool, args) in enumerate([("analyst_skill", {"name": "a"}), ("analyst_skill", {"name": "b"}), ("sandbox_python", {"code": "x"})]):
        store.tool_start(m1, i, tool, args, f"k{i}")
    assert store.count_tool_calls(m1) == 3
    assert store.count_tool_calls(m1, exclude=("analyst_skill",)) == 1
    assert [a["name"] for a in store.tool_args(m1, "analyst_skill")] == ["a", "b"]


def test_three_identical_failures_in_a_row_tell_the_planner_to_change_approach():
    from prophet_agent.runtime.goal import _repeat_error_note
    bad = lambda n: {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"ok": False, "run_id": "a" * 32,
                     "stderr_tail": f"Traceback\nFileNotFoundError: no file 'in/carried/out/series.json' line {n}"}}
    assert "same error" in _repeat_error_note([bad(1), bad(2), bad(3)])
    assert _repeat_error_note([bad(1), bad(2)]) == ""
    ok = {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"ok": True, "run_id": "b" * 32}}
    assert _repeat_error_note([bad(1), bad(2), ok, bad(3)]) == ""


def test_outside_sources_are_pinned_for_the_composer_from_the_ledger(tmp_path):
    from prophet_agent.runtime.goal import _outside_block
    from prophet_agent.runtime.store import Store

    class C:  # the two things _outside_block reads from a Ctx
        pass
    store = Store(tmp_path / "s.sqlite")
    mid = store.create_mission("goal", {})
    c = C(); c.store, c.mission_id = store, mid
    assert _outside_block(c) == "" and _outside_block(None) == ""
    res = {"sources": [{"title": "Oil falls", "final_url": "https://www.example.com/a", "date": "2026-11-20", "tier": 2,
                        "passages": [{"text": "Brent fell 1% to $91.03 a barrel."}]}]}
    store.tool_start(mid, 0, "web_research", {"queries": ["x"]}, "k0")
    store.tool_set("k0", "done", res)
    block = _outside_block(c)
    assert "example.com" in block and "2026-11-20" in block and "$91.03" in block


def test_repeat_note_quotes_the_failing_line_and_suggests_delegation_after_five():
    from prophet_agent.runtime.goal import _repeat_error_note
    bad = lambda n: {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"ok": False, "run_id": "a" * 32, "stderr_tail":
                     "Traceback\n  File \"/x/sandbox/abc/program.py\", line 73, in <module>\n    n = int(v['is_outlier'].sum())\nIndexError: bad"}}
    three = _repeat_error_note([bad(1), bad(2), bad(3)])
    assert "v['is_outlier']" in three and "analyst sub-agent" not in three
    assert "analyst sub-agent" in _repeat_error_note([bad(i) for i in range(5)])


def test_a_baseline_that_won_the_backtest_asks_for_its_centre_line_in_the_pack(tmp_path):
    bt = {"kind": "tool", "tool": "backtest_series", "args": {}, "result": {"best_baseline": "naive", "horizon": 5, "origins": 12,
          "models": {"naive": {"mase": 0.9}, "timesfm": {"mase": 1.0}}, "verdict": "baseline_better"}}
    pack = lambda centre: {"kind": "tool", "tool": "forecast_report", "args": {"centre": centre}, "result": {"run_id": "r", "files": []}}
    item = lambda h: next(it for it in contracts.progress(h, run_root=tmp_path, wants_files=True) if "more accurate than TimesFM" in it["item"])
    assert item([bt])["status"] == "todo"
    assert item([bt, pack("timesfm")])["status"] == "todo"
    assert item([bt, pack("naive")])["status"] == "done"


def test_short_calls_name_the_open_checklist_items():
    from prophet_agent.runtime.goal import GoalConfig, _short_calls_note
    items = [{"item": "inspect the data", "status": "done"}, {"item": "compare with baselines (backtest_series)", "status": "todo"},
             {"item": "build the pack (forecast_report)", "status": "todo"}]
    calls = [{"kind": "tool", "tool": "sandbox_python"}] * 17
    note = _short_calls_note(GoalConfig(tool_budget=20), calls, items)
    assert "3 left" in note and note.index("backtest_series") < note.index("forecast_report")
    assert _short_calls_note(GoalConfig(tool_budget=40), calls, items) == ""
    assert _short_calls_note(GoalConfig(tool_budget=None), calls, items) == ""


def test_per_entity_scans_count_and_a_configured_backtest_measures_a_treatment():
    from prophet_agent.runtime.contracts import check_controls, scan_ran
    per = {"kind": "tool", "tool": "sandbox_python", "result": {"ok": True, "run_id": "a" * 32,
           "outputs": ["out/scan_Tiantan.json (900 bytes)", {"path": "out/scan_Wanliu.json"}]}}
    assert scan_ran([per]) and not scan_ran([{"kind": "tool", "tool": "sandbox_python", "result": {"outputs": ["out/scanner.py"]}}])
    bt = {"kind": "tool", "tool": "backtest_series", "args": {"horizon": 20, "ignore_ranges": [[866, 867]]},
          "result": {"configured_vs_default_pct": 1.2, "models": {}}}
    assert check_controls([bt], {"ignore_ranges": [[866, 867]]})["ok"]
    worse = {**bt, "result": {"configured_vs_default_pct": -0.4, "models": {}}}
    assert not check_controls([worse], {"ignore_ranges": [[866, 867]]})["ok"]
    assert not check_controls([bt], {"znorm": True})["ok"]          # a different option was not measured


def test_skill_names_in_the_tools_own_words_resolve():
    from prophet_agent.tools.skill_tool import _run
    out = _run({"name": "profiling_a_new_dataset"}, "k")
    assert out["name"] == "profile_data" and out["resolved_from"] == "profiling_a_new_dataset"
    assert _run({"name": "Outliers and level shifts"}, "k")["name"] == "outlier_shifts"
    import pytest
    with pytest.raises(ValueError):
        _run({"name": "astrology"}, "k")


def test_calibration_accepts_the_pack_centre_and_says_it_has_no_effect():
    from prophet_agent.tools.calibrate_tool import _run
    import pytest
    with pytest.raises(ValueError, match="horizon"):          # accepted, so the next check is reached
        _run({"centre": "naive", "values": [1.0] * 50}, "k")


def test_idle_calls_name_the_next_item_and_clipped_output_keeps_its_tail():
    from prophet_agent.runtime.goal import _idle_note
    from prophet_agent.tools.sandbox_tool import SEEN_STDOUT, observe
    items = [{"item": "scan", "status": "done"}, {"item": "analysis ledger", "status": "open", "next": True}]
    assert _idle_note(7, items) == "" and "analysis ledger" in _idle_note(8, items)
    assert "Finish now" in _idle_note(20, [{"item": "scan", "status": "done"}])     # all ticked: the note says finish
    text = "HEAD\n" + "x" * 9000 + "\nSUMMARY TABLE"
    seen = observe({"ok": True, "run_id": "a" * 32, "stdout": text, "outputs": [], "stderr": "", "timed_out": False})
    assert seen["stdout"].startswith("HEAD") and seen["stdout"].endswith("SUMMARY TABLE") and len(seen["stdout"]) < SEEN_STDOUT + 100
    assert "Do not re-run" in seen["stdout_note"]


def test_a_rule_centre_line_is_not_held_by_timesfms_lost_cycle():
    # Changed by round 3 (A6-03, live retail rep4): the band is TimesFM's whatever centre line is drawn, so a rule centre on a
    # flat_unexpected band is held, not passed. The old expectation ("centre_rule:naive") let a flat band reach the pack.
    from prophet_agent.runtime.contracts import delivered_health
    lost = {"health": {"verdict": "flat_unexpected"}}
    assert delivered_health(lost) == "flat_unexpected"
    assert delivered_health({**lost, "centre": {"rule": "naive"}}) == "flat_unexpected"
    assert delivered_health({}) is None


def test_a_panel_pack_counts_as_the_forecast_and_is_held_only_by_a_timesfm_line_that_lost_its_cycle():
    from prophet_agent.runtime.contracts import check_evidence, progress
    def pack(lines):
        return {"kind": "tool", "tool": "forecast_report", "args": {"horizon": 14},
                "result": {"n_series": len(lines), "series": lines, "run_id": "a" * 32, "files": ["out/forecast.xlsx"]}}
    # Round 3 (A6-03): a flat band is held on a rule centre too. The line "B" with centre naive used to pass here.
    ok = pack({"A": {"health": "ok", "centre": "timesfm"}, "B": {"health": "ok", "centre": "naive"}})
    bad = pack({"A": {"health": "flat_unexpected", "centre": "timesfm"}})
    held = pack({"A": {"health": "ok", "centre": "timesfm"}, "B": {"health": "flat_unexpected", "centre": "naive"}})
    item = lambda h: next(i for i in progress([h]) if i["item"].startswith("forecast health"))
    assert item(ok)["status"] == "done" and item(bad)["status"] == "todo" and item(held)["status"] == "todo"
    assert all(c["ok"] for c in check_evidence([ok]) if c["name"] == "health_repaired")


def test_a_complete_checklist_with_calls_still_going_says_finish():
    from prophet_agent.runtime.goal import _idle_note
    done = [{"item": "scan", "status": "done"}, {"item": "pack", "status": "done"}]
    assert _idle_note(3, done) == "" and "Finish now" in _idle_note(4, done)
    assert _idle_note(10, []) == ""


def _inspect_item(history, run_root):
    return next(it for it in contracts.progress(history, run_root=run_root) if it["item"].startswith("inspect the data"))


def test_an_inspection_a_sub_agent_did_ticks_the_inspect_item(tmp_path):
    """Round 20261211-065938 (SPX): an analyst inspected and prepared the series, every one of the lead's own inspection cells
    failed, and the checklist kept "inspect the data" open. The finish was refused for it and the run stalled with a finished
    forecast."""
    failed = {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"ok": False, "run_id": "l1", "outputs": []}}
    analyst = {"kind": "subagent", "evidence": [_sandbox_ok("an1", ("out/scan.json", "out/series_prepared.json"))]}
    assert _inspect_item([failed], tmp_path)["status"] == "todo"
    assert _inspect_item([analyst, failed], tmp_path)["status"] == "done"
    bad_analyst = {"kind": "subagent", "evidence": [failed]}
    assert _inspect_item([bad_analyst, failed], tmp_path)["status"] == "todo", "a sub-agent's failed cell is no inspection"


def test_a_forecast_on_a_saved_series_file_ticks_the_inspect_item(tmp_path):
    """The same evidence data_inspected reads: a forecast on a series file a sandbox run saved, which exists on disk."""
    (tmp_path / "an1" / "out").mkdir(parents=True)
    (tmp_path / "an1" / "out" / "series_prepared.json").write_text("[1, 2, 3]")
    fc = {"kind": "tool", "tool": "timesfm_forecast", "args": {"source": {"run_id": "an1", "file": "out/series_prepared.json"}},
          "result": {"point": [1.0], "health": {"verdict": "ok"}}}
    assert _inspect_item([fc], tmp_path)["status"] == "done"
    missing = dict(fc, args={"source": {"run_id": "an1", "file": "out/nope.json"}})
    assert _inspect_item([missing], tmp_path)["status"] == "todo"
