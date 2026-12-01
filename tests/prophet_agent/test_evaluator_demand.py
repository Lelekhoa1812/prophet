"""An evaluator refusal that demands what the harness check already accepted does not stand (round 20261201-190738, SPX)."""
from __future__ import annotations

from prophet_agent.runtime import goal, prediction_quality

SPX_REASON = ("The evaluation requires a completed driver map with quantified, tested covariates for the equity_index domain "
              "(fundamentals_covered). Step 33 called driver_map record but the evidence does not show the driver map was "
              "accepted as satisfying this check.")


def _check(ok: bool):
    return lambda history, goal_text="": {"name": "fundamentals_covered", "ok": ok, "severity": "block", "detail": "x"}


def test_a_driver_map_demand_the_check_accepts_is_misapplied(monkeypatch):
    monkeypatch.setattr(prediction_quality, "check_fundamentals", _check(True))
    assert goal.fundamentals_demand_misapplied(SPX_REASON, [], "forecast the S&P 500")


def test_a_driver_map_demand_the_check_rejects_stands(monkeypatch):
    monkeypatch.setattr(prediction_quality, "check_fundamentals", _check(False))
    assert not goal.fundamentals_demand_misapplied(SPX_REASON, [], "forecast the S&P 500")


def test_a_refusal_that_names_another_gap_stands(monkeypatch):
    monkeypatch.setattr(prediction_quality, "check_fundamentals", _check(True))
    reason = SPX_REASON + " The forecast was also not produced at monthly grain."
    assert not goal.fundamentals_demand_misapplied(reason, [], "forecast the S&P 500")
    assert not goal.fundamentals_demand_misapplied("the band is wrong", [], "forecast the S&P 500")


def test_a_check_that_cannot_run_never_overrides(monkeypatch):
    def boom(history, goal_text=""):
        raise RuntimeError("x")
    monkeypatch.setattr(prediction_quality, "check_fundamentals", boom)
    assert not goal.fundamentals_demand_misapplied(SPX_REASON, [], "forecast the S&P 500")


def test_an_n_colon_tool_citation_names_the_call_even_when_the_number_is_off():
    history = [
        {"kind": "tool", "tool": "sandbox_python", "result": {"ok": True}},
        {"kind": "tool", "tool": "recession_probability", "result": {"probability": 0.109, "usable": True}},
        {"kind": "tool", "tool": "market_benchmark", "result": {"ok": True}},
    ]
    cited = prediction_quality._cited_calls("12:recession_probability (NFCI model 10.9%)", history)
    assert [c["tool"] for c in cited] == ["recession_probability"]
    assert prediction_quality._cited_calls("12:nothing_called (x)", history) == []


def test_the_league_backtest_sentence_is_written_from_the_stored_result():
    summary = [{"cut": c, "mae": m, "model": "history_market", "seasons": 5} for c, m in ((8, 8.16), (16, 7.29))]
    paired = [{"against": a, "cut": 16, "mae_gain_pct": 5.0, "seasons": 5, "wins": w}
              for a, w in (("last_season", 5), ("goals_only", 4), ("pace", 3))]
    history = [{"kind": "tool", "tool": "league_backtest", "result": {"ok": True},
                "full": {"summary": summary, "paired": paired}}]
    text = prediction_quality.add_stated_sentences("The table is below.", history, {"league_backtest_stated"})
    assert "7.29" in text and "after matchday 16" in text
    assert "last season's points in 5 of 5 seasons" in text and "goals-only rating in 4 of 5 seasons" in text
    assert prediction_quality.check_league_backtest_stated(text, history)["ok"]
