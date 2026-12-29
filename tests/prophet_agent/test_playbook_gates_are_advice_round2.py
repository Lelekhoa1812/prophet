"""Round 2 of the process-text softening (owner, 2026-12-30): order-style gates become offers, fact checks stay.

Each case reads a real produced string (a check's detail, a brief, a constant, a tool description) and asserts two things:
the fact part is still there, and the order phrase is gone. Nothing here copies the text it tests.
"""
import importlib
import json

import pytest

from prophet_agent.runtime import a2a, agents, contracts, goal

# the tools package re-exports some tool factories under the module names, so import the modules explicitly
dst = importlib.import_module("prophet_agent.tools.driver_scan_tool")
lb = importlib.import_module("prophet_agent.tools.league_backtest_tool")
od = importlib.import_module("prophet_agent.tools.opendata_tools")
rt = importlib.import_module("prophet_agent.tools.research_tools")
sbx = importlib.import_module("prophet_agent.tools.sandbox_tool")
stt = importlib.import_module("prophet_agent.tools.source_table_tools")

LEDGER_RUN, SCAN_RUN = "a" * 32, "b" * 32
TOOLS = {"web_research": object(), "sandbox_python": object()}
FLAT = {"kind": "tool", "tool": "inspect_data", "args": {}, "result": {"file": "wti.csv", "profile": {"columns": [
    {"kind": "time", "name": "date", "duplicate_timestamps": 0}, {"kind": "number", "name": "price"}]}}}
OFFICIAL = {"kind": "tool", "tool": "official_series", "args": {"series": "sp500_monthly_long"},
            "result": {"series": "S&P 500 composite price", "grain": "monthly",
                       "source": {"file": "out/series_official.json", "name": "sp500_monthly_long", "run_id": "b820"},
                       "span": "1871-01-01 to 2026-12-01 (1872 months)"}}
DOWNLOAD = {"kind": "tool", "tool": "download_open_data", "args": {"source": "fred", "id": "SP500"},
            "result": {"row_count": 2608, "sandbox_file": "in/fred_2.csv"}}
RESAMPLE = {"kind": "tool", "tool": "sandbox_python",
            "args": {"code": "m = df.set_index('d').resample('ME')['SP500'].mean()\npl.save_series(m, path='out/m.json')"},
            "result": {"ok": False, "returncode": 1, "run_id": "e1de", "outputs": [{"path": "out/m.json"}]}}


def _forecast(points: int) -> dict:
    return {"kind": "tool", "tool": "timesfm_forecast", "args": {},
            "result": {"config": {"history_points": points}, "point": [1.0]}}


def _scan_hist(tmp_path, ledger):
    for rid, name, body in ((SCAN_RUN, "scan.json", {"findings": [
            {"id": "changepoints.level_shift", "severity": "major", "scope": s} for s in ("Dongsi", "Tiantan")]
            + [{"id": "values.spikes", "severity": "minor", "scope": "Dongsi"}], "summary": {}}),
            (LEDGER_RUN, "ledger.json", ledger)):
        (tmp_path / rid / "out").mkdir(parents=True)
        (tmp_path / rid / "out" / name).write_text(json.dumps(body))
    return [{"kind": "tool", "tool": "sandbox_python", "result": {"run_id": SCAN_RUN, "outputs": ["out/scan.json (10 bytes)"]}},
            {"kind": "tool", "tool": "sandbox_python", "result": {"run_id": LEDGER_RUN, "outputs": ["out/ledger.json (10 bytes)"]}}]


def _sandbox_result(**kw):
    base = {"ok": True, "run_id": "r", "stdout": "", "stderr": "", "timed_out": False, "outputs": []}
    base.update(kw)
    return base


# --- contracts: scan decisions, the decide recipe, the scan, the ledger, the signal search, the shorter paste -----------

def test_decide_recipe_offers_one_cell_as_the_usual_route(tmp_path):
    d = contracts.check_scan_decisions(_scan_hist(tmp_path, []), tmp_path)["detail"]
    assert "Write no code that reads the scan file" not in d
    assert "The usual route is one cell" in d
    # the facts stay: which findings lack decisions, their ids, what decide reads, and one call per finding id
    assert "led.decide('changepoints.level_shift'" in d and "# 2 series: Dongsi, Tiantan" in d
    assert "led.decide reads the stage and the finding text from the saved scan" in d
    assert "one call covers every series it names" in d and "led.save()" in d
    assert "values.spikes" not in d


def test_scan_decision_record_is_the_usual_way_not_an_order(tmp_path):
    d = contracts.check_scan_decisions(_scan_hist(tmp_path, []), tmp_path)["detail"]
    assert "record each one with ps.Ledger().add" not in d
    assert "the usual way to record each one is ps.Ledger().add(stage, finding, decision)" in d
    assert "with the finding id in the text" in d


def test_scan_never_saved_offers_the_scan_call_as_the_usual_route(tmp_path):
    d = contracts.check_scan([], tmp_path)["detail"]
    assert "run `import prophet_scan as sc" not in d
    assert "the usual route is `import prophet_scan as sc; r = sc.scan(df, time_col, value_col); sc.write_scan(r)`" in d
    assert "the dataset scan was never saved" in d
    assert "blocker and major findings" in d and "a ledger decision" in d


def test_ledger_stages_keep_the_count_and_offer_the_save(tmp_path):
    d = contracts.check_ledger([], tmp_path)["detail"]
    assert "saved with ps.Ledger().save() in a sandbox step" not in d
    assert "the usual way to save them is ps.Ledger().save() in a sandbox step" in d
    assert "a forecast needs at least" in d and "zeros and censoring" in d


def test_signal_search_is_offered_as_the_usual_route():
    obs = [{"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"n_series": 0, "tilt_check": {"adopt": False}}}]
    d = contracts._signal_search_missing(obs)["detail"]
    assert "Search for signal:" not in d
    assert "The usual route is a signal search" in d
    assert "control_lab (with_covariates)" in d and "the pack's centre line is flat" in d
    assert "no driver beyond the series was tested" in d


def test_a_shorter_paste_offers_the_longer_source_as_the_usual_route():
    d = contracts._series_shorter_than_file([OFFICIAL, DOWNLOAD, RESAMPLE, _forecast(121)])["detail"]
    assert "Pass that source to" not in d
    assert "The usual route is to pass that source to backtest_series, calibrate_intervals and forecast_report" in d
    assert "holds the same series over a far longer span" in d and "then rebuild the pack" in d


# --- goal: the five-failure brief, the draft note, the sub-agent brief, the map note ---------------------------------------

def test_the_five_failure_brief_offers_the_fix_and_keeps_the_save_fact():
    fail = {"kind": "tool", "tool": "sandbox_python", "args": {"code": "x = df['outlier_pct']"},
            "result": {"ok": False, "stderr_tail": "KeyError: 'outlier_pct'"}}
    plan = goal._harness_plan("Forecast daily sales", [FLAT] + [fail] * 5, TOOLS)
    task = plan["task"]
    assert "Make this step work." not in task
    assert "Getting this step to work usually means reading the error" in task
    assert "print df.columns, df.dtypes" in task and "using plain pandas where a helper is unclear" in task
    assert "Save what the step was meant to produce under out/." in task


def test_the_draft_note_offers_a_draft_as_one_option():
    note = goal._rounds_note(3, True)
    assert "worth writing now" not in note
    assert "A draft of what their reports established is one option now." in note
    assert "You can still look something up" in note
    assert "Write from the evidence, not from memory" in note


def test_the_sub_agent_brief_offers_the_notes_and_context_files():
    text = goal._brief({"task": "Find the gold price", "done_when": ["the price is found"]},
                       agents.TYPES["researcher"], "r1", False)
    assert "Keep anything you must not lose" not in text
    assert "Your notes are the place for anything you must not lose (a decision, a run id and file, open questions)" in text
    assert "Use context_files for durable" not in text and "list and search it after" not in text
    assert "context_files holds durable Markdown findings and decisions in folders" in text
    assert "listing and searching it after compaction" in text
    assert "Keep working while awaiting replies" not in text
    assert "You can keep working while awaiting replies" in text
    assert "Your own scope and shared are writable." in text


def test_the_map_note_offers_driver_map_as_the_usual_record():
    note = goal.MAP_NOTE
    assert "record them with driver_map (action record)" not in note
    assert "driver_map (action record) is the usual way to record them" in note
    assert "none are recorded" in note and "outside factors" in note
    assert "If they do not, you can finish without a map." in note


# --- agents: researcher description and role, analyst role ------------------------------------------------------------

def test_the_researcher_description_offers_events_as_a_use():
    desc = agents.TYPES["researcher"].description
    assert "Use before forecasting anything" not in desc
    assert "Useful for events that drive a forecast" in desc
    assert "FX, commodities, equities" in desc


def test_the_researcher_role_offers_angles_and_keeps_the_source_rules():
    role = agents.TYPES["researcher"].role
    assert "Plan several different angles first" not in role
    assert "stop when new searches add nothing" not in role
    assert "search them together" in role and "read the best passages" in role
    assert "a source id, a date and a quote that appears in the fetched text" in role
    assert "Never put a number in your report that a tool did not print" in role


def test_the_analyst_role_offers_small_cells_and_keeps_read_first():
    role = agents.TYPES["analyst"].role
    assert "Work in small cells" not in role
    assert "Small cells that print what they find" in role
    assert "Read the data before you decide." in role
    assert "A number you chose because none was found is an assumption" in role


# --- a2a: the finish rule keeps what "unavailable" needs --------------------------------------------------------------

def test_the_finish_rule_offers_the_usual_finish_and_keeps_the_real_tries():
    text = " ".join(a2a.brief_sections({"task": "Find the gold price", "done_when": ["the price is found"]}, [],
                                       {"steps": 10, "parts": 1, "repeat_run": 2}))
    assert "do not stop earlier" not in text and "do not keep searching" not in text
    assert "The usual finish is when every criterion is met or shown unavailable" in text
    assert "real tries show it is not published or cannot be read" in text


# --- tools: sandbox notes, opendata, league, driver scan, web fetch, research notes, source tables --------------------

def test_a_cut_stdout_offers_a_file_instead_of_a_rerun():
    note = sbx.observe(_sandbox_result(stdout="x" * (sbx.SEEN_STDOUT + 50)))["stdout_note"]
    assert "Do not re-run this cell to see" not in note
    assert "the middle is cut" in note
    assert "save the figures to a file under out/" in note


def test_a_preamble_error_offers_pl_load_as_the_usual_fix():
    err = "pandas.errors.ParserError: Error tokenizing data. C error: Expected 1 fields in line 5, saw 14\n"
    hint = sbx.observe(_sandbox_result(ok=False, stderr=err))["hint"]
    assert "Read it with df = pl.load(path)" not in hint
    assert "the file has lines above its table" in hint
    assert "pl.load(path)" in hint and "skiprows" in hint


def test_the_date_hint_offers_the_format_fix_and_keeps_the_day_first_fact():
    hint = sbx.DATE_HINT
    assert "Do not run the same format again" not in hint
    assert "Add the rest to the format" not in hint
    assert "pl.as_dates, which reads 03/12/2026 month first" in hint
    assert "dayfirst=True" in hint and "'%d/%m/%Y %H:%M'" in hint


def test_a_full_mission_file_budget_offers_the_files_held(tmp_path):
    live = od.LiveMounts({f"E0_{i}.csv": tmp_path / f"{i}.csv" for i in range(od.MAX_MISSION_FILES)})
    with pytest.raises(ValueError) as e:
        od._room(live)
    msg = str(e.value)
    assert "Do not ask for a download again" not in msg
    assert "Asking for another download will not add a file" in msg
    assert "no more can be added" in msg and "in/E0_0.csv" in msg and "web_fetch" in msg


def test_a_monthly_source_offers_the_months_to_fetch():
    note = od._month_file_note("aemo_price_demand", {"month": "202602", "region": "NSW1"})
    assert "months: fetch the months before" not in note
    assert "the usual way is to fetch the months before 202602" in note
    assert "this file holds one month (about 30 days)" in note
    assert "with the same region" in note and "combined in one sandbox_python cell" in note


def test_the_league_next_step_offers_the_expansion_and_keeps_the_quote_rule():
    nxt = lb.observe({"summary": [], "paired": [], "missing": []})["next"]
    assert "at the cut nearest this season's matchday, report raw" not in nxt
    assert "The usual next step" in nxt
    assert "are quoted with that expansion applied" not in nxt      # not a claim: it holds only if the value is passed
    assert "without it have not had that expansion applied" in nxt
    assert "passing band_expansion_points_next from history_market to simulate_season" in nxt
    assert "pass band_expansion_points_next from history_market to simulate_season before quoting" not in nxt
    assert "quote each club's own range, never a sum of ranges" in nxt


def test_driver_scan_offers_recording_the_rows():
    d = dst.DRIVER_SCAN_SPEC["description"]
    assert "Use the rows as tested driver findings" not in d
    assert "The rows can be recorded as tested driver findings" in d
    assert "kind 'tested'" in d and "the row's url as evidence" in d


def test_web_fetch_offers_the_full_file_and_keeps_the_preview_fact():
    d = rt.WEB_FETCH_SPEC["description"]
    assert "call download_web_data with the same url for the full file" not in d
    assert "download_web_data with the same url gets the full file" in d
    assert "the preview is not the whole file" in d
    assert "do not paste the preview into sandbox code" in d


def test_research_file_notes_offer_download_as_the_route():
    assert "Call download_web_data with one of those" not in rt._FILE_LINK_NOTE
    assert "download_web_data with one of those urls" in rt._FILE_LINK_NOTE and "Do not invent a path." in rt._FILE_LINK_NOTE
    assert "Call download_web_data with this url if" not in rt._DATA_FILE_NOTE
    assert "download_web_data with this url is the usual way" in rt._DATA_FILE_NOTE
    assert "preview is the first rows only" in rt._DATA_FILE_NOTE
    assert "Do not paste rows into sandbox code and do not build a stand-in series." in rt._DATA_FILE_NOTE
    assert "Call download_web_data with this url and table" not in rt._TABLE_NOTE
    assert "download_web_data with this url and table set to an index is the usual way" in rt._TABLE_NOTE


def test_a_missing_stored_page_offers_web_fetch_as_the_usual_store(monkeypatch):
    monkeypatch.setattr(stt, "stored_page", lambda url: None)
    live = od.LiveMounts({})
    tool = stt.source_table_tools(None, live)["extract_page_tables"][0]
    res = tool.fn({"url": "https://example.org/report"}, "k")
    note = res["note"]
    assert "call web_fetch first" not in note
    assert "no stored page for that url" in note
    assert "web_fetch is the usual way to store one" in note
