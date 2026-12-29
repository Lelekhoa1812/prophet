"""Round 20261209-072935 on 2664800: three partial missions, three causes outside the forecasts themselves.

- GOLD 8df665f9: the lead's last driver_map record held the central bank buying and mine supply findings (the industrial
  dimension) with benchmarks written {name, target, what, evidence}; the call was refused whole on benchmark 1, so
  fundamentals_covered failed although the research had been done.
- SPX 4f531250: "Scenario: -25% level shift if recession starts Jan 2027." was read as a level shift placed in 2027 against
  the scan's breaks (answer_shift_dates_match).
- EPL aa7026ea: "any top-six club breaching the 115% red threshold" under Man City's lines was read as City's probability
  (answer_team_probability).
"""
import json

import pytest

from prophet_agent.runtime import contracts, grounding
from prophet_agent.tools import fundamentals_tool as ft

GOLD_RECORD = {
    "action": "record", "target": "gold price, monthly, next year", "domain": "precious_metal",
    "benchmarks": [
        {"evidence": "livemint.com 2026-11-23 (sub-agent a15 step 31)", "name": "Goldman Sachs",
         "target": "Gold $4,650 by 2027", "what": "Gold price forecast"},
        {"evidence": "fool.com.au 2026-12-06 (sub-agent a15 step 13)", "name": "UBS", "target": "Gold $4,600 in 2027",
         "what": "Gold price forecast"},
        {"what": "a benchmark with no figure at all", "name": "nobody", "evidence": "https://example.org/x"},
    ],
    "findings": [
        {"date": "2026-12-01", "direction": "positive", "effect": "strong official sector demand supports price floor",
         "evidence": "sub-agent a13 report; WGC Gold Demand Trends 2026-12-01", "family": "central_bank_buying",
         "kind": "researched", "signal": "Q3 2026 net purchases 321 tonnes, YTD 675 tonnes"},
        {"date": "2026-12-04", "direction": "neutral", "effect": "mine production 3,800 t in 2027, modest increase",
         "evidence": "sub-agent a16 report; Mining Weekly 2026-12-04", "family": "supply", "kind": "researched",
         "signal": "Metals Focus 2027 forecast 3,800 tonnes"},
        {"family": "supply", "kind": "vibes", "signal": "x", "evidence": "https://example.org/y"},
    ],
}


def test_benchmarks_read_their_figure_and_institution_under_other_names():
    out = ft._benchmarks(GOLD_RECORD["benchmarks"][:2])
    assert [(b["source"], b["value"]) for b in out] == [("Goldman Sachs", "Gold $4,650 by 2027"),
                                                        ("UBS", "Gold $4,600 in 2027")]


def test_one_bad_item_does_not_discard_the_good_ones(monkeypatch):
    class Pack:
        ok, run_id, workdir, outputs, stderr = True, "b" * 32, "/tmp/x", [], ""
    import prophet_agent.artifacts.fundamentals as art
    monkeypatch.setattr(art, "build_driver_map", lambda payload: Pack())
    out = ft._driver_map(GOLD_RECORD, "k")
    assert {f["family"] for f in out["findings"]} == {"central_bank_buying", "supply"}
    assert len(out["benchmarks"]) == 2
    assert len(out["items_not_recorded"]) == 2
    assert any("benchmark 3" in r for r in out["items_not_recorded"])
    assert any("finding 3" in r and "kind must be" in r for r in out["items_not_recorded"])


def test_a_call_whose_items_are_all_bad_is_still_refused():
    with pytest.raises(ValueError, match="kind must be"):
        ft._driver_map({"action": "record", "target": "gold", "findings": [GOLD_RECORD["findings"][2]]}, "k")


def test_the_record_keeps_the_valid_items_of_a_mixed_record():
    from prophet_agent.tools.fundamentals_tool import _findings
    got = _findings(GOLD_RECORD["findings"], [])
    assert [f["family"] for f in got] == ["central_bank_buying", "supply"]


def test_grounding_benchmarks_normalises_the_names_it_traces():
    from prophet_agent.runtime import prediction_quality as pq
    page = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.livemint.com/gold"},
            "result": {"ok": True, "url": "https://www.livemint.com/gold", "text": "Goldman Sachs sees gold at $4,650 by 2027."}}
    bench = {**GOLD_RECORD["benchmarks"][0], "evidence": "https://www.livemint.com/gold"}
    out, notes = pq.ground_benchmarks({"action": "record", "target": "gold", "benchmarks": [bench]}, [page])
    assert notes == [] and out["benchmarks"][0]["source"] == "Goldman Sachs"
    assert out["benchmarks"][0]["value"] == "Gold $4,650 by 2027"


@pytest.mark.parametrize("sentence", [
    "Scenario: -25% level shift if recession starts Jan 2027.",
    "A level shift in 2027 would follow a recession.",
    "Assuming a break in March 2027, the range widens.",
])
def test_a_hypothetical_shift_places_nothing_on_the_past(sentence):
    assert grounding.claimed_shift_dates(sentence) == []


def test_a_claimed_past_shift_is_still_read():
    assert grounding.claimed_shift_dates("The scan found a level shift in 2019.")


SCAN = {"findings": [{"id": "changepoints.level_shift", "severity": "major",
                      "evidence": {"count": 4, "breaks": [{"at": "1996-11-01"}, {"at": "2017-01-01"}, {"at": "2020-11-01"},
                                                          {"at": "2024-02-01"}]}}]}


def _saved_scan(tmp_path):
    run = "a" * 32
    (tmp_path / run / "out").mkdir(parents=True, exist_ok=True)
    (tmp_path / run / "out" / "scan.json").write_text(json.dumps(SCAN))
    return [{"kind": "tool", "tool": "sandbox_python", "result": {"run_id": run, "outputs": [{"path": "out/scan.json"}]}}]


def test_the_spx_scenario_line_passes_the_shift_date_check(tmp_path):
    answer = "Four level shifts were found (1996-11, 2017-01, 2020-11, 2024-02).\n\nScenario: -25% level shift if recession starts Jan 2027."
    checks = contracts._scan_contradictions(answer, _saved_scan(tmp_path), tmp_path)
    assert all(c["ok"] for c in checks), checks


def test_a_shift_dated_in_the_future_is_not_a_scan_claim(tmp_path):
    answer = "Four level shifts were found (1996-11, 2017-01, 2020-11, 2024-02). A level shift in 2031 is the bear path."
    checks = contracts._scan_contradictions(answer, _saved_scan(tmp_path), tmp_path)
    assert all(c["ok"] for c in checks), checks


def test_a_wrong_past_shift_date_still_blocks(tmp_path):
    answer = "The scan found one level shift in 2008."
    checks = contracts._scan_contradictions(answer, _saved_scan(tmp_path), tmp_path)
    assert any(c["name"] == "answer_shift_dates_match" and not c["ok"] for c in checks)


SIM = {"kind": "tool", "tool": "simulate_season", "args": {},
       "result": {"teams": [{"team": "Man City", "title": 0.0, "top_places": 0.175, "relegation": 0.924},
                            {"team": "Arsenal", "title": 0.6, "top_places": 0.95, "relegation": 0.0}]}}


def test_a_squad_cost_threshold_is_not_a_team_probability():
    text = ("- Man City's top-four probability is 17.5%.\n"
            "- **SCR compliance assessments (March 2027 projections):** any top-six club breaching the 115% red threshold "
            "faces an immediate points deduction.")
    assert contracts._team_probabilities(text, [SIM]) == []


def test_a_wrong_team_probability_still_blocks():
    text = "- Man City's top-four probability is 25%."
    assert contracts._team_probabilities(text, [SIM])


BACKTEST = {"kind": "tool", "tool": "simulate_season", "args": {},
            "result": {"teams": []},
            "full": {"backtest": {"models": {"dixon_coles": {"brier": 0.6409, "rps": 0.2152683375393877},
                                             "equal": {"brier": 0.6667, "rps": 0.228186775732788}},
                                  "ratings": [{"team": "Coventry", "defence_sd": 0.2033887550837729}]}}}


def test_an_rps_score_no_call_stored_blocks():
    text = ("- **Backtest:** the model with history and market weights beat equal weights on RPS at every cut "
            "(e.g. after MD 19: 0.196 vs 0.203).")
    bad = contracts._scores_match(text, [BACKTEST])
    assert bad and bad[0]["name"] == "answer_scores_match" and "0.196" in bad[0]["detail"]


def test_a_stored_rps_score_passes_and_a_defence_sd_is_not_a_score():
    assert contracts._scores_match("Dixon-Coles RPS 0.215 against 0.228 for equal odds.", [BACKTEST]) == []
    assert contracts._scores_match("Dixon-Coles RPS 0.203.", [BACKTEST])


def test_a_score_with_nothing_stored_is_not_judged():
    assert contracts._scores_match("RPS 0.196.", []) == []


# AURATE 05825a67 (done_verified in the same round): the stored driver_scan of that live run adopted none of its 11 drivers.
from pathlib import Path  # noqa: E402

from prophet_agent.runtime import driver_quality as dq  # noqa: E402

AURATE_SCAN = json.loads((Path(__file__).parent / "fixtures" / "mission19" / "aurate_05825a67.history.json").read_text())
ADOPTED_LINE = ("- Driver scan tested 10 families; two were adopted as covariates (trimmed-mean inflation, commodities/energy "
                "terms-of-trade signal). The rest were researched but not adopted as measured drivers.")


def test_an_adoption_claim_is_read_by_sentence_not_excused_by_a_later_not():
    assert not dq.scan_rows(AURATE_SCAN) == [] and dq.adopted_driver_ids(AURATE_SCAN) == []
    c = dq.check_driver_test_claims(ADOPTED_LINE, AURATE_SCAN)
    assert not c["ok"] and "GCPIOCPMTMYP" in c["detail"]
    fixed = dq.fix_driver_test_claims(ADOPTED_LINE, AURATE_SCAN)
    assert fixed.startswith("- Driver scan: 11 drivers were scored") and "none was adopted" in fixed
    assert "The rest" not in fixed and dq.check_driver_test_claims(fixed, AURATE_SCAN)["ok"]


def test_a_count_of_adopted_drivers_that_names_none_is_false_when_none_was_adopted():
    c = dq.check_driver_test_claims("Two drivers were adopted as covariates.", AURATE_SCAN)
    assert not c["ok"] and "none of its 11 drivers was adopted" in c["detail"]


def test_a_row_is_matched_on_its_driver_cells_not_on_its_channel():
    row = ("| Economic | Commodities / energy | Iron ore & coal support terms of trade | Terms-of-trade gains; oil volatility "
           "-> upside inflation risk | Mixed | Adopted as covariate |")
    fixed = dq.fix_driver_test_claims(row, AURATE_SCAN)
    assert "GCPIOCPMTMYP" not in fixed, "the inflation driver's verdict is not the commodities row's"
    assert "none of its 11 drivers was adopted" in fixed and fixed.endswith("|")


# Mission 20: transmission depth. Live on 2664800, 6 of 113 recorded findings carried a magnitude, none a lag, none counter-evidence.
def _depth_history(magnitude="+25 to 50 bp per 1 pp of trimmed-mean inflation above target", page_text=None):
    page = page_text if page_text is not None else ("RBA SMP: each 1 pp of trimmed-mean inflation above target has been met with "
                                                    "+25 to 50 bp of cash rate within 2 to 3 quarters.")
    fetch = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.rba.gov.au/smp/2026/nov/"},
             "result": {"ok": True, "url": "https://www.rba.gov.au/smp/2026/nov/", "text": page}}
    rec = {"kind": "tool", "tool": "driver_map",
           "args": {"action": "record", "target": "RBA cash rate", "domain": "policy_rate", "findings": [
               {"family": "inflation", "signal": "trimmed mean 3.5% Sep 2026", "kind": "researched", "direction": "up",
                "effect": "above-target inflation keeps policy tight", "evidence": "https://www.rba.gov.au/smp/2026/nov/",
                "magnitude": magnitude, "lag": "within 2 to 3 quarters",
                "counter": "unemployment has risen to 4.9% in Oct 2026, which argues for earlier cuts"}]},
           "result": {"ok": True, "coverage": {}}}
    pack = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True}}
    return [fetch, rec, pack]


def test_a_size_printed_by_the_cited_page_counts_and_one_from_memory_does_not():
    t = dq.transmission(_depth_history(), "RBA cash rate, next 5 years")
    assert t["families_sized"] == ["inflation"] and t["families_countered"] == ["inflation"]
    t = dq.transmission(_depth_history(magnitude="+80 bp per 1 pp"), "RBA cash rate, next 5 years")
    assert t["families_sized"] == [] and t["untraced_sizes"] == ["inflation"]


def test_the_transmission_table_shows_the_stored_fields():
    table = "\n".join(dq.transmission_table(_depth_history(), "RBA cash rate, next 5 years"))
    assert "+25 to 50 bp per 1 pp" in table and "within 2 to 3 quarters" in table and "unemployment has risen" in table


def test_driver_map_record_counts_depth_and_demands_nothing():
    cov = ft.coverage([{"family": "inflation", "kind": "researched", "magnitude": "+25 bp", "lag": "2 quarters",
                        "counter": "unemployment rising argues for cuts"}], [], [])
    assert cov["sized_and_timed"] == ["inflation"] and cov["with_counter_evidence"] == ["inflation"] and "missing" not in cov


# SPX 4f531250: the scenario shifts reached the forecast as fractions of an index point.
from prophet_agent.forecast import scenarios as sc  # noqa: E402

SPX_MEDIAN = [8019.0] * 24


def _recession(**shift):
    return [{"name": "us_recession", "probability": 0.117, "probability_source": "model", "start": 2, "evidence":
             "recession_probability step 6", "why": "Historical median S&P 500 drawdown in US recessions ~25-30% peak-to-trough",
             **shift}]


def test_a_nested_shift_is_answered_with_the_flat_fields_in_the_leads_numbers():
    with pytest.raises(ValueError, match=r"shift_pct -25\b"):
        sc.validate(_recession(shift={"kind": "level", "value_pct": -0.25}), 24, None, SPX_MEDIAN)


def test_a_shift_of_a_fraction_of_a_point_on_the_index_is_refused():
    with pytest.raises(ValueError, match=r"too small to be the event's move.*shift_pct -25"):
        sc.validate(_recession(shift=-0.25), 24, None, SPX_MEDIAN)


def test_a_per_cent_shift_that_disagrees_with_its_reason_is_refused():
    with pytest.raises(ValueError, match=r"shift_pct -25 for -25 per cent"):
        sc.validate(_recession(shift_pct=-0.25), 24, None, SPX_MEDIAN)


def test_real_moves_pass():
    assert sc.validate(_recession(shift_pct=-25), 24, None, SPX_MEDIAN)[0]["shift"] == -25
    rate = [{"name": "RBA hikes", "probability": 0.2, "shift": 0.25, "start": 1, "evidence": "https://www.rba.gov.au/x",
             "why": "a quarter-point rise"}]
    assert sc.validate(rate, 12, None, [4.85] * 12)[0]["shift"] == 0.25


# Owner decision 2026-12-09: a short-window market price is scaled to the horizon at a constant hazard (GOLD 8df665f9).
from datetime import date  # noqa: E402

from prophet_agent.runtime import prediction_quality as pq  # noqa: E402


def _markets_call(title, yes, ends, url):
    return {"kind": "tool", "tool": "prediction_markets", "args": {"venue": "polymarket"},
            "result": {"as_of": "2026-12-09", "events": [{"coherent": True, "exclusive": False, "ends": ends, "title": title,
                                                          "url": url, "markets": [{"question": title, "label": title, "yes": yes,
                                                                                   "thin": False, "ends": ends}]}]}}


PUTIN = _markets_call("Putin out as President of Russia by June 30, 2027?", 0.085, "2027-07-01",
                      "https://polymarket.com/event/putin-out-before-2027")
IRAN = _markets_call("Will the U.S. invade Iran before 2027?", 0.036, "2027-01-01",
                     "https://polymarket.com/event/will-the-us-invade-iran-before-2027")


def _scen(name, p):
    return {"pack": "c" * 32, "scenarios": [{"name": name, "probability": p, "probability_source": "judgement", "shift_pct": 6,
                                             "evidence": "sub-agent a15 step 30"}]}


def test_a_half_horizon_price_is_scaled_at_a_constant_hazard_and_traces(monkeypatch):
    monkeypatch.setattr(pq, "_horizon_end", lambda pack: date(2027, 11, 30))
    args, notes = pq.scale_market_windows(_scen("Putin out as President", 0.085), [PUTIN])
    s = args["scenarios"][0]
    assert s["probability_source"] == "market" and s["probability"] == pytest.approx(1 - 0.915 ** (356 / 204), abs=1e-4)
    assert "204 days" in s["evidence"] and "356 days" in s["evidence"] and notes
    assert pq._scaled_market_traced(s, [PUTIN])
    assert pq.check_market_probability([PUTIN, {"kind": "tool", "tool": "scenario_forecast", "args": args,
                                                "result": {"ok": True}}]) is None
    again, more = pq.scale_market_windows(args, [PUTIN])
    assert again["scenarios"][0]["probability"] == s["probability"] and more == [], "scaling is applied once"


def test_a_window_under_a_quarter_of_the_horizon_is_not_stretched(monkeypatch):
    monkeypatch.setattr(pq, "_horizon_end", lambda pack: date(2027, 11, 30))
    args, notes = pq.scale_market_windows(_scen("US invades Iran", 0.036), [IRAN])
    assert args["scenarios"][0]["probability"] == 0.036 and "does not price the horizon" in notes[0]


def test_a_tampered_scaled_probability_does_not_trace(monkeypatch):
    monkeypatch.setattr(pq, "_horizon_end", lambda pack: date(2027, 11, 30))
    args, _ = pq.scale_market_windows(_scen("Putin out as President", 0.085), [PUTIN])
    assert not pq._scaled_market_traced({**args["scenarios"][0], "probability": 0.3}, [PUTIN])


# EPL 6992a2ab (round 20261209-093233): padding rows and a malformed row in the driver table.
EPL_TABLE = "\n".join([
    "### Drivers by dimension", "",
    "| Dimension | Driver | Current reading (source) | Channel to target | Direction | Effect measured? |",
    "|---|---|---|---|---|---|",
    "| Management| Management | Manager changes | Pochettino appointed Man United 2026-11-12 (The Guardian) | New managers | mixed | Read |",
    "| Management | Xabi Alonso pressure | Leverkusen allowing more xG (ESPN, 2026-11-19) | Not a PL club but signals tactical "
    "trend; no direct PL impact | down (external) | Read, not tested |",
    "| Economic | Squad market value | EUR 14.11B (Transfermarkt, 2026-10-07) | Deeper squad, more points | up | Read |",
    "", "Next section."])


def test_padding_rows_leave_the_driver_table_and_a_duplicated_cell_is_merged():
    out = dq.tidy_driver_tables(EPL_TABLE)
    assert "| Management | Manager changes |" in out and "| Management| Management |" not in out
    assert "Xabi Alonso pressure |" not in out and "has no bearing on the target: Xabi Alonso pressure" in out
    assert "Squad market value" in out and out.rstrip().endswith("Next section.")


def test_other_tables_and_code_written_blocks_are_untouched():
    other = "| Club | Points |\n|---|---|\n| Arsenal | no direct impact |"
    assert dq.tidy_driver_tables(other) == other
    block = dq.HEADER + ":\n\n| Driver | Channel |\n|---|---|\n| x | no direct impact |"
    assert dq.tidy_driver_tables("Intro.\n\n" + block) == "Intro.\n\n" + block


def _many_drivers_history(n: int):
    url = "https://www.rba.gov.au/smp/2026/nov/"
    fetch = {"kind": "tool", "tool": "web_fetch", "args": {"url": url},
             "result": {"ok": True, "url": url, "text": "RBA SMP: each driver below is printed on this page."}}
    findings = [{"family": f"driver_{i:02d}", "signal": f"signal {i} printed on the page", "kind": "researched",
                 "direction": "up", "effect": f"effect {i} moves the rate", "evidence": url,
                 "magnitude": f"+{i + 1} bp", "lag": "within 2 quarters", "counter": f"counter {i} argues the other way"}
                for i in range(n)]
    rec = {"kind": "tool", "tool": "driver_map", "args": {"action": "record", "target": "RBA cash rate",
                                                         "domain": "policy_rate", "findings": findings},
           "result": {"ok": True, "coverage": {}}}
    return [fetch, rec, {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True}}]


def test_the_transmission_table_shows_every_traced_driver_not_only_the_first_sixteen():
    table = "\n".join(dq.transmission_table(_many_drivers_history(20), "RBA cash rate, next 5 years"))
    for i in range(20):
        assert f"driver {i:02d}" in table, f"driver {i:02d} was cut from the transmission table"
    assert "more traced rows" not in table


def _level_history(magnitude_kind):
    url = "https://www.stats.example/steel"
    fetch = {"kind": "tool", "tool": "web_fetch", "args": {"url": url},
             "result": {"ok": True, "url": url, "text": "Chinese crude steel output was 67.88 million tonnes in November."}}
    finding = {"family": "chinese steel demand", "signal": "crude steel output 67.88 million tonnes in November", "kind": "researched",
               "direction": "down", "effect": "lower steel output means less iron ore demand", "evidence": url,
               "magnitude": "67.88 million tonnes monthly", "lag": "within 1 to 3 months",
               "counter": "infrastructure steel use may offset part of the property weakness"}
    if magnitude_kind is not None:
        finding["magnitude_kind"] = magnitude_kind
    rec = {"kind": "tool", "tool": "driver_map", "args": {"action": "record", "target": "iron ore price",
                                                         "domain": "commodity", "findings": [finding]},
           "result": {"ok": True, "coverage": {}}}
    return [fetch, rec, {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True}}]


def test_an_observed_level_is_not_counted_as_a_size_of_the_push():
    t = dq.transmission(_level_history("level"), "iron ore price")
    assert t["families_sized"] == []


def test_an_observed_level_is_labelled_in_the_size_cell():
    table = "\n".join(dq.transmission_table(_level_history("level"), "iron ore price"))
    assert "current level, not an effect" in table and "67.88 million tonnes monthly" in table


def test_a_magnitude_without_a_kind_still_counts_as_an_effect_as_before():
    t = dq.transmission(_level_history(None), "iron ore price")
    assert t["families_sized"] == ["chinese_steel_demand"]


def test_the_drivers_playbook_tells_the_planner_to_mark_an_observed_level():
    from pathlib import Path
    book = (Path(dq.__file__).resolve().parents[1] / "skills" / "drivers_and_scenarios.md").read_text(encoding="utf-8")
    assert "magnitude_kind" in book and "'level'" in book
