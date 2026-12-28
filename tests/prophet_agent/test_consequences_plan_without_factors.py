"""A consequences plan with no factors is named as thin. Code still adds no factor and starts no lane."""
from prophet_agent.runtime import research_plan


def test_a_consequences_plan_with_no_factors_is_named_as_thin():
    text = research_plan.block({
        "question_type": "consequences",
        "decision": "trace the transmission",
        "factors": [],
        "set_aside": [],
        "catalogue": "none",
        "place": "UK",
    })
    assert "no factors" in text.lower() or "listed no" in text.lower()
    assert "requirement" in text.lower()
    assert "Factor:" not in text
