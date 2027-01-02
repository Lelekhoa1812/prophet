"""A cell that fails on a missing name is told the columns and keys of the data files it reads.

Motivation vs Logic
Motivation (panel round 20270102-112341): 56 of 158 failed cells were KeyError, 27 of them on 'home_team'. The cell guessed
a column name and the traceback did not say what the file holds.
Logic: on a KeyError, list the header of each CSV and the keys of each JSON file the program names (all mounted data files
when it names none). Nothing outside the run folder is read, and nothing is blocked. (Owner, 2 January 2027.)
"""
from __future__ import annotations

import pytest

from prophet_agent.tools import sandbox_tool

RUN = "a" * 32


def _trace(last):
    return f'Traceback (most recent call last):\n  File "program.py", line 2, in <module>\n{last}\n'


def _folder(tmp_path, monkeypatch, program, files):
    monkeypatch.setattr(sandbox_tool, "SANDBOX_ROOT", tmp_path)
    for name, text in files.items():
        path = tmp_path / RUN / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (tmp_path / RUN / "program.py").write_text(program, encoding="utf-8")


def _hint(last="KeyError: 'home_team'"):
    return sandbox_tool._error_hint({"run_id": RUN, "stderr": _trace(last), "stdout": ""})


def test_the_columns_of_the_named_files_are_listed(tmp_path, monkeypatch):
    _folder(tmp_path, monkeypatch, "d=pd.read_csv('in/carried/all.csv'); j=json.load(open('in/opp.json'))\n",
            {"in/carried/all.csv": "date,home,away\n1,2,3\n", "in/opp.json": '{"teams": [1], "ppg": {}}',
             "in/other.csv": "never,read\n"})
    hint = _hint()
    assert "'home_team'" in hint
    assert "in/carried/all.csv: date, home, away" in hint
    assert "in/opp.json: teams, ppg" in hint
    assert "other.csv" not in hint


def test_a_list_of_records_gives_the_record_keys(tmp_path, monkeypatch):
    _folder(tmp_path, monkeypatch, "json.load(open('in/m.json'))\n", {"in/m.json": '[{"Home": 1, "Away": 2}, {"Home": 3}]'})
    assert "in/m.json: a list of records with Home, Away" in _hint("KeyError: 'home'")


def test_a_program_that_builds_its_paths_gets_every_mounted_data_file(tmp_path, monkeypatch):
    _folder(tmp_path, monkeypatch, "pd.read_csv(f'in/{name}.csv')\n",
            {"in/x.csv": "a,b\n", "in/y.csv": '"c, d",e\n', "in/notes.txt": "skip\n"})
    hint = _hint()
    assert "in/x.csv: a, b" in hint and "in/y.csv: c, d, e" in hint and "notes.txt" not in hint


def test_the_list_is_bounded(tmp_path, monkeypatch):
    wide = ",".join(f"column_{i}" for i in range(200))
    _folder(tmp_path, monkeypatch, "", {f"in/f{i:02}.csv": wide + "\n" for i in range(40)})
    hint = _hint()
    assert "column_0" in hint and "column_60" not in hint
    assert len(hint) < 4000


def test_nothing_outside_the_run_folder_is_read(tmp_path, monkeypatch):
    (tmp_path / "secret.csv").write_text("SECRET_COLUMN\n")
    _folder(tmp_path, monkeypatch, "pd.read_csv('in/../../secret.csv'); pd.read_csv('out/link.csv')\n", {"in/a.txt": ""})
    (tmp_path / RUN / "out").mkdir()
    (tmp_path / RUN / "out" / "link.csv").symlink_to(tmp_path / "secret.csv")
    assert _hint() is None


@pytest.mark.parametrize("last", ["ValueError: 'home_team'", "TypeError: list indices must be integers"])
def test_only_a_missing_name_is_answered(tmp_path, monkeypatch, last):
    _folder(tmp_path, monkeypatch, "pd.read_csv('in/x.csv')\n", {"in/x.csv": "a\n"})
    assert _hint(last) is None


def test_the_saved_series_hint_still_comes_first(tmp_path, monkeypatch):
    _folder(tmp_path, monkeypatch, "json.load(open('in/s.json'))['values']\n", {"in/s.json": '{"series": [1]}'})
    assert _hint("KeyError: 'values'") == sandbox_tool.SERIES_SHAPE_HINT


def test_a_real_cell_is_told_its_columns(tmp_path, monkeypatch):
    from prophet_agent.sandbox import runner
    for module in (runner, sandbox_tool):
        monkeypatch.setattr(module, "SANDBOX_ROOT", tmp_path)
    data = tmp_path.parent / f"{tmp_path.name}.csv"
    data.write_text("date,home\n1,2\n")
    run = sandbox_tool.make_run({"m.csv": data})
    out = run({"code": "import pandas as pd\nprint(pd.read_csv('in/m.csv')['home_team'])"}, "d" * 32)
    assert "in/m.csv: date, home" in sandbox_tool.observe(out)["hint"]


def test_a_path_the_sandbox_redirects_to_a_carried_file_is_listed(tmp_path, monkeypatch):
    """Panel round 20270102-221321: 64 Gold cells opened in/carried/<run id>/out/<name>, which the sandbox reads as
    in/carried/<name>; the list looked for the path as written, found nothing and said nothing."""
    program = f"json.load(open('in/carried/{'b' * 32}/out/panel.json'))\npd.read_csv('out/s.csv')\n"
    _folder(tmp_path, monkeypatch, program, {"in/carried/panel.json": '{"gold": [1]}', "in/carried/s.csv": "Club,Pts\n"})
    hint = _hint("KeyError: 'date'")
    assert f"in/carried/{'b' * 32}/out/panel.json: gold" in hint
    assert "out/s.csv: Club, Pts" in hint


def test_a_real_cell_that_opens_a_run_id_path_is_told_its_columns(tmp_path, monkeypatch):
    from prophet_agent.sandbox import runner
    for module in (runner, sandbox_tool):
        monkeypatch.setattr(module, "SANDBOX_ROOT", tmp_path)
    (tmp_path / RUN / "out").mkdir(parents=True)
    (tmp_path / RUN / "out" / "panel.json").write_text('{"gold": [1]}')
    run = sandbox_tool.make_run()
    out = run({"code": f"import json\nprint(json.load(open('in/carried/{RUN}/out/panel.json'))['date'])",
               "carry": [{"run_id": RUN, "file": "out/panel.json"}]}, "d" * 32)
    assert "panel.json: gold" in sandbox_tool.observe(out)["hint"]
