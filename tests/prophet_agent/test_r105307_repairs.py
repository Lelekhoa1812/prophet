"""Repairs from panel round 20261209-105307 (sha 0857c57), SPX 2ab20e21.

official_series saved 1,872 months of the S&P 500 at step 1. The state card listed only sandbox outputs, so after compaction
the lead lost the run id, downloaded FRED's ten years, resampled 2,608 daily closes to 121 months in a call that then failed
on a second save, and forecast those. The finish was refused for "a pasted preview" of the FRED file."""
from prophet_agent.runtime import contracts
from prophet_agent.runtime.goal import _state_card, _tool_saved_series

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


def test_the_state_card_lists_a_series_a_tool_saved():
    card = _state_card([OFFICIAL])
    assert "official_series sp500_monthly_long = {run_id: b820, file: out/series_official.json}" in card
    assert "1872 months" in card


def test_a_tool_that_read_a_source_does_not_list_it_as_saved():
    used = {"kind": "tool", "tool": "backtest_series", "args": {"source": {"run_id": "b820", "file": "x"}},
            "result": {"source": {"run_id": "b820", "file": "x"}}}
    assert _tool_saved_series([used]) == []


def test_a_short_forecast_beside_a_longer_official_series_names_the_official_source():
    got = contracts._series_shorter_than_file([OFFICIAL, DOWNLOAD, RESAMPLE, _forecast(121)])
    assert got is not None and got["name"] == "series_covers_download"
    text = str(got)
    assert "b820" in text and "out/series_official.json" in text and "fred_2.csv" not in text


def test_the_official_series_itself_passes():
    assert contracts._series_shorter_than_file([OFFICIAL, DOWNLOAD, _forecast(1872)]) is None


def test_an_aggregation_that_saved_before_failing_counts_as_aggregation():
    assert contracts._aggregated_in_sandbox([RESAMPLE]) is True
    assert contracts._series_shorter_than_file([DOWNLOAD, RESAMPLE, _forecast(121)]) is None


def test_a_failed_call_with_no_outputs_is_not_an_aggregation():
    bare = {**RESAMPLE, "result": {"ok": False, "returncode": 1, "run_id": "e1", "outputs": []}}
    assert contracts._aggregated_in_sandbox([bare]) is False


# ---------------------------------------------------------------- a refusal keeps the corrected call it ends with


class _FailingCtx:
    def __init__(self, exc: Exception):
        self.exc = exc

    def call(self, tool, args):
        raise self.exc


def test_a_long_refusal_reaches_the_lead_with_the_probabilities_that_fit():
    """GOLD 0f3b1d07: the 300-character cap cut 'Send the same scenarios with these probabilities: ...' mid-name, and the lead
    was refused five times for numbers it never saw."""
    from prophet_agent.runtime.goal import _act
    from prophet_agent.runtime.runner import ArgumentRejected
    msg = ("judgement probabilities are a prior with no scored record yet, so they are capped: at most 0.10 each and 0.25 "
           "together, and the base case keeps at least 0.50 after the market and model prices. Send the same scenarios with "
           "these probabilities: US recession 0.117; Fed easing cycle 0.25; Geopolitical escalation 0.0665; "
           "Central bank buying surge 0.0665.")
    assert len(msg) > 300
    obs = _act(_FailingCtx(ArgumentRejected(msg)), object(), "scenario_forecast", {})
    assert obs["rejected"] is True and obs["error"].endswith("Central bank buying surge 0.0665.")
    obs = _act(_FailingCtx(RuntimeError(msg)), object(), "scenario_forecast", {})
    assert obs["error"].endswith("Central bank buying surge 0.0665.")


def test_a_refusal_still_hides_a_key():
    from prophet_agent.runtime.goal import _act
    obs = _act(_FailingCtx(RuntimeError("bad key nvapi-" + "a" * 40 + " " + "x" * 600)), object(), "t", {})
    assert "nvapi-" not in obs["error"] and len(obs["error"]) > 300


# ---------------------------------------------------------------- "$37.7 bn" is the source's "$37.70bn"


def test_a_figure_with_a_spaced_bn_matches_the_sources_attached_bn():
    """GOLD 0f3b1d07: net inflow $37.70bn in the source, "$37.7 bn" in the answer; the mission ended partial_unverified."""
    from prophet_agent.runtime import grounding
    ev = [{"kind": "tool", "tool": "web_fetch", "args": {},
           "result": {"text": "Year to date net inflow | $37.70bn (UK $10.13bn, China $9.37bn)"}}]
    ans = "ETF flows: YTD 2026 net inflow $37.7 bn (World Gold Council, via Informist)."
    assert grounding.unverified(ans, ev, "gold") == []
    assert grounding.unverified("net inflow $41.2 bn", ev, "gold") == ["41.2 bn"]


def test_a_unit_after_a_space_is_still_not_a_scale():
    from prophet_agent.runtime import grounding
    assert grounding.figures("5 min and 12 km and 3 bnb") == ["5", "12", "3"]


# ---------------------------------------------------------------- concentration from the fund's own holdings file


def _holdings_workbook() -> bytes:
    import io

    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for row in (["Fund Name:", "State Street SPDR S&P 500 ETF Trust"], ["Ticker Symbol:", "SPY"], ["Holdings:", "As of 07-Dec-2026"], [],
                ["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held", "Local Currency"],
                ["APPLE INC", "AAPL", "037833100", "2046251", 8.17, "-", 178942846, "USD"],
                ["MICROSOFT CORP", "MSFT", "594918104", "2588173", 5.46, "-", 91047549, "USD"],
                ["NVIDIA CORP", "NVDA", "67066G104", "2379504", 5.07, "-", 296725200, "USD"], [],
                ["Before investing in a fund, consider its investment objectives, risks, charges and expenses."]):
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_the_spy_holdings_workbook_becomes_a_table_of_weights():
    import csv
    import io

    from prophet_agent.opendata import containers, sources
    src = sources.SOURCES["spy_holdings"]
    assert src.body_kind == "xlsx" and src.params == {} and src.licence_key == "ssga"
    rows = list(csv.reader(io.StringIO(containers.to_csv(_holdings_workbook(), "xlsx").decode())))
    assert rows[0][:5] == ["Name", "Ticker", "Identifier", "SEDOL", "Weight"]
    assert [r[0] for r in rows[1:4]] == ["APPLE INC", "MICROSOFT CORP", "NVIDIA CORP"]
    assert sum(float(r[4]) for r in rows[1:4]) == 18.7


def test_a_concentration_query_gets_the_holdings_source_and_the_family_names_it():
    from prophet_agent.opendata import catalogue
    from prophet_agent.research import driver_families as dfam
    for q in ("S&P 500 top 10 weight concentration 2026", "top-10 weight of the index", "Magnificent Seven weight in the S&P 500"):
        assert [h["source"] for h in catalogue.direct_sources(q)] == ["spy_holdings"], q
    assert catalogue.direct_sources("gold price outlook")[0]["source"] == "world_bank_pink_sheet"
    fam = next(f for f in dfam.DOMAINS["equity_index"]["families"] if f["key"] == "concentration_themes")
    assert "spy_holdings" in " ".join(fam["data"])


def test_probability_total_is_not_a_summed_level():
    from prophet_agent.runtime import grounding
    line = "- **Scenario probabilities**: Judgement probabilities capped at 1.3% each (total 2.6%) because no scored record exists;"
    assert grounding.claimed_totals(line) == []
    # a real total of the measure is still caught, even in a sentence that names a scenario
    assert grounding.claimed_totals("The total over the next 12 months is 52,000 dollars under the recession scenario.") != []


def _pack(tmp_path, monkeypatch, history):
    import json
    from prophet_agent.sandbox import runner
    monkeypatch.setattr(runner, "SANDBOX_ROOT", tmp_path)
    run_id = "a" * 32
    (tmp_path / run_id / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / run_id / "data" / "input.json").write_text(json.dumps({"history": history}))
    return [{"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"run_id": run_id, "forecast": {}}}]


def test_log_transformed_price_forecast_is_blocked(tmp_path, monkeypatch):
    from prophet_agent.runtime import contracts
    goal = "Find the S&P 500 index and forecast it for 2 years"
    obs = _pack(tmp_path, monkeypatch, [8.5, 8.7, 8.90194])
    # a value under 30 with nothing to say a log was taken (an index rebased to 1, say) is left alone
    assert contracts._forecast_in_logs(goal, obs) is None
    level = [{"kind": "tool", "tool": "official_series", "args": {}, "result": {"latest": ["2026-11: 7346.21"]}}]
    chk = contracts._forecast_in_logs(goal, level + obs)
    assert chk and chk["ok"] is False and chk["severity"] == "block"
    assert "natural log of about 7,3" in chk["detail"]             # exp(8.90194) is about 7,346
    obs10 = _pack(tmp_path, monkeypatch, [3.80, 3.85, 3.8661])      # log10(7,346)
    chk = contracts._forecast_in_logs(goal, level + obs10)
    assert chk and "base-10 log" in chk["detail"]
    named = _pack(tmp_path, monkeypatch, [8.5, 8.7, 8.90194])
    named[0]["args"] = {"source": {"run_id": "b" * 32, "file": "out/series_log.json"}}
    assert contracts._forecast_in_logs(goal, named)["ok"] is False


def test_level_price_forecast_passes_and_other_domains_are_left_alone(tmp_path, monkeypatch):
    from prophet_agent.runtime import contracts
    obs = _pack(tmp_path, monkeypatch, [7100.0, 7300.0, 7346.2])
    chk = contracts._forecast_in_logs("Find the S&P 500 index and forecast it for 2 years", obs)
    assert chk and chk["ok"] is True
    # an unemployment rate near 4 is a level, not a log
    obs = _pack(tmp_path, monkeypatch, [4.1, 4.2, 4.3])
    assert contracts._forecast_in_logs("Forecast Australia's unemployment rate", obs) is None
