"""Round 20261207-172038 (GOLD 1b61997d, SPX 8b981423): driver_map record calls were refused on the words the lead used for
the push on the target ("positive", "neutral") and on keys it always sends (goal, horizon, place). The industrial findings
of both missions were lost to those refusals."""
import pytest

from prophet_agent.tools import fundamentals_tool as ft


@pytest.mark.parametrize("word,expected", [("up", "up"), ("positive", "up"), ("negative", "down"), ("neutral", "none"),
                                           ("uncertain", "mixed"), ("down, rates fall on the cut", "down"), ("", "none")])
def test_direction_words_read_as_the_same_push(word, expected):
    assert ft._direction(word) == expected


def test_a_direction_that_names_no_push_is_still_refused():
    assert ft._direction("sideways") is None


def test_findings_read_positive_and_negative_directions():
    raw = [{"family": "inflation", "signal": "trimmed mean CPI 3.1%", "kind": "researched", "direction": "positive",
            "effect": "lifts rates", "evidence": "https://www.abs.gov.au/cpi"}]
    out = ft._findings(raw, "policy_rate")
    assert out[0]["direction"] == "up"


def test_record_ignores_the_keys_the_lead_always_sends():
    args = {"action": "plan", "target": "RBA cash rate, next 5 years", "goal": "x", "horizon": 12, "place": "AU"}
    out = ft._driver_map(args, "k")
    assert out is not None


def test_a_daily_download_resampled_to_monthly_is_not_a_paste():
    """Round 20261207-172038 (SPX 8b981423): 2609 daily rows resampled to 121 monthly points were blocked as a paste."""
    from prophet_agent.runtime import contracts
    obs = [
        {"kind": "tool", "tool": "download_web_data", "args": {"url": "https://fred.stlouisfed.org/x"},
         "result": {"ok": True, "row_count": 2609, "sandbox_file": "in/fred.csv"}},
        {"kind": "tool", "tool": "sandbox_python", "args": {"code": "df=pd.read_csv('in/fred.csv'); m=s.resample('M').last()"},
         "result": {"ok": True, "outputs": ["out/monthly.json"]}},
        {"kind": "tool", "tool": "timesfm_forecast", "args": {"source": {"run_id": "a" * 32}},
         "result": {"ok": True, "config": {"history_points": 121}}},
    ]
    assert contracts._series_shorter_than_file(obs) is None


def test_a_short_paste_of_a_download_is_still_blocked():
    from prophet_agent.runtime import contracts
    obs = [
        {"kind": "tool", "tool": "download_web_data", "args": {"url": "https://fred.stlouisfed.org/x"},
         "result": {"ok": True, "row_count": 2609, "sandbox_file": "in/fred.csv"}},
        {"kind": "tool", "tool": "timesfm_forecast", "args": {"source": {"run_id": "a" * 32}},
         "result": {"ok": True, "config": {"history_points": 13}}},
    ]
    got = contracts._series_shorter_than_file(obs)
    assert got is not None and got["name"] == "series_covers_download" and got["ok"] is False
