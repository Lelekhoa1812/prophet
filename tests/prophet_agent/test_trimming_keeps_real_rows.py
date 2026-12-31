"""Trimming a sub-agent's report removes the rows that state an unprinted figure, not every row sharing a value.

Motivation vs Logic
Motivation (panel round 20270101-024033, EPL): a sub-agent's standings table had 20 rows; the download had printed the first
five. All 20 rows reached the lead removed, because the downloaded rows were never read as a table and a flagged "18" in an
invented row also removed every real row that said 18. The lead reread the empty report and stalled.
Logic: a downloaded table's rows are read, a club written with its rank is recognised, and a figure that is wrong only for
its row removes that row alone.
"""
from __future__ import annotations

from prophet_agent.runtime import grounding
from prophet_agent.runtime import table_cells as tc
from prophet_agent.runtime.goal import _leave_out_rejected

COLUMNS = ["Team", "Played", "Won", "Points"]
DOWNLOAD = {"kind": "tool", "tool": "download_web_data", "args": {},
            "result": {"columns": COLUMNS, "first_rows": [["1 Arsenal", "18", "12", "41"],
                                                          ["2 Liverpool", "18", "9", "33"]]}}
# The new season's page: every club on nought. It is the only other table that names Chelsea.
BLANK = {"kind": "tool", "tool": "web_fetch", "args": {},
         "result": {"text": "| Team | Played | Won | Points |\n|---|---|---|---|\n| Arsenal | 0 | 0 | 0 |\n"
                            "| Liverpool | 0 | 0 | 0 |\n| Chelsea | 0 | 0 | 0 |\n"}}
HISTORY = [DOWNLOAD, BLANK]
REPORT = ("The table is after 18 matches.\n\n"
          "| Pos | Club | Played | Won | Points |\n|---|---|---|---|---|\n"
          "| 1 | Arsenal | 18 | 12 | 41 |\n"
          "| 2 | Liverpool | 18 | 9 | 33 |\n"
          "| 3 | Chelsea | 18 | 6 | 24 |")


def test_downloaded_rows_are_read_as_printed_cells():
    assert tc.mismatches("| Club | Played | Points |\n|---|---|---|\n| Arsenal | 18 | 41 |", HISTORY) == []


def test_only_the_row_with_the_unprinted_figures_is_removed():
    obs = {"answer": REPORT, "evidence": HISTORY, "task": "give the table", "findings": ["18 matches have been played"]}
    _leave_out_rejected(obs, grounding.unverified(REPORT, HISTORY, ""))
    shown = obs["answer"].split("[Left out")[0]
    assert "| 1 | Arsenal | 18 | 12 | 41 |" in shown and "| 2 | Liverpool | 18 | 9 | 33 |" in shown, obs["answer"]
    assert "Chelsea" not in shown, obs["answer"]
    assert "after 18 matches" in shown, "18 is printed: a sentence stating it stays"
    assert obs["findings"] == ["18 matches have been played"]


def test_a_figure_no_call_printed_still_removes_its_sentence():
    text = "Arsenal lead. They have 97 goals."
    obs = {"answer": text, "evidence": HISTORY, "task": "", "findings": []}
    _leave_out_rejected(obs, grounding.unverified(text, HISTORY, ""))
    assert "97" not in obs["answer"].split("[Left out")[0] and "Arsenal lead." in obs["answer"]


# The S&P report of round 20270101-010427: the sub-agent mistyped rows its cell had printed correctly. Trimming removed them
# and the lead, left without the real values, wrote that only two of the five rules were tested.
PRINTED = {"kind": "tool", "tool": "sandbox_python", "args": {"code": "run()"},
           "result": {"ok": True, "stdout": "rule  h  rmse\nRW  24  788.1\nRWD  24  549.9\n"}}
TYPED = ("Five rules were run.\n\n| Rule | Horizon | RMSE |\n|---|---|---|\n| RW | 24 | 788.1 |\n| RWD | 24 | 683.2 |")


def test_a_report_with_rows_removed_shows_what_its_calls_printed():
    obs = {"answer": TYPED, "evidence": [PRINTED], "task": "", "findings": []}
    _leave_out_rejected(obs, grounding.unverified(TYPED, [PRINTED], ""))
    assert "683.2" not in obs["answer"].split("[Left out")[0]
    assert "RWD  24  549.9" in obs["answer"], obs["answer"]


def test_nothing_is_attached_when_nothing_was_removed():
    obs = {"answer": "RW has 788.1.", "evidence": [PRINTED], "task": "", "findings": []}
    _leave_out_rejected(obs, grounding.unverified("RW has 788.1.", [PRINTED], ""))
    assert obs["answer"] == "RW has 788.1."
