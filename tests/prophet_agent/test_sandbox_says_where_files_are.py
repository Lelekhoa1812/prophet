"""A cell that looks under /mnt/data is told where its files are.

Live inflation run (2026-12-24): the lead carried a CSV, globbed '/mnt/data/**', saw no files, and repeated the cell until the
run was written up.
"""
from __future__ import annotations

from prophet_agent.tools import sandbox_tool as st


def _run(code, tmp_path):
    data = tmp_path / "cpi.csv"
    data.write_text("a,b\n1,2\n", encoding="utf-8")
    res = st.make_run({"cpi.csv": data})({"code": code}, "0" * 8 + "ab" * 12 + str(abs(hash(code)))[:8].rjust(8, "0"))
    return st.observe(res)


def test_a_look_under_mnt_data_names_the_mounted_files(tmp_path):
    seen = _run("import glob\nprint(glob.glob('/mnt/data/**/*'))", tmp_path)
    assert "no /mnt/data" in seen["note"] and "in/cpi.csv" in seen["note"]


def test_a_cell_that_uses_its_own_paths_gets_no_note(tmp_path):
    seen = _run("print(open('in/cpi.csv').read())", tmp_path)
    assert "note" not in seen
