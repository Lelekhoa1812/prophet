"""Audit 2026-12-30: inspect_data shows duplicate and order facts, and the percent and dot flags from prophet_lib."""
from __future__ import annotations

from prophet_agent.sandbox import prophet_lib as pl
from prophet_agent.tools.data_tools import observe_inspect


def _inspect(path):
    return observe_inspect({"file": path.name, "profile": pl.profile(path), "run_id": "r1"})


def test_inspect_shows_duplicate_dates_and_an_issue_line(tmp_path):
    f = tmp_path / "dup.csv"
    f.write_text("date,value\n2026-01-01,1\n2026-01-02,2\n2026-01-02,3\n2026-01-02,4\n", encoding="utf-8")
    out = _inspect(f)
    date_line = next(c for c in out["columns"] if c.startswith("date:"))
    assert "duplicate_timestamps=2" in date_line
    assert any("2 rows share a date with an earlier row" in i for i in out["issues"]), out["issues"]


def test_inspect_shows_unsorted_dates_and_an_issue_line(tmp_path):
    f = tmp_path / "unsorted.csv"
    f.write_text("date,value\n2026-01-03,1\n2026-01-01,2\n2026-01-02,3\n", encoding="utf-8")
    out = _inspect(f)
    date_line = next(c for c in out["columns"] if c.startswith("date:"))
    assert "is_sorted=False" in date_line
    assert any("not in ascending order" in i for i in out["issues"]), out["issues"]


def test_inspect_is_quiet_about_clean_sorted_dates(tmp_path):
    f = tmp_path / "clean.csv"
    f.write_text("date,value\n2026-01-01,1\n2026-01-02,2\n2026-01-03,3\n", encoding="utf-8")
    out = _inspect(f)
    assert not any("share a date" in i or "ascending order" in i for i in out["issues"]), out["issues"]


def test_inspect_states_panel_duplicates_as_a_fact_not_an_error(tmp_path):
    # Several entities on the same dates: the repeats are legitimate, so the wording must not call them errors.
    f = tmp_path / "panel.csv"
    f.write_text("date,city,value\n2026-01-01,A,1\n2026-01-01,B,2\n2026-01-02,A,3\n2026-01-02,B,4\n", encoding="utf-8")
    out = _inspect(f)
    issues = [i for i in out["issues"] if "share a date" in i]
    assert issues and not any(w in issues[0].lower() for w in ("error", "invalid", "wrong", "must"))


def test_inspect_shows_percent_mix_and_dot_thousands_flags(tmp_path):
    f = tmp_path / "rates.csv"
    f.write_text("name,rate,code\na,5%,1.234\nb,6,2.500\nc,7%,7.400\n", encoding="utf-8")
    out = _inspect(f)
    rate = next(c for c in out["columns"] if c.startswith("rate:"))
    code = next(c for c in out["columns"] if c.startswith("code:"))
    assert "values_without_percent_sign=1" in rate
    assert "dot_could_be_thousands=3" in code


def test_inspect_shows_the_lone_comma_flag_too(tmp_path):
    f = tmp_path / "prices.csv"
    f.write_text('name,price\na,"1,234"\nb,"2,500"\nc,"7,400"\n', encoding="utf-8")
    price = next(c for c in _inspect(f)["columns"] if c.startswith("price:"))
    assert "comma_could_be_decimal=" in price
