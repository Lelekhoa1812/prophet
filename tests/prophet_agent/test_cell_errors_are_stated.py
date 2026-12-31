"""The final check and the writer are told which calculations reported errors (owner, 31 December 2026).

Run of 30 December 2026 (AUD/USD): every significance test raised inside the cell, the cell caught it, printed the error and
finished ok, and the answer said which signals were significant, citing a file that was never written."""
from types import SimpleNamespace

from prophet_agent.runtime import goal as g

RUN_A, RUN_B = "a" * 32, "b" * 32
CAUGHT = {"ok": True, "run_id": RUN_A, "stdout": (
    "=== GRANGER CAUSALITY TESTS ===\n"
    "RBA_Cash -> AUDUSD, maxlag=1: ERROR - name 'grangercausalitytests' is not defined\n"
    "RBA_Cash -> AUDUSD, maxlag=3: ERROR - name 'grangercausalitytests' is not defined\n"
    "DXY: Granger test failed: unexpected keyword argument 'verbose'\n")}
CRASHED = {"ok": False, "run_id": RUN_B, "stdout": "",
           "stderr_tail": "Traceback (most recent call last):\n  File \"m.py\", line 3\nKeyError: 'observation_date'\n"}
CLEAN = {"ok": True, "run_id": "c" * 32, "stdout": "Standard error: 0.42\nMean absolute error: 1.3\nfailed rows 0\n"}


def _ctx(*cells):
    store = SimpleNamespace(tool_results=lambda _m, tool: list(cells) if tool == "sandbox_python" else [])
    return SimpleNamespace(store=store, mission_id="m")


def _judged(ctx, depth: int = 0) -> str:
    seen: list = []

    def decide(messages, _schema, _name):
        seen.extend(messages)
        return {"verdict": "met", "reason": "ok", "answer": "a"}

    g._judge_finish(ctx, SimpleNamespace(decide=decide), "Forecast", [], g.Memo(), "", {}, "0:1", depth, answer=None)
    return seen[1]["content"]


def _written(ctx) -> str:
    return g._compose_messages("Forecast", [], g.Memo(), "", "draft", ctx=ctx)[1]["content"]


def test_caught_errors_are_stated_to_the_check_and_the_writer():
    for text in (_judged(_ctx(CAUGHT)), _written(_ctx(CAUGHT))):
        assert "reported an error" in text
        assert f"run {RUN_A}" in text
        assert "name 'grangercausalitytests' is not defined" in text
        assert "unexpected keyword argument 'verbose'" in text
        assert "only where a cell printed or saved it" in text


def test_the_same_error_on_many_lines_is_stated_once_with_the_count():
    text = _judged(_ctx(CAUGHT, CAUGHT))
    assert text.count("is not defined") == 1
    assert "4 such lines" in text


def test_a_crashed_cell_is_stated_by_its_exception_line():
    text = _judged(_ctx(CRASHED))
    assert f"run {RUN_B}" in text and "KeyError: 'observation_date'" in text
    assert "Traceback" not in text


def test_error_measures_are_not_errors():
    text = _judged(_ctx(CLEAN))
    assert "reported an error" not in text


def test_a_sub_agent_check_is_not_given_the_line():
    assert "reported an error" not in _judged(_ctx(CAUGHT), depth=1)


def test_the_list_is_bounded_and_says_what_it_left_out():
    cells = [{"ok": True, "run_id": f"{i:032x}", "stdout": f"step failed: reason{chr(97 + i)}\n"} for i in range(20)]
    text = _judged(_ctx(*cells))
    assert text.count("step failed") <= g.CELL_ERRORS_SHOWN
    assert f"{20 - g.CELL_ERRORS_SHOWN} more" in text
    assert "reasont" in text          # the newest is kept (cells are read newest first)


# On the AUD/USD run's own cells, newer crashes pushed the caught significance-test errors off the list. A crash is visible
# to the model that ran the cell; an error caught inside a cell that finished ok is the one read past, so it comes first.
def test_caught_errors_come_before_newer_crashes():
    crashes = [{"ok": False, "run_id": f"{i:032x}", "stdout": "", "stderr_tail": f"KeyError: 'col{chr(97 + i)}'\n"}
               for i in range(20)]
    text = _judged(_ctx(CAUGHT, *crashes))       # the crashes are newer than the cell that caught its errors
    assert "name 'grangercausalitytests' is not defined" in text
    assert text.index("grangercausalitytests") < text.index("KeyError")


def test_a_help_listing_that_names_an_exception_class_is_not_an_error():
    """Live run of 31 December: help() output was stated to the writer as two calculation errors."""
    listing = ("class TableReadError(builtins.Exception)\n |  Methods inherited from builtins.BaseException:\n"
               " |  __reduce__(self) from builtins.BaseException\n |\n |  Data descriptors inherited from builtins.BaseException:\n"
               " |  Methods defined here from builtins.Exception:")
    assert g._cell_errors(_ctx({"ok": True, "run_id": "r1", "stdout": listing})) == ""
