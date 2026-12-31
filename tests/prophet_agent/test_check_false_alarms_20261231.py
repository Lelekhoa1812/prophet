"""Two blocking checks that misfired on kept answers, found in the corpus review of 31 December 2026."""
from prophet_agent.runtime import contracts, driver_quality as dq

# Round 20261220-014420 (EPL): the negative bound of a Brier score difference was read as a Brier score of 0.060.
STORED = [{"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"models": {"dc": {"rps": 0.2153, "brier": 0.6012}}}}]


def _scores(text: str) -> bool:
    return all(c.get("passed") for c in contracts._scores_match(text, STORED))


def test_a_signed_difference_is_not_a_score():
    assert _scores("Dixon-Coles beat equal odds on RPS (mean diff −0.015, 95% CI [−0.026, −0.003]) and Brier (−0.032, [−0.060, −0.006]).")
    assert _scores("The RPS difference was -0.060 and the Brier difference +0.070.")


def test_a_wrong_score_is_still_blocked():
    assert not _scores("The Brier score was 0.412.")
    assert not _scores("The RPS was 0.19-0.41 across seasons.")       # a range is not a sign


# Round 20261215-153233 (GOLD): the headline index's percentile was compared with the sub-index named later on the line.
INDICES = [{"index": "gpr", "value": 119.04, "month": "2026-11", "percentile_10y": 0.59, "regime": "mid"},
           {"index": "gpr_acts", "value": 113.27, "month": "2026-11", "percentile_10y": 0.69, "regime": "high"},
           {"index": "epu_global", "value": 308.14, "month": "2026-11", "percentile_10y": 0.80, "regime": "high"},
           {"index": "epu_us", "value": 186.0, "month": "2026-11", "percentile_10y": 0.73, "regime": "high"}]
RISK = [{"kind": "tool", "tool": "risk_regime", "args": {}, "result": {"indices": INDICES}}]
LINE = ("- **Risk indices** (step 31): GPR 119 (59th percentile, mid regime), GPR-acts 113 (69th, high), global EPU 308 "
        "(80th, high), US EPU 186 (73rd, high).")


def _readings(line: str) -> list:
    return [f for f in dq._risk_findings(line, RISK) if f["kind"] == "reading"]


def test_each_index_on_a_line_is_read_with_its_own_figures():
    assert _readings(LINE) == []


def test_a_wrong_reading_among_several_is_still_found():
    assert _readings(LINE.replace("59th percentile, mid regime", "95th percentile, low regime"))
    assert _readings(LINE.replace("GPR-acts 113 (69th, high)", "GPR-acts 113 (regime low)"))
    assert _readings("GPR acts sub-index 113.3, regime mid.")


# Round 20261216-164623 (GOLD), the other way round: "Acts > threats for gold" later in the row made the check compare the
# acts sub-index with the threats reading, so a wrong regime passed.
def test_the_index_named_with_gpr_decides_not_a_later_word():
    rows = [*INDICES, {"index": "gpr_threats", "value": 101.0, "month": "2026-11", "percentile_10y": 0.57, "regime": "mid"}]
    history = [{"kind": "tool", "tool": "risk_regime", "args": {}, "result": {"indices": rows}}]
    row = "| | GPR acts sub-index | 113.3, 69th pctl, regime mid (same source) | Acts > threats for gold | Read, not tested |"
    assert [f for f in dq._risk_findings(row, history) if f["kind"] == "reading"]
    assert not [f for f in dq._risk_findings(row.replace("regime mid", "regime high"), history) if f["kind"] == "reading"]
