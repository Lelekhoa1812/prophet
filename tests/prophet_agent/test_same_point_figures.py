"""Same-point figures: an answer that gives two different centre figures for the same month is a warning.

Motivation: the judge calibration found answers whose headline and body state different centre figures for one date, and
the judge read them as met. The check is deterministic, warns and never blocks, and uses the tolerance the owner set
(2026-12-19): figures within 0.5 percent of each other do not disagree.
"""
from __future__ import annotations

from prophet_agent.runtime import contracts


def _names(checks):
    return {c["name"]: c for c in checks}


def test_two_centre_figures_for_one_month_that_differ_by_more_than_half_a_percent_are_flagged():
    text = ("The forecast centres on $4,227 per troy ounce by November 2027.\n"
            "Headline: the centre for November 2027 is $4,300 per troy ounce.")
    out = contracts.same_point_disagreements(text)
    assert len(out) == 1
    assert out[0]["referent"] == "November 2027"
    assert sorted(out[0]["values"]) == [4227.0, 4300.0]


def test_figures_within_half_a_percent_do_not_disagree():
    # 4,468 against 4,457 is 0.25 percent apart: the owner's tolerance says that is not a contradiction.
    text = "The centre for December 2026 is 4,468.\nThe December 2026 centre is 4,457."
    assert contracts.same_point_disagreements(text) == []


def test_different_months_with_different_centres_are_not_a_disagreement():
    text = "The centre for December 2026 is $3,927. The centre for November 2027 is $4,227."
    assert contracts.same_point_disagreements(text) == []


def test_the_check_warns_and_does_not_block():
    text = ("The forecast centres on $4,227 by November 2027. The November 2027 centre is $4,300.")
    checks = _names(contracts.check_answer(text, [], goal=""))
    c = checks["answer_same_point_figures"]
    assert c["ok"] is False
    assert c["severity"] == "warn"
    assert c not in contracts.blocking(list(checks.values()))


def test_a_year_in_a_month_referent_is_not_read_as_a_figure():
    text = "The centre for December 2026 is 3,927."
    assert contracts.same_point_disagreements(text) == []


def test_a_percentage_band_is_not_read_as_a_centre_figure():
    # "a 10-90% range of $3,548 to $5,675": the 10 is the band's edge, not the centre.
    text = ("The forecast centres on $4,475 per troy ounce by November 2027, with a 10-90% range of $3,548 to $5,675.\n"
            "The November 2027 centre is $4,475.")
    assert contracts.same_point_disagreements(text) == []


def test_central_bank_is_not_a_centre_word():
    text = "Central bank buying fell in December 2026 to 6 tonnes. The December 2026 figure is 3,830."
    assert contracts.same_point_disagreements(text) == []


def test_table_rows_and_code_paths_are_not_prose_claims():
    text = ("| centre | December 2026 | 4,468 |\n"
            "- `out/forecast.json` — centre for December 2026 is 4,457\n"
            "The centre for December 2026 is 4,468.")
    assert contracts.same_point_disagreements(text) == []


def test_a_range_is_not_split_into_a_centre_figure():
    # "centres on 5,312-10,318": the centre is a range, not a point, so there is nothing to compare.
    text = ("The market centres on 5,312\u201310,318 (25.5% probability). "
            "The January 2027 median is 7,393.")
    assert contracts.same_point_disagreements(text) == []


def test_coverage_at_different_horizons_is_not_a_disagreement():
    text = ("The 12-step backtest band held 69% of outcomes.\n"
            "The 24-step backtest band held 80% of outcomes.")
    assert contracts.coverage_disagreements(text) == []


def test_coverage_at_the_same_horizon_that_differs_is_flagged():
    text = ("The 12-step backtest band held 69% of outcomes.\n"
            "The 12-step backtest coverage was 76.6%.")
    out = contracts.coverage_disagreements(text)
    assert len(out) == 1
    assert out[0]["referent"] == "12 steps"
    assert sorted(out[0]["values"]) == [69.0, 76.6]


def test_a_coverage_figure_without_a_horizon_is_not_paired():
    text = "The backtest band held 69% of outcomes. The backtest coverage was 76.6%."
    assert contracts.coverage_disagreements(text) == []


def test_a_list_of_models_with_their_own_coverage_is_not_paired():
    # One sentence, three models, three coverage figures at one horizon: they are not one figure stated twice.
    text = ("- Backtest over 94 origins (24-step horizon): drift had 74% 10-90 coverage; naive had 45% coverage; "
            "TimesFM had 59% coverage.")
    assert contracts.coverage_disagreements(text) == []


def test_two_probabilities_for_one_named_event_that_differ_are_flagged():
    text = ("The Fed cut scenario carries a 15% probability.\n"
            "The Fed cut scenario probability is 22%.")
    out = contracts.probability_disagreements(text)
    assert len(out) == 1
    assert out[0]["referent"] == "fed cut scenario"
    assert sorted(out[0]["values"]) == [15.0, 22.0]


def test_probabilities_for_different_events_are_not_paired():
    text = ("The rate hike scenario carries a 15% probability.\n"
            "The recession scenario probability is 22%.")
    assert contracts.probability_disagreements(text) == []


def test_the_same_probability_stated_twice_is_not_a_disagreement():
    text = ("The Fed cut scenario carries a 15% probability.\n"
            "The Fed cut scenario probability is 15%.")
    assert contracts.probability_disagreements(text) == []


def test_a_sentence_with_several_probabilities_is_not_paired():
    text = ("The Fed cut scenario carries a 15% probability and the recession scenario a 22% probability.\n"
            "The Fed cut scenario probability is 30%.")
    assert contracts.probability_disagreements(text) == []


def test_a_list_of_parallel_scenarios_with_one_generic_label_is_not_paired():
    # Three scenarios share the words "scenario shift" before their probabilities; that is a list, not one event stated thrice.
    text = ("Scenario: +8% shift, probability 6.6% (judgement).\n"
            "Scenario: +12% shift, probability 6.6% (judgement).\n"
            "Scenario: +5% shift, probability 6.6% (judgement).\n"
            "Scenario: +15% shift, probability 11.4% (model).")
    assert contracts.probability_disagreements(text) == []
