"""A driver row whose figure its own cited source does not print is marked (owner, 31 December 2026). Nothing is refused.

Corpus review of 31 December: driver rows state figures such as a Fed funds rate of 4.33% while only the row's source, not its
figures, was ever checked."""
from prophet_agent.artifacts import fundamentals as art
from prophet_agent.runtime import impact_map as im

FETCH = {"kind": "tool", "tool": "web_fetch", "step": 1, "args": {"url": "https://fred.stlouisfed.org/series/FEDFUNDS"},
         "result": {"text": "FRED FEDFUNDS monthly average: 3.88 per cent in November 2026"}}
ELSEWHERE = {"kind": "tool", "tool": "web_fetch", "step": 2, "args": {"url": "https://example.test/markets"},
             "result": {"text": "Gold above 3,800 dollars: 54.0 per cent"}}


def _history(*signals, evidence="FRED FEDFUNDS monthly average"):
    findings = [{"family": f"monetary_{i}", "signal": s, "kind": "researched", "direction": "down", "effect": "lowers gold",
                 "evidence": evidence} for i, s in enumerate(signals)]
    record = {"kind": "tool", "tool": "driver_map", "step": 3, "result": {"coverage": {}},
              "args": {"action": "record", "target": "gold price", "findings": findings}}
    return [FETCH, ELSEWHERE, record]


def _rows(*signals, **kw):
    return im.impact_map_for(_history(*signals, **kw), "gold price")["factors"]


def test_a_figure_the_source_does_not_print_is_marked():
    row = _rows("Fed funds rate 4.33% in November 2026")[0]
    assert row["unfound"] == ["4.33%"]


def test_the_row_says_which_figures_no_call_of_the_run_prints():
    assert _rows("Fed funds rate 4.33% in November 2026")[0]["not_in_run"] == ["4.33%"]
    row = _rows("Support 54.0 per cent, rate 6.71%")[0]
    assert row["not_in_run"] == ["6.71%"] and "6.71%" in row["unfound"] and len(row["unfound"]) == 2, row
    cells = " ".join(art._factor_row(row))
    assert "not in the cited source: 54.0" in cells and "not found in this run: 6.71%" in cells, cells


def test_a_figure_only_another_call_prints_is_marked():
    assert _rows("Borrowing cut 54 billion dollars")[0]["unfound"]


def test_a_figure_the_source_prints_is_not_marked():
    assert _rows("Fed funds rate 3.88% in November 2026")[0]["unfound"] == []


def test_a_row_whose_source_is_not_found_is_left_to_the_existing_note():
    row = _rows("Fed funds rate 4.33%", evidence="a briefing nobody read")[0]
    assert row["traced"] is False and row["unfound"] == []


def test_the_document_table_says_so():
    row = _rows("Fed funds rate 4.33% in November 2026")[0]
    cells = " ".join(art._factor_row(row))
    assert "4.33%" in cells and "not found in this run" in cells
    assert "not found in this run" not in " ".join(art._factor_row(_rows("Fed funds rate 3.88%")[0]))


# Review, 31 December: a source that writes thousands with a space prints the figure.
def test_thousands_written_with_a_space_are_the_same_figure():
    spaced = {"kind": "tool", "tool": "web_fetch", "step": 1, "args": {"url": "https://example.test/output"},
              "result": {"text": "Mine output table: output 1 234 tonnes, stocks 5\u00a0678 tonnes"}}
    for signal in ("output 1,234 tonnes", "stocks 5,678 tonnes", "output 1 234 tonnes"):
        record = _history(signal, evidence="Mine output table")[-1]
        assert im.impact_map_for([spaced, record], "gold price")["factors"][0]["unfound"] == [], signal
