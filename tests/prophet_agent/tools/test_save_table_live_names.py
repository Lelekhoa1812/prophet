"""Live approval turn 98ecc504 sent save_table with columns and table, and the call was refused.

The rows were already in the call. Keeping them is the same work as promoting a CSV an analysis run wrote.
A different unknown name is still refused.
"""
from __future__ import annotations

import importlib

import pytest

nt = importlib.import_module("prophet_agent.tools.notebook_tools")


class _Notebooks:
    def __init__(self):
        self.calls = []

    def promote(self, nid, run_id, file, name, description="", turn_id=None):
        self.calls.append({"run_id": run_id, "file": file, "name": name, "description": description})
        return {"name": name, "version": 1, "rows": 2, "columns": ["name", "value"]}


def _save(args):
    nb = _Notebooks()
    binding = nt.NotebookBinding(notebooks=nb, notebook_id="n1", turn_id="t1")
    return nt.make_save(binding)(args, "k"), nb


def test_save_table_keeps_the_live_inline_table_call():
    out, nb = _save({
        "columns": ["name", "value"],
        "name": "totals",
        "table": [{"name": "alpha", "value": 1}, {"name": "beta", "value": 2}],
    })
    assert out["name"] == "totals"
    assert nb.calls and nb.calls[0]["name"] == "totals"
    assert nb.calls[0]["run_id"]
    assert nb.calls[0]["file"]


def test_save_table_still_refuses_a_different_unknown_name():
    with pytest.raises(ValueError, match="unknown arguments"):
        _save({"run_id": "d" * 32, "file": "out/t.csv", "name": "t", "bogus": 1})
