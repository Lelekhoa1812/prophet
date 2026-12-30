"""A series saved with a file name as its origin says how to fix it, when it is written and when it is refused.

Live, 30 December 2026 (three-region panel): a cell wrote provenance='qa_regions_synthetic.csv'. The forecast tool refused the
files with "needs origin: one of retrieved, user, synthetic", the run never found the fix, and two regions got no forecast."""
import pytest

from prophet_agent.sandbox import prophet_lib as pl
from prophet_agent.tools import series_io


def test_the_refusal_says_how_to_record_the_persons_file():
    with pytest.raises(ValueError) as err:
        series_io.check_provenance({"origin": "qa_regions_synthetic.csv"}, "South")
    text = str(err.value)
    assert "provenance={'origin': 'user', 'source_name': 'qa_regions_synthetic.csv'}" in text


def test_saving_with_an_unknown_origin_says_so_at_once(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    pl.save_series([1.0, 2.0, 3.0], "out/south.json", name="South", provenance="regions.csv")
    out = capsys.readouterr().out
    assert "forecast tools will refuse" in out and "'origin': 'user'" in out


def test_saving_with_a_known_origin_prints_no_note(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    pl.save_series([1.0, 2.0, 3.0], "out/south.json", name="South", provenance={"origin": "user"})
    assert "forecast tools will refuse" not in capsys.readouterr().out


def test_the_sandbox_copy_of_the_origin_words_matches_the_tools():
    assert set(pl.KNOWN_ORIGINS) == set(series_io.PROVENANCE_ORIGINS) | set(series_io.RETRIEVED_SYNONYMS)
