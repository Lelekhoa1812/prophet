"""The planner prompt advises how to forecast. It does not order the first step."""
from prophet_agent import prompts


def test_the_planner_does_not_order_the_first_forecast_step():
    text = prompts.current("planner").text
    assert "Begin with the thing itself" not in text
    assert "get it before you send anyone" not in text
    assert "Read `forecast_procedure` first" not in text
    assert "latest published value" in text
    assert "forecast_procedure" in text
