"""A question that asks the person for the forecast itself is refused (Mission 12 live run, 2026-12-04)."""
from prophet_agent.runtime.questions import estimate_question_problems, validate_for_goal


def _q(question, labels):
    return {"questions": [{"question": question, "header": "Range", "multiSelect": False,
                           "options": [{"label": lab, "description": "d"} for lab in labels]}]}


def test_the_live_question_is_refused():
    live = _q("What is the expected range for the RBA cash rate target for the next 6 months?",
              ["4.5% to 5.0%", "4.7% to 5.2%", "5.0% to 5.5%"])
    problems = estimate_question_problems(live)
    assert len(problems) == 1 and "estimate itself" in problems[0]
    assert problems[0] in validate_for_goal(live, "Forecast the RBA cash rate")


def test_legitimate_choices_are_not_refused():
    assert not estimate_question_problems(_q("Which forecast horizon do you want?", ["3 months", "6 months", "12 months"]))
    assert not estimate_question_problems(_q("Which source should the forecast use?", ["RBA F1 table", "ABS", "FRED"]))
    assert not estimate_question_problems(_q("Which confidence level should the range show?", ["80%", "90%", "Other"]))
    assert not estimate_question_problems(_q("Use the expected inflation series?", ["Yes", "No"]))
