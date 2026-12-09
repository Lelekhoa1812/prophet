"""Repairs from panel round 20261209-093233 (on 2664800)."""
import pytest

from prophet_agent.opendata import catalogue, containers, sources

WIDE = ('"",Copper ($/mt),Tin ($/mt),Nickel ($/mt),Zinc ($/mt),Gold ($/troy oz),Platinum ($/troy oz),Silver ($/troy oz),'
        '"Crude oil, Brent ($/bbl)","Crude oil, WTI ($/bbl)",Groundnut oil ** ($/mt)\n'
        "1960M01,715,2180,1631,245,35,84,0.9,1.6,1.6,…\n"
        "2026M10,12900,43800,15500,3700,3790,1400,46.1,95.1,86.0,1848\n"
        "2026M11,13109,44151,15646,3735,3821,1421,47.4,95.3,86.9,…\n").encode()


def _rows(b):
    return [line.split(",") for line in b.decode().strip().splitlines()]


def test_gold_f0edf099_one_column_by_name_returns_date_and_gold_only():
    """GOLD f0edf099: Tin (44,151) and Nickel (15,646) were taken for gold by column position."""
    rows = _rows(containers.select_column(WIDE, "Gold"))
    assert rows[0] == ["date", "Gold ($/troy oz)"]
    assert rows[-1] == ["2026-11", "3821"] and rows[1] == ["1960-01", "35"]


def test_a_name_with_its_unit_or_a_comma_matches_too():
    assert _rows(containers.select_column(WIDE, "Gold ($/troy oz)"))[-1][1] == "3821"
    out = containers.select_column(WIDE, "Crude oil, Brent").decode().splitlines()
    assert out[0] == 'date,"Crude oil, Brent ($/bbl)"' and out[-1] == "2026-11,95.3"


def test_rows_without_a_number_are_left_out():
    rows = _rows(containers.select_column(WIDE, "Groundnut oil"))
    assert [r[0] for r in rows[1:]] == ["2026-10"]


def test_an_ambiguous_or_unknown_column_is_refused_with_the_names():
    with pytest.raises(containers.ContainerError, match=r"several columns: Crude oil, Brent.*Crude oil, WTI"):
        containers.select_column(WIDE, "Crude oil")
    with pytest.raises(containers.ContainerError, match=r"no column"):
        containers.select_column(WIDE, "Uranium")


def test_the_pink_sheet_takes_a_column_parameter_kept_off_the_url():
    src = sources.get("world_bank_pink_sheet")
    assert "column" in src.params and "column" in src.local_params
    assert src.params["column"].check("Crude oil,  Brent") == "Crude oil, Brent"
    with pytest.raises(ValueError):
        src.params["column"].check("../etc")


def test_the_direct_hint_names_the_commodity_column():
    hint = next(h for h in catalogue.direct_sources("gold price US dollars per troy ounce monthly")
                if h["source"] == "world_bank_pink_sheet")
    assert hint["call"]["args"]["params"] == {"column": "Gold"}
    brent = next(h for h in catalogue.direct_sources("Brent crude oil price") if h["source"] == "world_bank_pink_sheet")
    assert brent["call"]["args"]["params"] == {"column": "Crude oil, Brent"}
    plain = next(h for h in catalogue.direct_sources("commodity prices") if h["source"] == "world_bank_pink_sheet")
    assert plain["call"]["args"]["params"] == {}


def test_spx_05ef2566_start_zero_is_the_first_forecast_step():
    from prophet_agent.forecast import scenarios as sc
    out = sc.validate([{"name": "now", "probability": 0.1, "shift_pct": -5, "start": 0, "evidence": "web_research S1"}],
                      6, None, [100.0] * 6)
    assert out[0]["start"] == 1


def test_spx_05ef2566_a_fraction_written_as_index_points_is_refused_with_the_per_cent():
    """The lead sent shift -0.15 (index points) for 'a 15% level shift' on a level near 7,000, and it ran."""
    from prophet_agent.forecast import scenarios as sc
    with pytest.raises(ValueError, match=r"write shift_pct -15"):
        sc.validate([{"name": "recession", "probability": 0.117, "shift": -0.15, "evidence": "recession_probability step 9",
                      "reason": "A 15% level shift over the first 12 months"}], 6, None, [7000.0] * 6)


DATES = ["2026-06-30", "2026-07-31", "2026-08-31", "2026-09-30", "2026-10-31", "2026-11-30"]
CASH = [4.1, 4.35, 4.35, 4.6, 4.6, 4.83]


def test_rba_evaluator_figure_on_the_wrong_date_is_found():
    from prophet_agent.runtime import grounding
    reason = "The answer's latest value is wrong: the cash rate was 4.35% on 2026-11-30, not 4.83%."
    out = grounding.misdated_figures(reason, DATES, CASH)
    assert out == ["4.35 on 2026-11-30 (the series has 4.83 then; 4.35 is its value on 2026-07-31, 2026-08-31)"]


def test_a_right_figure_or_one_absent_from_the_series_is_not_flagged():
    from prophet_agent.runtime import grounding
    assert grounding.misdated_figures("4.83% on 2026-11-30 is the latest", DATES, CASH) == []
    assert grounding.misdated_figures("3.10% on 2026-11-30", DATES, CASH) == []          # not a misdating: a wrong number
    assert grounding.misdated_figures("2026-11: 4.83", DATES, CASH) == []
    assert grounding.misdated_figures("2026-11: 4.6", DATES, CASH)[0].startswith("4.6 on 2026-11")


def test_the_loop_answers_a_misdated_refusal_once_without_counting_it(monkeypatch):
    from prophet_agent.runtime import goal
    from prophet_agent.tools import fundamentals_tool as ft
    monkeypatch.setattr(ft, "_pack_input", lambda _p: {"dates": DATES, "history": CASH})
    history = [{"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"run_id": "p" * 32}}]
    verdict = {"reason": "Latest value wrong: 4.35% on 2026-11-30."}
    found = goal._misdated_rejection(verdict, history)
    assert found and "4.83" in found[0]
    history.append({"kind": "evaluation", "verdict": "not_met", "misdated": found, "missing": "x"})
    assert goal._misdated_rejection(verdict, history) == []
