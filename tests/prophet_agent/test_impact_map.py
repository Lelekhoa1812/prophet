"""The impact map: each indirect factor with its route, direction, size or reason it is not sized, basis, confidence and overlaps,
plus figures that disagree. Owner-approved design (2026-12-23). Old driver_map records must still load and render; nothing here
refuses a finish, and a malformed impact field is dropped and reported, not refused.

The stored driver_map records in the live missions (cpi.json, rents.json) hold no driver_map call, so the cash-rate figures below
are the strings those missions stored (see fixtures/impact_map_stored_extract.json), placed in record-shaped arguments."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from prophet_agent.artifacts import fundamentals as art
from prophet_agent.runtime import impact_map as im
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.tools import fundamentals_tool as ft

FIXTURE = Path(__file__).parent / "fixtures" / "impact_map_stored_extract.json"
GOAL = "What would a 0.25 percentage point cut to the RBA cash rate do to Sydney rents over the next 12 months?"
URL_RBA = "https://www.rba.gov.au/statistics/tables/csv/f1.1-data.csv"
URL_SQM = "https://sqmresearch.com.au/weekly-rents.php"
URL_OLD = "https://example.test/old-note"


def _call(tool, args, result=None, step=1):
    return {"kind": "tool", "tool": tool, "args": args, "result": {"ok": True} if result is None else result, "step": step}


def _record(findings=None, benchmarks=None, figures=None, step=1, **extra):
    args = {"action": "record", "target": GOAL, "findings": findings or [], **extra}
    if benchmarks is not None:
        args["benchmarks"] = benchmarks
    if figures is not None:
        args["figures"] = figures
    return _call("driver_map", args, step=step)


def _sources(step=1):
    # A call of this mission that printed the URLs and the cash rate figures the records cite.
    text = {"results": [{"url": URL_RBA, "text": "RBA F1.1 cash rate target 4.35 per cent at 9 December 2026"},
                        {"url": URL_SQM, "text": "Sydney median rent up 1.2 per cent in the quarter"}]}
    return _call("web_research", {"query": "RBA cash rate and Sydney rents"}, text, step=step)


def _test_call(step=2):
    # A covariate test (build_drivers is a test tool): the tested evidence for a 'measured' basis, run backtest-33.
    return _call("build_drivers", {"series": "sydney_median_rent", "covariate": "cash_rate", "run": "backtest-33"},
                 {"ok": True, "result": "lag 3 quarters: sydney_median_rent responds to cash_rate, MASE 0.81 (backtest-33)"},
                 step=step)


def _finding(**over):
    base = {"family": "cash_rate_pass_through", "signal": "RBA cut of 25 bp passes to variable mortgage rates",
            "kind": "researched", "direction": "up", "effect": "rents up through borrowing capacity",
            "evidence": URL_RBA}
    return {**base, **over}


STORED = json.loads(FIXTURE.read_text(encoding="utf-8"))


def _stored_text(step):
    return next(e["text"] for e in STORED["extracts"] if e["step"] == step)


# -- backward compatibility: an old record (no impact fields) ---------------------------------------------------------

def test_old_record_without_impact_fields_is_unchanged_and_loads():
    old = {"family": "migration", "signal": "net overseas migration 300k", "kind": "researched", "direction": "up",
           "effect": "more renters", "evidence": URL_OLD}
    rec = ft._findings([old], [])[0]
    assert set(rec) == {"family", "signal", "kind", "direction", "effect", "evidence"}
    assert im.parse_impact(old) == {}


def test_old_map_loads_and_renders_as_older_record():
    old = {"family": "migration", "signal": "net overseas migration 300k", "kind": "researched", "direction": "up",
           "effect": "more renters", "evidence": URL_OLD}
    history = [_call("web_fetch", {"url": URL_OLD}, {"text": "net overseas migration 300k"}), _record([old])]
    impact = im.impact_map_for(history, GOAL)
    factor = impact["factors"][0]
    assert factor["older_record"] is True
    assert factor["size"] == {"sized": False, "reason": "not recorded (an older record)"}
    assert factor["basis"] is None and factor["route"] == []
    blocks = art.impact_map_blocks(impact)
    table = next(b for b in blocks if b["type"] == "table")
    assert table["rows"][0][0] == "migration"


# -- parsing the impact fields ----------------------------------------------------------------------------------------------

def test_route_size_basis_confidence_and_overlaps_parse():
    f = _finding(route=["RBA cut 25 bp", "variable mortgage rate falls", "borrowing capacity rises", "rents rise"],
                 size={"low": 0.5, "high": 1.5, "unit": "% rent growth", "horizon": "12 months"},
                 basis="published estimate: RBA SMP note", confidence="Medium",
                 confidence_reason="one study, Australian data", overlaps=["Mortgage Rates"], measure="RBA cash rate target",
                 trigger="a rent index that falls for two quarters", counter="vacancy rising faster than demand")
    p = im.parse_impact(f)
    assert p["route"] == ["RBA cut 25 bp", "variable mortgage rate falls", "borrowing capacity rises", "rents rise"]
    assert p["size"] == {"sized": True, "low": 0.5, "high": 1.5, "point": None, "unit": "% rent growth",
                         "horizon": "12 months", "text": ""}
    assert p["basis"] == "published"
    assert p["confidence"] == "medium" and p["confidence_reason"] == "one study, Australian data"
    assert p["overlaps"] == ["mortgage_rates"] and p["measure"] == "RBA cash rate target"


def test_route_as_a_string_is_split_on_arrows_and_size_text_needs_a_figure():
    p = im.parse_impact({"route": "RBA cut -> mortgage rates -> rents", "size": "+1 to +3% rent growth over 12 months"})
    assert p["route"] == ["RBA cut", "mortgage rates", "rents"]
    assert p["size"]["sized"] is True and "12 months" in p["size"]["text"]


def test_not_sized_keeps_the_reason():
    assert im.parse_impact({"size": {"not_sized": "no source gives an elasticity for Sydney rents"}})["size"] == {
        "sized": False, "reason": "no source gives an elasticity for Sydney rents"}
    assert im.parse_impact({"size": "not sized: no published estimate read"})["size"] == {
        "sized": False, "reason": "not sized: no published estimate read"}


def test_unrecognised_basis_and_confidence_are_dropped_and_reported():
    f = _finding(basis="a guess from the lead", confidence="sure-ish", size="+2% over a year")
    p = im.parse_impact(f)
    assert "basis" not in p and "confidence" not in p
    notes = im.impact_problems([f], [], [])
    assert any("basis" in n for n in notes) and any("confidence" in n for n in notes)


# -- basis is shown as judgement unless evidence holds it ---------------------------------------------------------------

def test_measured_needs_a_test_call_of_this_mission():
    f = _finding(size={"low": 0.2, "high": 0.6, "unit": "%", "horizon": "2 quarters"}, basis="measured", evidence=URL_RBA)
    no_test = [_sources(), _record([f])]
    assert im.impact_map_for(no_test, GOAL)["factors"][0]["basis"] == "judgement"
    assert "test call" in im.impact_map_for(no_test, GOAL)["factors"][0]["basis_note"]
    with_test = [_sources(), _test_call(), _record([_finding(size=f["size"], basis="measured",
                                                             evidence="backtest-33")])]
    got = im.impact_map_for(with_test, GOAL)["factors"][0]
    assert got["basis"] == "measured" and got["basis_note"] == ""


def test_published_needs_evidence_found_in_a_call():
    f = _finding(size={"low": 0.5, "high": 1.0, "unit": "%", "horizon": "12 months"}, basis="published", evidence=URL_RBA)
    assert im.impact_map_for([_sources(), _record([f])], GOAL)["factors"][0]["basis"] == "published"
    gone = _finding(size=f["size"], basis="published", evidence="https://never-read.example/report")
    row = im.impact_map_for([_sources(), _record([gone])], GOAL)["factors"][0]
    assert row["basis"] == "judgement" and "not in a call of this mission" in row["basis_note"]


def test_judgement_stays_and_a_sized_factor_without_basis_is_judgement():
    f = _finding(size="+0.5% rent growth, judged from the pass-through")
    row = im.impact_map_for([_sources(), _record([f])], GOAL)["factors"][0]
    assert row["basis"] == "judgement" and row["basis_note"] == "no basis recorded"


def test_factor_not_sized_has_no_basis():
    row = im.impact_map_for([_sources(), _record([_finding(size={"not_sized": "no figure found"}, basis="measured")])],
                            GOAL)["factors"][0]
    assert row["size"]["sized"] is False and row["basis"] is None


# -- overlaps and double counting ------------------------------------------------------------------------------------

def test_unknown_overlap_is_noted_and_a_shared_step_is_flagged():
    a = _finding(family="cash_rate_pass_through", route=["RBA cut", "mortgage rates fall", "rents rise"])
    b = _finding(family="investor_demand", signal="investor loans up after the cut", route=["Mortgage rates fall", "investor buys"],
                 overlaps=["ghost_factor"])
    notes = im.impact_map_for([_sources(), _record([a, b])], GOAL)["notes"]
    assert any("ghost_factor" in n and "names no recorded factor" in n for n in notes)
    assert any("count it once" in n and "mortgage rates fall" in n.lower() for n in notes)


def test_declared_overlap_silences_the_shared_step_note():
    a = _finding(family="cash_rate_pass_through", route=["mortgage rates fall", "rents rise"])
    b = _finding(family="investor_demand", signal="investor loans", route=["Mortgage rates fall", "investor buys"],
                 overlaps=["cash_rate_pass_through"])
    notes = im.impact_map_for([_sources(), _record([a, b])], GOAL)["notes"]
    assert not any("count it once" in n for n in notes)


# -- figures that disagree -----------------------------------------------------------------------------------------------

def _fig(value, source, **over):
    base = {"measure": "RBA cash rate target", "place": "Australia", "unit": "%", "as_of": "2026-12-09", "value": value,
            "source": source}
    return {**base, **over}


def test_cash_rate_conflict_from_stored_values():
    # The stored values: 4.35 (rents step 700007) and 4.85 (rents step 700008, a contrary check). Same measure, same date.
    assert "4.35%" in _stored_text(700007) and "4.85%" in _stored_text(700008)
    figs = [_fig("4.35", "rents step 700007", definition="target rate"), _fig("4.85", "rents step 700008", definition="target rate")]
    rows = im.conflicts([im.figure_of(f) for f in figs])
    assert len(rows) == 1
    assert [v["value"] for v in rows[0]["values"]] == ["4.35", "4.85"]
    assert rows[0]["may_differ"] is False and rows[0]["as_of"] == "2026-12-09"


def test_rounding_is_not_a_conflict():
    figs = [im.figure_of(_fig("3.8", "a")), im.figure_of(_fig("3.85", "b"))]
    assert im.conflicts(figs) == []
    assert im.conflicts([im.figure_of(_fig("3.8", "a")), im.figure_of(_fig("3.9", "b"))])


def test_different_dates_and_stated_different_definitions_are_not_conflicts():
    assert im.conflicts([im.figure_of(_fig("4.35", "a", as_of="2026-11-30")),
                         im.figure_of(_fig("4.85", "b", as_of="2026-12-09"))]) == []
    assert im.conflicts([im.figure_of(_fig("4.35", "a", definition="target")),
                         im.figure_of(_fig("4.85", "b", definition="cash rate after the meeting"))]) == []


def test_unknown_definition_or_place_says_may_differ():
    rows = im.conflicts([im.figure_of(_fig("4.35", "a")), im.figure_of(_fig("4.85", "b", place=""))])
    assert len(rows) == 1 and rows[0]["may_differ"] is True
    assert "may differ" in rows[0]["note"]


def test_ranges_and_different_units_are_not_compared():
    assert im.conflicts([im.figure_of(_fig("3.85-4.10", "a")), im.figure_of(_fig("4.85", "b"))]) == []
    assert im.conflicts([im.figure_of(_fig("4.85", "a", unit="per cent")), im.figure_of(_fig("4.85", "b", unit="pp"))]) == []


def test_dates_written_in_different_forms_still_match():
    rows = im.conflicts([im.figure_of(_fig("4.35", "a", as_of="9 December 2026")),
                         im.figure_of(_fig("4.85", "b", as_of="2026-12-09"))])
    assert len(rows) == 1


def test_a_benchmark_with_a_measure_and_date_is_compared_too():
    bench = {"source": "RBA SMP", "value": "4.10", "what": "cash rate", "evidence": URL_RBA, "measure": "RBA cash rate target",
             "unit": "%", "as_of": "2026-12-09", "place": "Australia"}
    history = [_sources(), _record([_finding()], benchmarks=[bench], figures=[_fig("4.85", URL_SQM)])]
    impact = im.impact_map_for(history, GOAL)
    assert len(impact["conflicts"]) == 1
    assert {v["value"] for v in impact["conflicts"][0]["values"]} == {"4.10", "4.85"}


# -- the record call and the mission map ---------------------------------------------------------------------------------

@pytest.fixture()
def fake_pack(monkeypatch):
    class _Pack:
        ok = True
        run_id = "0" * 32
        workdir = "/tmp/none"
        outputs: list = []
        stderr = ""
    monkeypatch.setattr(art, "build_driver_map", lambda payload, timeout_s=90: _Pack())


def test_record_keeps_impact_fields_reports_conflicts_and_never_refuses(fake_pack):
    f = _finding(route=["RBA cut", "rents rise"], size="not sized: no source", basis="made up", confidence="high")
    out = ft._driver_map({"action": "record", "target": GOAL, "findings": [f],
                          "figures": [_fig("4.35", "rents step 700007"), _fig("4.85", "rents step 700008")]}, "k")
    assert out["findings"][0]["route"] == ["RBA cut", "rents rise"]
    assert out["findings"][0]["confidence"] == "high" and "basis" not in out["findings"][0]
    assert len(out["impact_conflicts"]) == 1
    assert any("basis" in n for n in out["impact_notes"])


def test_a_bad_figure_is_dropped_not_refused(fake_pack):
    out = ft._driver_map({"action": "record", "target": GOAL, "findings": [_finding()],
                          "figures": [{"measure": "cash rate"}, _fig("4.35", "a")]}, "k")
    assert len(out["figures"]) == 1 and out["figures"][0]["value"] == "4.35"
    assert any("figure 1" in n for n in out["impact_notes"])


def test_unknown_arguments_are_still_refused(fake_pack):
    with pytest.raises(ValueError, match="unknown arguments"):
        ft._driver_map({"action": "record", "target": GOAL, "findings": [_finding()], "colour": "red"}, "k")


def test_mission_map_takes_the_newest_record_and_lists_conflicts(fake_pack):
    first = _record([_finding(size="+1%")], figures=[_fig("4.35", "rents step 700007")], step=3)
    second = _record([_finding(size="+2%", route=["RBA cut", "rents rise"])], figures=[_fig("4.85", "rents step 700008")], step=4)
    impact = im.impact_map_for([_sources(), first, second], GOAL)
    assert len(impact["factors"]) == 1 and impact["factors"][0]["route"] == ["RBA cut", "rents rise"]
    assert len(impact["conflicts"]) == 1
    assert im.lead_note(impact).startswith("Figures disagree in this mission")


def test_empty_mission_has_an_empty_map_and_no_lead_note():
    impact = im.impact_map_for([_sources()], GOAL)
    assert impact["empty"] is True and impact["factors"] == [] and im.lead_note(impact) is None
    assert "No driver map" in impact["notes"][0]


# -- DOCX and PDF section -------------------------------------------------------------------------------------------------

def test_document_blocks_for_a_map_with_conflicts_and_a_factor():
    f = _finding(route=["RBA cut", "rents rise"], size={"low": 0.5, "high": 1.0, "unit": "%", "horizon": "12 months"},
                 basis="judgement", confidence="low", confidence_reason="thin data", trigger="vacancy keeps rising")
    impact = im.impact_map_for([_sources(), _record([f], figures=[_fig("4.35", "a"), _fig("4.85", "b")])], GOAL)
    blocks = art.impact_map_blocks(impact)
    assert blocks[0] == {"type": "heading", "level": 2, "text": "Impact map"}
    assert any(b["type"] == "callout" and b["kind"] == "warn" for b in blocks)
    table = next(b for b in blocks if b["type"] == "table")
    assert len(table["rows"]) == 1 and len(table["columns"]) == len(table["rows"][0])
    assert "0.5 to 1 %" in table["rows"][0][3] and "12 months" in table["rows"][0][3]


def test_document_section_renders_to_docx_and_pdf(tmp_path):
    from prophet_agent.artifacts import document as doc
    f = _finding(route=["RBA cut", "rents rise"], size="+1% over 12 months", basis="judgement")
    impact = im.impact_map_for([_sources(), _record([f], figures=[_fig("4.35", "a"), _fig("4.85", "b")])], GOAL)
    model = {"meta": {"title": "t"}, "cover": {"title": "t"}, "blocks": art.impact_map_blocks(impact)}
    model = doc.number_blocks(model)
    doc.render_docx(json.loads(json.dumps(model)), str(tmp_path / "x.docx"))
    doc.render_pdf(json.loads(json.dumps(model)), str(tmp_path / "x.pdf"))
    assert (tmp_path / "x.docx").stat().st_size > 1000 and (tmp_path / "x.pdf").read_bytes()[:4] == b"%PDF"


def test_untraced_evidence_is_shown_and_flagged_not_dropped():
    f = _finding(evidence="https://never-read.example/report", route=["RBA cut", "rents rise"])
    impact = im.impact_map_for([_sources(), _record([f])], GOAL)
    row = impact["factors"][0]
    assert row["traced"] is False and row["evidence"] == "https://never-read.example/report"
    assert impact["counts"]["untraced"] == 1
    assert any("not found in a call of this mission" in n for n in impact["notes"])


def test_figures_that_are_not_a_list_are_noted_and_none_recorded():
    notes = im.impact_problems([_finding()], [], "RBA cash rate 4.35")
    assert any("figures must be a list" in n for n in notes)
    assert ft._figures("RBA cash rate 4.35") == []


def test_a_factor_keeps_the_name_it_was_given_for_display():
    # Live map of 2026-12-24: "rba monetary policy". The stored key stays the slug; the name is shown as written.
    row = im.impact_map_for([_sources(), _record([_finding(family="RBA monetary policy")])], GOAL)["factors"][0]
    assert row["family"] == "rba_monetary_policy" and row["name"] == "RBA monetary policy"
    row = im.impact_map_for([_sources(), _record([_finding(family="childcare_cost")])], GOAL)["factors"][0]
    assert row["name"] == "childcare cost"
