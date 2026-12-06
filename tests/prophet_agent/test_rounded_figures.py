"""A whole number moved to a rounder figure is written as the evidence prints it (panel round 20261206-233057, SPX)."""
from prophet_agent.runtime.grounding import fix_rounded_figures, unverified

HIST = [{"kind": "tool", "tool": "forecast_report",
         "result": {"q10": [7105.2, 6137.2653], "q90": [7766.1, 10887.7151], "centre": [7424.3, 8105.4]}}]


def test_a_figure_rounded_to_the_nearest_ten_becomes_the_printed_figure_to_the_unit():
    text = "The 10-90% range is 6,137 to 10,890 at the last step."
    assert unverified(text, HIST, "S&P 500") == ["10,890"]
    fixed = fix_rounded_figures(text, HIST, "S&P 500")
    assert fixed == "The 10-90% range is 6,137 to 10,888 at the last step."
    assert unverified(fixed, HIST, "S&P 500") == []


def test_a_figure_with_two_printed_neighbours_is_left_to_the_check():
    hist = [{"kind": "tool", "result": {"q90": [10886.0, 10887.7, 7000.0]}}]
    text = "The top is 10,890."
    assert fix_rounded_figures(text, hist, "S&P 500") == text


def test_a_figure_far_from_anything_printed_and_one_without_trailing_zeros_are_left_alone():
    text = "The top is 11,500, the middle 8,111 and the low 1,234."
    assert fix_rounded_figures(text, HIST, "S&P 500") == text


def test_percentages_and_decimals_are_never_rewritten():
    hist = [{"kind": "tool", "result": {"p": 10887.7151}}]
    for text in ("up 10,890%", "about 10,890.5", "10,890k"):
        assert fix_rounded_figures(text, hist, "x") == text


def test_a_grounded_answer_is_returned_unchanged():
    text = "The range is 6,137 to 10,888."
    assert fix_rounded_figures(text, HIST, "S&P 500") == text
