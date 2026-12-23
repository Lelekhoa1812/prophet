"""Matching a delivered forecast's history to the downloaded column it came from, by its numbers. Synthetic figures only."""
import datetime as dt

import pytest

from prophet_agent.runtime import source_match as sm


def _monthly_csv(values, name="Level", start="2020-01"):
    lines = [f"date,{name}"]
    y, m = int(start[:4]), int(start[5:7])
    for v in values:
        lines.append(f"{y:04d}-{m:02d},{v}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return "\n".join(lines) + "\n"


LEVEL = [100.0 + 3.7 * i + (i % 5) * 1.3 for i in range(40)]      # not a plain line, so a shift cannot match by accident


def _cand(text, key="src_a", params=None, name="a.csv"):
    return {"key": key, "params": params or {"x": "1"}, "name": name, "table": sm.parse_table(text)}


def test_frequency_and_period_keys():
    assert sm.frequency([dt.date(2020, m, 1) for m in range(1, 7)]) == "monthly"
    assert sm.frequency([dt.date(2020, 1, 1) + dt.timedelta(days=7 * i) for i in range(6)]) == "weekly"
    assert sm.frequency([dt.date(2020, 3 * i + 1, 1) for i in range(4)]) == "quarterly"
    assert sm.period_key(dt.date(2026, 11, 30), "monthly") == "2026-11"
    assert sm.period_key(dt.date(2026, 5, 1), "quarterly") == "2026-Q2"
    assert sm.period_end("2026-Q2", "quarterly") == dt.date(2026, 6, 30)
    assert sm.period_end("2026-02", "monthly") == dt.date(2026, 2, 28)


def test_one_raw_column_is_the_source_and_its_last_value_and_date_are_the_last_observed():
    res = sm.match(LEVEL[-12:], [_cand(_monthly_csv(LEVEL), name="gold.csv")])
    m = res["match"]
    assert res["reason"] is None and m["column"] == "Level" and m["transform"] == "raw"
    assert m["date"] == "2023-04-01" and m["value"] == LEVEL[-1] and m["period"] == "2023-04"


def test_a_history_that_is_a_year_on_year_change_is_matched_by_recomputing_it():
    yoy = [(LEVEL[i] / LEVEL[i - 12] - 1) * 100 for i in range(12, len(LEVEL))]
    res = sm.match([round(v, 2) for v in yoy[-12:]], [_cand(_monthly_csv(LEVEL))])
    assert res["match"] is not None and res["match"]["transform"] == "yoy_pct" and res["reason"] is None


def test_two_downloads_that_both_reproduce_the_history_are_ambiguous_with_the_reason():
    a = _cand(_monthly_csv(LEVEL), key="src_a", name="a.csv")
    b = _cand(_monthly_csv(LEVEL), key="src_b", name="b.csv")
    res = sm.match(LEVEL[-8:], [a, b])
    assert res["match"] is None and "equally" in res["reason"]


def test_the_same_source_downloaded_twice_is_one_source_not_an_ambiguity():
    a = _cand(_monthly_csv(LEVEL), key="src_a", name="a.csv")
    a2 = _cand(_monthly_csv(LEVEL), key="src_a", name="a2.csv")
    assert sm.match(LEVEL[-8:], [a, a2])["match"] is not None


def test_a_file_that_is_not_the_history_is_not_chosen_even_if_it_is_the_only_other_file():
    other = [50.0 + 2.1 * i for i in range(40)]
    res = sm.match(LEVEL[-8:], [_cand(_monthly_csv(other), name="other.csv")])
    assert res["match"] is None and "no downloaded column reproduces" in res["reason"]


def test_a_history_too_short_to_prove_anything_is_refused():
    res = sm.match(LEVEL[:3], [_cand(_monthly_csv(LEVEL))])
    assert res["match"] is None and "too short" in res["reason"]


def test_quarterly_series_is_matched_by_its_own_period():
    q = [100.0 + 2.5 * i + (i % 3) * 0.9 for i in range(24)]
    lines = ["date,Rate"] + [f"{2020 + i // 4}-{(i % 4) * 3 + 1:02d}-01,{v}" for i, v in enumerate(q)]
    res = sm.match(q[-6:], [_cand("\n".join(lines) + "\n")])
    assert res["match"]["period"] == "2025-Q4" and res["match"]["frequency"] == "quarterly"


def test_column_values_refuse_a_year_on_year_over_a_gap():
    text = "date,Level\n2020-01,1\n2020-02,2\n2020-04,3\n2020-05,4\n2020-06,5\n2020-07,6\n2020-08,7\n2020-09,8\n2020-10,9\n2020-11,10\n2020-12,11\n2021-01,12\n2021-02,13\n"
    table = sm.parse_table(text)
    vals, _, _ = sm.column_values(table, "Level", "yoy_pct")
    # 2020-03 is missing, so no year-on-year figure can be recomputed: a lagged row would be a different month.
    assert all(v is None for v in vals)


def test_a_table_with_no_date_column_is_not_a_candidate():
    assert sm.parse_table("a,b\nx,1\ny,2\n") is None
