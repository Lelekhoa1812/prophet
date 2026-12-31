"""The figure mark reads each source once, however many rows cite it (31 December 2026).

Motivation: the first version ran the whole figure check for every row, which rebuilds its index of the sources each time:
87 seconds for one large run's driver table against about 1 second without the mark.
"""
from __future__ import annotations

from prophet_agent.runtime import driver_quality as dq
from prophet_agent.runtime import grounding
from prophet_agent.runtime.prediction_quality import driver_state

SOURCE = {"kind": "tool", "tool": "web_fetch", "step": 1, "args": {"url": "https://example.test/rates"},
          "result": {"text": "Policy rate table: policy rate 3.88 per cent, support level 2,750 dollars."}}
OTHER = {"kind": "tool", "tool": "web_fetch", "step": 2, "args": {"url": "https://example.test/other"},
         "result": {"text": "Bond yield 4.33 per cent."}}


def test_each_source_is_read_once_for_all_the_rows_that_cite_it(monkeypatch):
    history = [SOURCE, OTHER]
    state = driver_state(history, "cash rate")
    rows = [(f"level 4.33% and 3.88% again {'x' * i}", "Policy rate table") for i in range(12)]
    rows.append(("level 6.71%", "Policy rate table"))
    reads: list[int] = []
    real = grounding.unverified

    def counted(answer, records, goal, today=None):
        if records:
            reads.append(len(records))
        return real(answer, records, goal, today)

    monkeypatch.setattr(grounding, "unverified", counted)
    out = dq.unfound_figures(rows, state, history, "cash rate")
    assert out[0] == (["4.33%"], []) and out[-1] == (["6.71%"], ["6.71%"]), out
    assert len(reads) <= len(history) and all(n == 1 for n in reads), reads


# Review, 31 December: a figure judged in one row's sentence does not excuse the same figure in another row.
def test_a_judgement_in_one_row_does_not_cover_another_rows_figure():
    history = [SOURCE, OTHER]
    rows = [("Mine survey shows 7.77% growth. Judgement: we expect 6,321 more jobs by year end.", "Policy rate table"),
            ("Jobs rose 6,321 last quarter.", "Policy rate table")]
    out = dq.unfound_figures(rows, driver_state(history, "cash rate"), history, "cash rate")
    assert out[1] == (["6,321"], ["6,321"]), out
