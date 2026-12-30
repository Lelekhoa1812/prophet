"""The final check and the writer are told which forecast tools completed, sub-agents included.

Run of 30 December 2026: three backtests and a forecast pack completed in sub-agents, later sub-agents without those tools
reported them unavailable, and the answer said no backtest had run. The final check accepted it as an honest limit."""
from types import SimpleNamespace

from prophet_agent.runtime import goal as g


class _Store:
    def __init__(self, done: tuple[str, ...]):
        self.done = done

    def tool_results(self, _mission_id: str, tool: str) -> list:
        return [{"ok": True}] if tool in self.done else []


class _Brain:
    def __init__(self):
        self.messages: list = []

    def decide(self, messages, _schema, _name):
        self.messages = messages
        return {"verdict": "met", "reason": "ok", "answer": "a"}


def _ctx(*done: str):
    return SimpleNamespace(store=_Store(done), mission_id="m")


def _judged(ctx, depth: int = 0) -> str:
    brain = _Brain()
    g._judge_finish(ctx, brain, "Forecast the index", [], g.Memo(), "", {}, "0:1", depth, answer=None)
    return brain.messages[1]["content"]


def test_the_final_check_is_told_what_completed():
    text = _judged(_ctx("backtest_series", "forecast_report"))
    assert "completed in this mission" in text
    assert "backtest_series" in text and "forecast_report" in text and "timesfm_forecast" not in text


def test_nothing_is_said_when_no_forecast_tool_completed():
    assert "completed in this mission" not in _judged(_ctx())


def test_a_sub_agent_check_is_not_given_the_line():
    assert "completed in this mission" not in _judged(_ctx("backtest_series"), depth=1)


def test_the_writer_is_told_too():
    messages = g._compose_messages("Forecast the index", [], g.Memo(), "", "draft", ctx=_ctx("backtest_series"))
    assert "backtest_series" in messages[1]["content"] and "completed in this mission" in messages[1]["content"]
