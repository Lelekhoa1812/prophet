"""Round 20261204-215931 (GOLD, partial_unverified): a source's quote with an ellipsis was split at the ellipsis, and the
second half was read as the answer's own total. The quoted source is the source's words, not a claim of the pack."""
from prophet_agent.runtime import grounding

SOURCE_LINE = ('- **invezz.com (2026-11-30):** "central banks bought 321 tonnes in the third quarter... Total purchases '
               'reached 675 tonnes in the first nine months of 2026, up 6% year on year" — confirms strong '
               'official-sector demand.')


def test_a_quoted_source_with_an_ellipsis_is_not_a_claimed_total():
    assert grounding.claimed_totals(SOURCE_LINE) == []


def test_the_answers_own_total_is_still_caught_after_a_quoted_source():
    answer = SOURCE_LINE + "\nThe pack total is 1,200 units over the horizon."
    assert grounding.claimed_totals(answer) == ["The pack total is 1,200 units over the horizon."]


def test_a_quoted_total_without_an_ellipsis_stays_quoted():
    line = '- **Bank (2026-11-30):** "Total purchases reached 675 tonnes in nine months." — strong demand.'
    assert grounding.claimed_totals(line) == []


def test_a_table_row_is_still_one_unit():
    row = "| Total | 1,200 | units |"
    assert grounding.claimed_totals(row) == [row]


def _series_file(tmp_path):
    p = tmp_path / "fred.csv"
    p.write_text("DATE,DGS10\n" + "".join(f"2026-11-{i:02d},{4 + i / 100}\n" for i in range(1, 21)))
    return p


def test_a_profile_shows_the_latest_values_of_a_downloaded_series(tmp_path):
    """Round 20261204-215931: a researcher downloaded a FRED file and could only see its first rows, so it could not state the
    current level. The profile now lists the last values of each column and the file's last rows."""
    from prophet_agent.sandbox import prophet_lib as pl
    out = pl.profile(_series_file(tmp_path))
    dgs = next(c for c in out["columns"] if c["name"] == "DGS10")
    assert dgs["last_values"] == ["4.18", "4.19", "4.2"]
    assert out["last_rows"][-1] == {"DATE": "2026-11-20", "DGS10": "4.2"} and len(out["last_rows"]) == pl.PROFILE_LAST_ROWS


def test_the_time_column_keeps_its_own_regularity_last_date(tmp_path):
    from prophet_agent.sandbox import prophet_lib as pl
    out = pl.profile(_series_file(tmp_path))
    date = next(c for c in out["columns"] if c["name"] == "DATE")
    assert date["last"].startswith("2026-11-20") and date["last_values"][-1] == "2026-11-20"


def test_inspect_data_says_it_shows_the_latest_values():
    from prophet_agent.tools.data_tools import INSPECT_DATA_SPEC
    assert "last" in INSPECT_DATA_SPEC["description"] and "downloaded" in INSPECT_DATA_SPEC["description"]


def test_a_repeated_call_names_the_tool_that_reads_its_earlier_result():
    """Round 20261204-215931: seven lanes re-sent a call they had made, four or five times each. The repeat note said "read that
    result there" and named no tool; it now names read_observation and the step."""
    from prophet_agent.runtime import goal
    history = [{"kind": "tool", "tool": "web_fetch", "args": {"url": "https://example.org/a"}, "result": {"text": "x"}}]
    obs = goal._repeat_obs("web_fetch", {"url": "https://example.org/a"}, history, 1)
    assert "was not run again" in obs["note"]
    assert "read_observation" in obs["note"] and "step 1" in obs["note"]
    assert "call read_observation" not in obs["note"]


def test_the_sub_agent_pivot_names_the_tool_that_reads_its_earlier_result():
    """Round 20261204-232717 (AURATE): nine repeat stops in one mission. The pivot note said "Read that result" and named no tool."""
    from prophet_agent.runtime import goal
    assert "read_observation" in goal.SUB_PIVOT_NOTE
    assert "call read_observation" not in goal.SUB_PIVOT_NOTE
    assert "Read that result" not in goal.SUB_PIVOT_NOTE
