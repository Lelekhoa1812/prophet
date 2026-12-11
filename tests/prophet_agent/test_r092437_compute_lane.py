"""Round 20261212-092437 (EPL 4d91ef65): the lead sent a researcher lane to read football-data's E0.csv and return xG, shots and
goals per match for each club. A researcher has no sandbox: lane a1 repeated a fetch until it stalled and its successor a5
reported "no computation tool", 45 calls on a table one sandbox cell computes."""
from __future__ import annotations

from prophet_agent.research import driver_families as dfam
from prophet_agent.runtime import lanes

A1 = {"agent_type": "researcher", "name": "Chance quality xG",
      "task": "Research chance quality for 2026/27 Premier League clubs: expected goals (xG) for and against per match, shots and "
              "shots on target per match, xG difference, and any notable over/underperformance vs actual goals. Use "
              "football-data.co.uk 2026/27 results file (https://football-data.co.uk/mmz4281/2627/E0.csv) and any other public xG "
              "tables. Return a table with club, matches played, xG for, xG against, xG diff, goals for, goals against.",
      "deliverable": "CSV table with the above columns plus source and date for each club"}


class _Cfg:
    depth = 0


def _run(spec: dict):
    try:
        return lanes.run_lanes(None, None, {"action": "lanes", "rationale": "x", "lanes": [spec]}, {}, _Cfg(), "", [], None,
                               100_000)
    except AttributeError:      # past the brief checks, with no store: the brief was not refused
        return None


def test_a_researcher_lane_is_not_asked_to_compute_from_a_data_file():
    out = _run(dict(A1))
    assert out and len(out) == 1 and "cannot compute figures from a data file" in out[0]["error"]
    assert "agent_type analyst" in out[0]["error"] and "sandbox_python" in out[0]["error"]


def test_the_same_brief_for_an_analyst_is_not_refused():
    assert "cannot compute" not in str(_run({**A1, "agent_type": "analyst"}))


def test_a_brief_that_only_names_where_a_series_lives_is_not_refused():
    reading = {"agent_type": "researcher", "name": "Strength",
               "task": "Club strength over earlier seasons, so a hot start is not read as strength. Data: earlier seasons' results "
                       "(football-data.co.uk/mmz4281/<YYZZ>/E0.csv). Shots and shots on target per match. Find the newest dated "
                       "facts with their source URL."}
    assert "cannot compute" not in str(_run(reading))
    latest = {"agent_type": "researcher", "task": "Use the ABS labour force file (6202001.xlsx) to report the latest published "
                                                  "unemployment rate with its release date and URL"}
    assert "cannot compute" not in str(_run(latest))


def test_no_harness_brief_is_refused():
    goals = {"sports_league": "Research who can win the English Premier League in the 2026/27 season"}
    for dom in ("commodity", "currency", "equity_index", "general", "labour_market", "policy_rate", "precious_metal",
                "sports_league"):
        goal = goals.get(dom, "Forecast the target")
        plan = dfam.plan(goal, dom, 2026)
        briefs = list(dfam.lane_briefs(goal, plan["families"], plan.get("benchmarks") or []))
        briefs += [dfam.dimension_brief(goal, dom, d) for d, _ in dfam.dimension_gaps(dom, [])]
        briefs.append(dfam.size_brief(goal, dom, dfam.family_keys(dom)))
        for b in filter(None, briefs):
            assert not lanes._computes_from_file(b), (dom, b.get("name"))
