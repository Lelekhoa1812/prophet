"""A repeated step is named with what it gave, and a missing file it reported is stated (31 December 2026).

Motivation: panel rounds to 31 December. Repeat stops were reached by re-sent code cells; the stall message pointed at a
pointer entry, which carries no output, and a cell that had printed a missing file was re-sent unchanged.
"""
from __future__ import annotations

from prophet_agent.runtime import goal as g

CODE = {"code": "import pandas as pd\nprint(pd.read_csv('out/table.csv').head())"}
MISSING = {"kind": "tool", "tool": "sandbox_python", "args": CODE, "step": 4,
           "result": {"ok": True, "stdout": "FileNotFoundError: [Errno 2] No such file or directory: 'out/table.csv'\n"}}
FINE = {"kind": "tool", "tool": "sandbox_python", "args": CODE, "step": 4, "result": {"ok": True, "stdout": "rows 20\n"}}


def _run(first):
    history = [first]
    for step in (5, 6):
        obs = g._repeat_obs("sandbox_python", CODE, history, 1)
        history.append({**obs, "step": step})
    return history


def test_the_stall_names_what_the_repeated_call_gave():
    history = _run(FINE)
    label = g._stall_label(history[:0:-1], history)
    assert "which gave: rows 20" in label, label


def test_a_missing_file_is_stated_with_how_a_file_reaches_a_run():
    obs = g._repeat_obs("sandbox_python", CODE, [MISSING], 1)
    assert "No such file or directory: 'out/table.csv'" in obs["note"] and "carry" in obs["note"], obs["note"]
    history = _run(MISSING)
    assert "out/table.csv" in g._stall_label(history[:0:-1], history)


def test_a_call_with_no_missing_file_keeps_its_note():
    assert "carry" not in g._repeat_obs("sandbox_python", CODE, [FINE], 1)["note"]
    search = {"kind": "tool", "tool": "web_search", "args": {"query": "q"}, "step": 1,
              "result": {"results": ["No such file or directory"]}}
    assert "carry" not in g._repeat_obs("web_search", {"query": "q"}, [search], 1)["note"]


def test_ordinary_output_about_files_is_not_a_missing_file():
    for line in ("Loaded 12 series. 3 missing files were skipped and 9 were used.",
                 "No such file or directory (cold start), building it."):
        said = {**FINE, "result": {"ok": True, "stdout": line + "\n"}}
        assert "carry" not in g._repeat_obs("sandbox_python", CODE, [said], 1)["note"], line
