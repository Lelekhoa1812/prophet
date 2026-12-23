"""Owner rule, 2026-12-23: only provable facts may block a finish or refuse a question. Wording and coverage judgements are advice.

Each test here was written first and failed on the old code. One block per item of the brief.
"""
from __future__ import annotations

import pytest

from prophet_agent.research import driver_families
from prophet_agent.runtime import contracts, goal, research_plan
from prophet_agent.runtime.runner import Runtime
from prophet_agent.runtime.store import Store


# ---------------------------------------------------------------- 1. an honest caveat is not an invented series

def test_an_honest_caveat_about_approximate_figures_is_advice_not_a_block():
    answer = "Approximate figures for 2026 are preliminary and will be revised when the statistics office publishes."
    check = contracts.check_answer_real_series(answer, "Forecast the monthly unemployment rate for 2027")
    assert check is not None and check["name"] == "answer_real_series" and check["ok"] is False
    assert check["severity"] == "note"
    assert contracts.blocking([check]) == []


def test_a_real_series_check_still_names_the_invented_data_in_its_detail():
    check = contracts.check_answer_real_series("The forecast uses simulated prices for the whole period.", "Forecast NVDA")
    assert check["detail"].count("simulated") >= 1


# ---------------------------------------------------------------- 2. a judged outside line is not deleted by phrase

def test_an_outside_line_the_judge_kept_is_not_deleted_for_saying_no_monthly_figures():
    answer = ("Answer.\n\n**Outside context**\n"
              "- **World Bank (worldbank.org, 2026-11-26):** \"unemployment rate of 2.22 per cent in the third quarter\" - "
              "no monthly figures.\n"
              "\n**What this forecast does not know**\n- policy shocks\n")
    out, n = goal.drop_stale_outside(answer, "2026-11-29")
    assert n == 0 and "World Bank" in out


def test_a_dated_outside_line_is_still_dropped_when_its_page_is_too_old():
    answer = ("Answer.\n\n**Outside context**\n"
              "- **ECB (ecb.europa.eu, 2020-01-08):** \"Monetary policy decisions are published at 14:15\".\n"
              "\n**What this forecast does not know**\n- policy shocks\n")
    out, n = goal.drop_stale_outside(answer, "2026-11-29")
    assert n == 1 and "ECB" not in out


# ---------------------------------------------------------------- 3. "market leader" is not a league position

def test_a_market_leader_option_does_not_need_a_standings_table():
    qs = [{"question": "Which supplier should we use?", "options": [
        {"label": "Acme Corp (market leader)", "description": "Supplier of parts"},
        {"label": "Beta Ltd", "description": "Lower cost"}]}]
    assert goal._option_figure_problems(qs, [], "Choose a supplier for the forecast") == []


def test_a_league_leader_option_still_needs_the_standings_first():
    qs = [{"question": "Who can win?", "options": [{"label": "Arsenal", "description": "Current leader"}]}]
    assert any("league position" in p for p in goal._option_figure_problems(qs, [], "Who can win the league?"))


# ---------------------------------------------------------------- 4. a lane is pinned by its status, not its prose

def test_a_lane_is_pinned_only_when_its_own_status_says_it_found_nothing():
    hist = [
        {"kind": "subagent", "name": "Odds", "status": "not_met", "answer": "No usable odds tables were retrieved.",
         "findings": [], "figures": []},
        {"kind": "subagent", "name": "Injuries", "status": "partial", "answer": "Confirmed injury lists were not found.",
         "findings": ["Two clubs confirmed"], "figures": []},
        {"kind": "subagent", "name": "Form", "status": "not_met", "answer": "No usable table; computed the form.",
         "findings": ["Form table computed"], "figures": [{"value": 1.2}]},
        {"kind": "subagent", "name": "Bots", "status": "failed", "reason": "HTTP 503", "answer": ""},
        {"kind": "subagent", "name": "NoStatus", "answer": "No usable pages."},
    ]
    assert {n for n, _ in goal.lane_gaps(hist)} == {"Odds", "Bots"}


def test_prose_alone_does_not_pin_a_lane():
    hist = [{"kind": "subagent", "name": "Market", "status": "partial", "answer": "Bot checks blocked every page."}]
    assert goal.lane_gaps(hist) == []


# ---------------------------------------------------------------- 5. the planner's catalogue decides the league backtest

@pytest.fixture()
def reset_catalogue():
    yield
    driver_families.choose("", None)


def test_a_league_word_in_a_ticket_question_does_not_force_a_league_backtest(reset_catalogue):
    g = "EPL ticket demand next season"
    research_plan.choose(g, {"catalogue": "none", "place": ""})
    assert goal._league_backtest_step(g, [], {"league_backtest": object()}) is None


def test_a_league_table_question_the_planner_marks_as_sports_gets_the_backtest(reset_catalogue):
    g = "Forecast the EPL final table"
    research_plan.choose(g, {"catalogue": "sports_league", "place": "England"})
    step = goal._league_backtest_step(g, [], {"league_backtest": object()})
    assert step is not None and step["args"] == {"league": "E0"}


def test_the_league_backtest_still_runs_once_per_mission(reset_catalogue):
    g = "Forecast the EPL final table"
    research_plan.choose(g, {"catalogue": "sports_league", "place": "England"})
    done = [{"kind": "tool", "tool": "league_backtest", "args": {}, "result": {"ok": True}}]
    assert goal._league_backtest_step(g, done, {"league_backtest": object()}) is None


# ---------------------------------------------------------------- 6. the place the plan names, and named countries beat state names

@pytest.fixture()
def no_choice():
    driver_families.choose("", None)
    yield
    driver_families.choose("", None)


def test_a_named_country_beats_an_ambiguous_state_name(no_choice):
    assert driver_families.place_of("house prices in Victoria, Canada") == "Canada"


def test_victoria_alone_and_victoria_australia_still_mean_australia(no_choice):
    assert driver_families.place_of("house prices in Victoria") == "Australia"
    assert driver_families.place_of("house prices in Victoria, Australia") == "Australia"


def test_the_strategist_place_field_is_used_as_given(no_choice):
    g = "house prices in Victoria, Canada"
    driver_families.choose(g, "housing", "Canada")
    assert driver_families.place_of(g) == "Canada"


# ---------------------------------------------------------------- 7. a budget or staffing goal is not a forecast by default

FORECAST_PHRASINGS = [
    "Forecast Vietnam unemployment for the next 6 months",
    "Predict the AUD/USD rate next quarter",
    "What will crude oil cost on average next month?",
    "How much will electricity demand grow over the next 3 years?",
    "Project the monthly gold price for next year",
    "Outlook for the Australian cash rate over the next year",
    "Forecast demand for council staff over the next two years",
    "What should I expect for next month's sales?",
    "Estimate the coming quarter's unemployment",
    "Where are interest rates going forward?",
    "How many will attend the next 12 matches?",
    "Expect for the next 4 weeks of retail sales",
    "Next 12 months of gas prices",
    "Forecast the 2027 EPL league table",
]

NON_FORECAST_PHRASINGS = [
    "Project budget of $2 million, with demand on council staff across three sites",
    "What is the current RBA cash rate?",
    "Summarise the council's staffing demand today",
    "Explain why unemployment rose last quarter",
    "Compare CPI across the last 5 years",
    "Show the budget for 2026 spending by department",
    "Which clubs are in the top four?",
    "Audit the expense claims for March",
    "Summarise the demand figures recorded in 2025",
    "Describe the public transport demand pattern across suburbs",
    "Tell me the history of the gold price since 1971",
    "Give the agenda for the next 3 council meetings",
]


@pytest.mark.parametrize("text", FORECAST_PHRASINGS)
def test_real_forecast_goals_still_plan_a_forecast_without_a_research_plan(text):
    assert goal._wants_forecast(text, {}) is True


@pytest.mark.parametrize("text", NON_FORECAST_PHRASINGS)
def test_budget_and_staffing_goals_are_not_forecasts_without_a_research_plan(text):
    assert goal._wants_forecast(text, {}) is False


def test_a_plan_decides_the_forecast_question_whatever_the_words():
    assert goal._wants_forecast("Forecast the next 12 months", {"question_type": "explain"}) is False
    assert goal._wants_forecast("Project budget of $2 million", {"question_type": "forecast"}) is True


# ---------------------------------------------------------------- 8. the checklist item names the agent; reading defaults to a researcher

def test_the_checklist_record_names_the_agent_for_its_step():
    assert goal._stuck_agent(("compare the forecast method with the simple baselines (backtest_series)", True, "", "modeler")) \
        == "modeler"
    assert goal._stuck_agent(("inspect the data (sandbox_python or inspect_data)", True, "", "analyst")) == "analyst"


def test_a_step_with_no_named_agent_goes_to_a_researcher_not_by_its_wording():
    assert goal._stuck_agent(("compare with the simple baselines (backtest_series)", True, "")) == "researcher"
    assert goal._stuck_agent(("compare with the simple baselines (backtest_series)", True, "", "not_a_type")) == "researcher"


def test_progress_items_carry_the_agent_that_does_them():
    items = {it["item"].split(" (")[0]: it for it in contracts.progress([], external=True)}
    inspect = next(it for it in items.values() if it["item"].startswith("inspect the data"))
    outside = next(it for it in items.values() if it["item"].startswith("outside context"))
    assert inspect.get("agent") == "analyst"
    assert outside.get("agent") == "researcher"


# ---------------------------------------------------------------- 9. "ask me" does not waive if_wrong

HIGH_NOT = "the person's call"


class _Brain:
    def __init__(self, plans):
        self.plans = list(plans)

    def decide(self, messages, schema, name):
        if name == "plan":
            return self.plans.pop(0)
        return {"verdict": "met", "reason": "enough", "answer": "ok"}


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "ask_me.sqlite")
    yield s
    s.close()


def _clubs(if_wrong=None):
    plan = {"action": "ask_user", "rationale": HIGH_NOT, "questions": [
        {"question": "Which clubs should I keep?", "header": "Clubs", "multiSelect": False,
         "options": [{"label": "Top 4", "description": ""}, {"label": "Top 6", "description": ""}]}]}
    if if_wrong is not None:
        plan["if_wrong"] = if_wrong
    return plan


def _finish():
    return {"action": "finish", "rationale": "done"}


def test_ask_me_in_the_goal_does_not_let_a_question_skip_if_wrong(store):
    mid = store.create_mission("Ask me which clubs to keep", {})
    program = goal.goal_program("Ask me which clubs to keep", {}, _Brain([_clubs(), _finish(), _finish(), _finish()]))
    out = Runtime(store, owner="r1").run(mid, program)
    refused = [h for h in out["result"]["evidence"] if str(h.get("error", "")).startswith("not asked: say in if_wrong")]
    assert refused and out["status"] == "completed"
    assert not [e for e in store.events(mid, 0) if e["kind"] == "question.opened"]


def test_ask_me_question_with_if_wrong_is_put_to_the_person(store):
    mid = store.create_mission("Ask me which clubs to keep", {})
    program = goal.goal_program("Ask me which clubs to keep", {},
                                _Brain([_clubs("the top-6 list changes which clubs are kept"), _finish()]))
    out = Runtime(store, owner="r1").run(mid, program)
    assert out["status"] == "waiting_user"


# ---------------------------------------------------------------- 10. a club's share is advice; a measured figure is still a block

def test_a_figure_attributed_to_a_club_by_wording_is_advice_not_a_block():
    sim = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"ok": True},
           "full": {"teams": [{"team": "Man City", "title": 0.222, "top4": 0.941, "relegation": 0.0}]}}
    checks = contracts._team_probabilities("Manchester City title probability 70%.", [sim])
    assert checks and checks[0]["name"] == "answer_team_probability"
    assert checks[0]["severity"] == "note" and contracts.blocking(checks) == []


def test_an_unmeasured_cycle_strength_still_blocks():
    scan = {"kind": "tool", "tool": "scan_series", "result": {"seasonality": {"strength": 0.0}}}
    checks = contracts._named_measures("A moderate annual cycle (strength 0.34).", [scan], None)
    assert checks and checks[0]["severity"] == "block"


def test_a_scottish_city_that_shares_its_name_with_an_australian_one_is_british():
    from prophet_agent.research import driver_families
    assert driver_families.place_of("House prices in Perth, Scotland") == "United Kingdom"
    assert driver_families.place_of("Unemployment in New South Wales") == "Australia"
