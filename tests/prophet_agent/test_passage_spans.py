"""Citation spans (roadmap item 8, Phase 1): each passage a research tool returns carries a span that names its exact
character range in the stored page text, so a citation can be checked against the page again."""
from prophet_agent.research.passages import select_passages, split_passages, with_spans

TEXT = (
    "The Reserve Bank of Australia kept the cash rate at 3.60 per cent on 4 November.\n\n"
    + "Background on monetary policy and the labour market. " * 30 + "\n\n"
    + "On 2 December the board lowered the cash rate by 25 basis points to 3.35 per cent.\n\n"
    + ("A long paragraph about inflation expectations and wage growth that keeps going. " * 40)
)
SHA = "a" * 64


def test_every_passage_is_an_exact_slice_of_the_stored_text():
    for q in (["cash rate"], ["inflation"], []):
        for p in select_passages(TEXT, q, k=6):
            assert TEXT[p["start"]:p["start"] + len(p["text"])] == p["text"], q


def test_split_passages_are_exact_slices_even_when_windowed():
    for p in split_passages(TEXT, size=200, overlap=40):
        assert TEXT[p.start:p.start + len(p.text)] == p.text


def test_a_span_names_the_hash_prefix_and_the_character_range():
    out = with_spans([{"text": "abc", "start": 10, "reason": "query"}], SHA)
    assert out[0]["span"] == "aaaaaaaaaaaa:10-13" and out[0]["end"] == 13
    assert out[0]["text"] == "abc" and out[0]["reason"] == "query"


def test_a_span_keeps_an_end_that_is_already_given():
    out = with_spans([{"text": "abc", "start": 10, "end": 13}], SHA)
    assert out[0]["span"] == "aaaaaaaaaaaa:10-13"


def test_no_page_hash_means_no_span_rather_than_an_unverifiable_one():
    out = with_spans([{"text": "abc", "start": 0}], "")
    assert out[0]["span"] is None


def test_a_span_resolves_back_to_its_passage_text():
    for p in with_spans(select_passages(TEXT, ["cash rate"], k=3), SHA):
        span_text = TEXT[int(p["span"].split(":")[1].split("-")[0]):int(p["span"].split("-")[1])]
        assert span_text == p["text"]


def test_a_table_span_names_the_page_hash_locator_and_row_range():
    from prophet_agent.tools.research_tools import _table_view
    tables = [{"index": 0, "columns": ["Year", "Rate"], "row_count": 12, "locator": "table[3]"}]
    out = _table_view(tables, SHA)
    assert out[0]["span"] == "aaaaaaaaaaaa:table[3]:0-12"
    assert out[0]["row_count"] == 12 and out[0]["locator"] == "table[3]"


def test_a_table_without_a_page_hash_has_no_span():
    from prophet_agent.tools.research_tools import _table_view
    out = _table_view([{"index": 0, "columns": ["a"], "row_count": 3, "locator": "table[0]"}], "")
    assert out[0]["span"] is None


def test_a_table_without_a_row_count_has_no_span():
    from prophet_agent.tools.research_tools import _table_view
    out = _table_view([{"index": 0, "columns": ["a"], "row_count": None, "locator": "table[0]"}], SHA)
    assert out[0]["span"] is None
