"""The stall message names the calls that made the run stall (audit 2026-12-22)."""
from __future__ import annotations

from prophet_agent.runtime import goal as g


def _call(step, tool, result):
    return {"kind": "tool", "step": step, "tool": tool, "args": {"q": tool}, "result": result}


def test_two_calls_taking_turns_are_both_named():
    history = [_call(1, "sandbox_python", {"stdout": "rows 10"}), _call(2, "web_fetch", {"text": "page"}),
               _call(3, "web_research", {"sources": []}), _call(4, "web_fetch", {"text": "page"})]
    assert g._stalled(history, 3)
    label = g._stall_label(g._stalled_on(history, 3) or [history[-1]])
    assert "web_fetch" in label and "web_research" in label and "sandbox_python" not in label


def test_a_refused_delegation_is_named_as_the_delegation():
    history = [_call(1, "inspect_data", {"rows": 5})] + [
        {"kind": "delegate", "step": k, "error": "sub-agent limit reached"} for k in range(2, 2 + g.DELEGATE_REFUSALS_STALL)]
    assert g._delegate_loop(history)
    label = g._stall_label(g._stalled_on(history, 3))
    assert label.startswith("delegate") and "inspect_data" not in label


def test_the_same_call_repeated_is_named_once():
    history = [_call(k, "web_fetch", {"text": "page"}) for k in (4, 5, 6)]
    assert g._stall_label(g._stalled_on(history, 3) or [history[-1]]).startswith("web_fetch at step 4")
