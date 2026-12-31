"""The answer written after too many refused finishes is judged as written (31 December 2026).

Motivation: panel rounds of 30 and 31 December. All 23 such answers were rewritten after the evaluator judged a draft, the
rewritten text was never judged, so the stated gap described the draft; 7 of them also quoted the evaluator's complaint.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime import goal as g
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

GOAL = "list three facts about the RBA"
GAP = "The written answer claims a completed simulation across every listed club but no simulation ran in this work."
NO = {"verdict": "not_met", "reason": GAP}
YES = {"verdict": "met", "reason": "three facts, each read from a source"}
REWRITE = ("## Findings\nThe RBA sets the cash rate. It meets eight times a year. It targets inflation.\n\n"
           "### Not settled\n" + GAP + " No second source was read.")


class Writer:
    def __init__(self, evals, text=REWRITE):
        self.evals, self.text, self.judged, self.written = list(evals), text, [], []

    def decide(self, messages, schema, name):
        if name == "plan":
            return {"action": "finish", "rationale": "done"}
        if name == "claim_check":
            return {"claims": [], "findings": []}
        self.judged.append(messages[-1]["content"])
        return self.evals.pop(0)

    def write(self, messages):
        self.written.append(messages[-1]["content"])
        return self.text


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "gap.sqlite")
    yield s
    s.close()


def _run(store, brain):
    tools = {"a": Tool("a", lambda args, key: {"ok": True}, idempotent=True)}
    mid = store.create_mission(GOAL, {})
    out = Runtime(store).run(mid, goal_program(GOAL, tools, brain, GoalConfig(max_iterations=12)))
    assert out["status"] != "failed", out
    return out["result"]


def test_a_rewritten_answer_that_passes_is_verified(store):
    brain = Writer([NO] * g.MAX_REJECTED_FINISHES + [YES])
    result = _run(store, brain)
    assert result["status"] == "met", result
    assert "Written answer to judge:\n## Findings" in brain.judged[-1], brain.judged[-1][-600:]


def test_a_rewritten_answer_that_fails_states_the_gap_found_in_it(store):
    brain = Writer([NO] * g.MAX_REJECTED_FINISHES + [{"verdict": "not_met", "reason": "only two facts are given"}])
    result = _run(store, brain)
    assert result["status"] == "partial"
    assert result["reason"] == "The analysis could not close this gap: only two facts are given"


def test_the_complaint_about_the_draft_is_not_left_in_the_answer(store):
    brain = Writer([NO] * (g.MAX_REJECTED_FINISHES + 1))
    result = _run(store, brain)
    assert "written answer claims" not in result["answer"], result["answer"]
    assert "No second source was read." in result["answer"] and "It targets inflation." in result["answer"]
    asked = brain.written[0]
    assert "Do not mention the review" in asked and "simulation" in asked


@pytest.mark.parametrize("text, kept", [
    ("### Not settled\n" + GAP, "## Findings"),
    ("The answer uses the TimesFM median for every month.", "TimesFM median"),
    ("The written answer to the question is that rates held.", "rates held"),
])
def test_only_quoted_complaints_are_taken_out(text, kept):
    out = g._without_review_talk("## Findings\n" + kept + "\n\n" + text, GAP)
    assert kept in out, out
    assert "claims a completed simulation" not in out and not out.rstrip().endswith("### Not settled"), out


# Review, 31 December: a sentence or table row that only shares the review's words is content, not a complaint.
@pytest.mark.parametrize("line", [
    "The answer rests on the monthly labour force survey from the Australian Bureau of Statistics.",
    "| Oct 2026 | 4.865 | The answer states the monthly labour force survey from the Australian Bureau of Statistics |",
    "Unemployment is read from the monthly labour force survey from the Australian Bureau of Statistics.",
])
def test_content_that_shares_the_reviews_words_is_kept(line):
    reason = ("The answer states the monthly labour force survey from the Australian Bureau of Statistics without saying "
              "which month it covers.")
    text = "## Findings\n" + line
    assert g._without_review_talk(text, reason) == text


# Panel round 20261231-221815 (EPL): the final judge read its earlier refusals among the evidence and gave one of them as the
# gap in the finished answer, which said the opposite. Owner, 1 January 2027: hide them from the final judge.
def test_the_final_judge_is_not_shown_its_earlier_refusals(store):
    clean = "## Findings\nThe RBA sets the cash rate. It meets eight times a year. It targets inflation."
    brain = Writer([NO] * g.MAX_REJECTED_FINISHES + [YES], text=clean)
    _run(store, brain)
    assert GAP in brain.judged[-2], "the judge of a draft still sees what was said before"
    assert GAP not in brain.judged[-1], brain.judged[-1]
    assert "Written answer to judge:\n## Findings" in brain.judged[-1]


def test_verdicts_folded_into_the_memory_are_hidden_too(store):
    memo = g.Memo("1. a({}) -> ok=True [step 1: read_observation pages the full result]\n"
                  '2. evaluation: {"missing":"no simulation ran"}\n3. finish: {"rationale":"done"}\n'
                  '4. blocked: {"reason":"x"}\n4. pivot: {"why":"rejected finishes: no simulation ran"}\n5. sub-agent a1 (researcher) done: three facts', 5)
    kept = g._memo_without_verdicts(memo)
    assert kept.covered == 5 and "no simulation ran" not in kept.text and "rationale" not in kept.text
    assert "ok=True" in kept.text and "sub-agent a1" in kept.text
    assert "no simulation ran" in memo.text, "the run's own memory is left as it was"


# Panel round 20270101-010427 (AURATE): the claim check of the final answer flagged a band no forecast returned, nothing
# rewrote it, and the answer reached the person with it. Owner, 1 January 2027: rewrite once more.
class Flagging(Writer):
    DRAFT = "## Findings\nThe RBA sets the cash rate. It meets 8 times a year."
    FIXED = "## Findings\nThe RBA sets the cash rate. It meets on a published calendar."

    def decide(self, messages, schema, name):
        if name == "claim_check":
            wrong = "It meets 8 times a year." in messages[-1]["content"].split("Written answer")[-1]
            claims = [{"quote": "It meets 8 times a year.", "source_or_agent": "the research", "verdict": "unrelated",
                       "why": "no source gives a count"}] if wrong else []
            return {"calculations": [], "claims": claims, "readings": []}
        return super().decide(messages, schema, name)

    def write(self, messages):
        self.written.append(messages[-1]["content"])
        return self.FIXED if "no source gives a count" in self.written[-1] else self.DRAFT


def test_a_figure_the_final_claim_check_flags_is_rewritten_before_the_judge_reads_it(store):
    brain = Flagging([NO] * g.MAX_REJECTED_FINISHES + [YES])
    result = _run(store, brain)
    assert "published calendar" in result["answer"] and "8 times" not in result["answer"], result["answer"]
    assert "published calendar" in brain.judged[-1] and "no source gives a count" not in brain.judged[-1]
    assert "no source gives a count" in brain.written[-1], "the writer is told what was flagged"


def test_nothing_is_rewritten_when_the_claim_check_flags_nothing(store):
    brain = Writer([NO] * g.MAX_REJECTED_FINISHES + [YES], text="## Findings\nThe RBA sets the cash rate.")
    _run(store, brain)
    assert len(brain.written) == 1, brain.written
