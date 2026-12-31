"""Two advisory notes on a written answer (owner, 31 December 2026). Neither blocks.

Run of 30 December: an annual net-migration total (about 286,000 in the year to June 2026) was reported as "people per
quarter". The second note names a web address the run never read."""
from prophet_agent.runtime import contracts

ANNUAL = {"kind": "tool", "tool": "web_research", "args": {"query": "migration"}, "result": {"sources": [
    {"url": "https://www.abs.gov.au/releases/migration", "passages": [
        {"text": "Net overseas migration declined to approximately 286,000 people in the financial year ended June 2026."}]}]}}
QUARTERLY = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://stats.example.org/q"},
             "result": {"text": "Arrivals were 286,100 in the June quarter 2026, up on the March quarter."}}


def _notes(text: str, history: list, name: str) -> list[dict]:
    return [c for c in contracts.check_answer(text, history, goal="forecast net migration") if c["name"] == name and not c["ok"]]


def test_a_years_total_reported_per_quarter_is_noted():
    text = "Net overseas migration is forecast to remain near 285,000-295,000 people per quarter."
    found = _notes(text, [ANNUAL], "answer_period_matches_source")
    assert found and found[0]["severity"] == "note" and "285,000" in found[0]["detail"]


def test_the_same_figure_reported_as_a_years_total_is_not_noted():
    assert not _notes("Migration was about 286,000 people in the year to June 2026.", [ANNUAL], "answer_period_matches_source")


def test_a_figure_a_source_gives_for_a_quarter_is_not_noted():
    text = "About 286,000 people arrived per quarter."
    assert not _notes(text, [ANNUAL, QUARTERLY], "answer_period_matches_source")


def test_small_figures_and_rates_are_left_alone():
    history = [{"kind": "tool", "tool": "web_fetch", "args": {}, "result": {"text": "GDP rose 2.5 per cent in the year to June."}}]
    assert not _notes("Growth of 2.5 per cent a quarter is assumed.", history, "answer_period_matches_source")


def test_an_address_the_run_never_read_is_noted():
    text = "See https://www.abs.gov.au/releases/migration and https://invented.example.com/report-2026."
    found = _notes(text, [ANNUAL], "answer_links_were_read")
    assert found and found[0]["severity"] == "note"
    assert "invented.example.com" in found[0]["detail"] and "abs.gov.au" not in found[0]["detail"]


def test_an_address_read_in_another_form_is_not_noted():
    text = "Source: [ABS](http://abs.gov.au/releases/migration/)."
    assert not _notes(text, [ANNUAL], "answer_links_were_read")


def test_an_address_the_person_gave_is_not_noted():
    goal_history = [ANNUAL, {"kind": "ask_user", "answers": ["use https://mine.example.net/data please"]}]
    assert not _notes("Read from https://mine.example.net/data.", goal_history, "answer_links_were_read")


# The real run also held a search query and nearby prose naming a quarter next to the figure; neither is a source saying
# the figure is a quarter's.
NOISY = {"kind": "tool", "tool": "web_research", "args": {"query": "ABS net overseas migration September quarter 2026 286000"},
         "result": {"searched_queries": ["migration September quarter 2026 286000"], "sources": [{"passages": [
             {"text": "The quarterly release is due in March. Net overseas migration was 286,400 in the financial year."}]}]}}


def test_a_query_or_the_next_sentence_does_not_make_a_figure_quarterly():
    assert _notes("Net migration stays near 285,000 to 295,000 people per quarter.", [NOISY], "answer_period_matches_source")


def test_a_sources_figures_inside_a_sub_agent_report_count():
    nested = {"kind": "subagent", "evidence": [ANNUAL]}
    assert _notes("Migration runs at 286,000 people per quarter.", [nested], "answer_period_matches_source")


def test_a_long_run_of_digits_is_read_quickly():
    import time
    from prophet_agent.runtime import answer_facts
    start = time.time()
    answer_facts.yearly_totals_reported_shorter("x " + "7" * 40_000 + " y", [ANNUAL])
    assert time.time() - start < 1.0


def test_a_near_but_different_amount_is_not_taken_as_the_same_figure():
    history = [{"kind": "tool", "tool": "web_fetch", "args": {}, "result": {"text": "Exports in the year to June were 4,540."}}]
    assert not _notes("Exports averaged 4,500 per month.", history, "answer_period_matches_source")


def test_an_address_the_source_writes_with_an_entity_is_not_noted():
    history = [{"kind": "tool", "tool": "web_fetch", "args": {},
                "result": {"text": "Data at https://www.abs.gov.au/a?x=1&amp;y=2 today."}}]
    assert not _notes("See https://www.abs.gov.au/a?x=1&y=2 for the data.", history, "answer_links_were_read")


def test_no_history_is_not_a_crash():
    from prophet_agent.runtime import answer_facts
    assert answer_facts.unread_links("See https://a.example.com/x.", None, "") == ["https://a.example.com/x"]
