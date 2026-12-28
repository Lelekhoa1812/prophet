"""Owner request 2026-12-28: loosen process gates that decide the next step, keep fact checks.

The stall notice still says the result already exists. It no longer orders a checklist item. Finish stays on offer after
a refused finish: the refusal text is the repair, and a repeated identical finish is a stall, not a schema ban.
"""
from prophet_agent.runtime import goal as G


def test_the_stall_notice_names_the_open_item_without_ordering_it():
    hist = [{"kind": "tool", "tool": "sandbox_python", "args": {"code": "print(1)"},
             "result": {"ok": True, "stdout": "1\n", "run_id": "a" * 32}, "step": 1},
            {"kind": "tool", "tool": "sandbox_python", "args": {"code": "print(1)  # b"},
             "result": {"ok": True, "stdout": "1\n", "run_id": "b" * 32}, "step": 2}]
    text = G._stall_notice(hist, "fit the forecast on the cleaned series")
    assert text is not None
    assert "already exists" in text
    assert "fit the forecast on the cleaned series" in text
    assert "must be done now" not in text
    assert "in order, one call each" not in text


def test_finish_stays_on_offer_after_a_refused_finish():
    class Brain:
        def __init__(self):
            self.actions = []
            self.notes = []

        def decide(self, messages, schema, purpose):
            self.actions.append(schema["properties"]["action"]["enum"])
            self.notes.append(messages[-1]["content"] if messages else "")
            return {"action": "call_tool", "tool": "web_search", "args": {}, "rationale": "close the gap"}

    refused = {"kind": "evaluation", "verdict": "not_met", "missing": "fix it"}
    tool = {"kind": "tool", "tool": "web_search", "args": {}, "result": {}}
    brain = Brain()
    G._decide_plan(brain, "g", {}, [tool, refused], G.Memo(), "", "", finish_now=False, out_of_calls=False)
    assert "finish" in brain.actions[0]
