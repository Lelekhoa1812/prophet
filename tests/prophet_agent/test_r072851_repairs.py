"""Regressions from the saved EPL answer in panel round 20261206-072851."""

from prophet_agent.runtime import contracts, goal, league_table


def _season_history():
    rows = [
        {"team": "Aston Villa", "current": 18, "expected_final": 53.4, "expected_position": 9.4,
         "final": {"p10": 45, "median": 53, "p90": 62}, "title": 0.0003, "top_places": 0.0562,
         "relegation": 0.0086},
        {"team": "Bournemouth", "current": 22, "expected_final": 59.9, "expected_position": 6.6,
         "final": {"p10": 51, "median": 60, "p90": 69}, "title": 0.0047, "top_places": 0.243,
         "relegation": 0.0009},
        {"team": "Brentford", "current": 21, "expected_final": 58.0, "expected_position": 7.2,
         "final": {"p10": 49, "median": 58, "p90": 67}, "title": 0.0036, "top_places": 0.1817,
         "relegation": 0.0011},
        {"team": "Arsenal", "current": 30, "expected_final": 81.2, "expected_position": 1.4,
         "final": {"p10": 73, "median": 81, "p90": 89}, "title": 0.691, "top_places": 0.991,
         "relegation": 0.0},
    ]
    rows.extend({"team": f"Club {i}", "expected_final": 50 - i, "title": 0.0} for i in range(7))
    result = {"teams": rows, "settings": {"market_weight": 1.0, "xg_weight": 1.0,
                                            "half_life_days": 365.0, "prior_sd": 0.5}}
    return [{"kind": "tool", "tool": "simulate_season", "args": {}, "result": result, "full": result}]


def test_round_072851_wrong_single_team_bullets_are_replaced_by_the_computed_table():
    answer = (
        "Selected outlook:\n"
        "- **Aston Villa** (selected): expected 58.4 points (50.0–67.0); title 0.9%; top-four 28.4%; relegation 0.0%\n"
        "- **Bournemouth** (selected): expected 52.1 points (44.0–61.0); title 0.2%; top-four 11.3%; relegation 0.0%\n"
        "- **Brentford** (selected): expected 48.3 points (40.0–57.0); title 0.1%; top-four 5.8%; relegation 0.0%"
    )
    history = _season_history()
    answer += "\n\n" + league_table.table_markdown(history)

    fixed = league_table.strip_team_tables(answer, history)

    assert "58.4" not in fixed and "52.1" not in fixed and "48.3" not in fixed
    assert "28.4%" not in fixed and "computed table below" in fixed
    assert league_table.HEADER in fixed and "| Aston Villa |" in fixed
    assert contracts._team_probabilities(fixed, history) == []
    assert "answer_team_probability" in goal.MECHANICAL_FIXES


def test_round_072851_wrong_market_weight_is_checked_and_repaired_from_simulation_settings():
    history = _season_history()
    answer = "The Dixon-Coles model used a half-life of 180 days and market weight 0.35."

    failures = [c for c in contracts.check_answer(answer, history) if not c["ok"]]
    setting_check = next(c for c in failures if c["name"] == "answer_sports_settings_match")
    assert "market_weight 0.35 (stored 1)" in setting_check["detail"]

    fixed = goal._mechanical_fixes(answer, history, failures)

    assert "market weight 1" in fixed and "half-life of 365 days" in fixed
    assert not [c for c in contracts.check_answer(fixed, history) if c["name"] == "answer_sports_settings_match" and not c["ok"]]
    assert "answer_sports_settings_match" in goal.MECHANICAL_FIXES


def test_round_072851_market_table_does_not_inherit_simulation_probability_context():
    history = _season_history()
    text = (
        "| Team | Title probability | Top-four probability |\n|---|---:|---:|\n| Arsenal | 69.1% | 99.1% |\n\n"
        "What event markets priced:\n\n| Outcome | Market price | Simulation |\n|---|---:|---:|\n"
        "| Arsenal | 72.5% | 69.1% |"
    )

    assert contracts._team_probabilities(text, history) == []
