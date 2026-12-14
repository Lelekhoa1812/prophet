"""G2 harness: the fresh judgement pass hides the stored numbers, measures spread, and makes three passes per mission."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("judgement_spread", ROOT / "scripts" / "judgement_spread.py")
js = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(js)


def _entry() -> dict:
    scen = {"name": "RBA holds longer", "probability": 0.30, "probability_source": "judgement", "shift_pct": 5,
            "why": "STORED REASON that must not reach the model"}
    priced = {"name": "Market cut", "probability": 0.20, "probability_source": "market", "shift_pct": -3}
    return {"mission": {"goal": "Forecast the cash rate", "answer": {"evidence": [
        {"tool": "search_open_data", "result": {"datasets": ["A2"]}},
        {"tool": "scenario_forecast", "args": {"scenarios": [scen, priced]}, "result": {"ok": True}},
    ]}}}


class FakeBrain:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0
        self.messages = []

    def decide(self, messages, schema, name):
        self.calls += 1
        self.messages.append(messages)
        return self.replies.pop(0)


def test_prompt_hides_stored_probabilities_and_reasons():
    entry = _entry()
    brain = FakeBrain([{"scenarios": []}] * 3)
    js.measure(entry, brain)
    text = " ".join(m["content"] for m in brain.messages[0])
    assert "STORED REASON" not in text
    assert "0.30" not in text                    # the stored probability is not shown
    assert "RBA holds longer" in text            # the scenario name is given so it can be judged
    assert "Market cut" not in text              # priced scenarios are not judged, so not named


def test_scenario_call_is_left_out_of_the_evidence():
    text = js.evidence_text(_entry()["mission"]["answer"]["evidence"])
    assert "search_open_data" in text
    assert "scenario_forecast" not in text


def test_each_mission_makes_three_passes_and_reports_the_range():
    brain = FakeBrain([
        {"scenarios": [{"name": "RBA holds longer", "probability": 0.25, "shift_pct": 4}]},
        {"scenarios": [{"name": "RBA holds longer", "probability": 0.35, "shift_pct": 6}]},
        {"scenarios": [{"name": "RBA holds longer", "probability": 0.30, "shift_pct": 5}]},
    ])
    out = js.measure(_entry(), brain)
    assert brain.calls == js.REPEATS == 3
    row = out["spread"]["RBA holds longer"]
    assert row["stored_probability"] == 0.30
    assert row["probability_range"] == 0.10
    assert row["shift_pct_range"] == 2
    assert row["probability_passes"] == [0.25, 0.35, 0.30]


def test_spread_ignores_scenarios_the_pass_did_not_name():
    stored = [{"name": "A", "probability": 0.2, "shift_pct": 1}]
    out = js.spread([{"scenarios": [{"name": "B", "probability": 0.9, "shift_pct": 9}]}], stored)
    assert out["A"]["probability_passes"] == []
    assert out["A"]["probability_range"] is None
