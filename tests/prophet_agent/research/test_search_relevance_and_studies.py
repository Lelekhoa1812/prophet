"""A search answer is checked against the question whichever engine gave it, the study indexes fill a thin one, PDFs are read as
text, and no official series is added to a search nobody asked it for (mission FOURDAY, 2026-12-22)."""
import json

import pytest

import ddgs
from prophet_agent.research import fetch, pdf_text, search
from prophet_agent.research.rank import rank_hits
from prophet_agent.tools import research_tools as rt

Q = "Australian companies four day week trial results productivity"
JUNK = [{"title": "The Australian | Latest News", "href": "https://www.theaustralian.com.au", "body": "Headlines"},
        {"title": "Australia - Wikipedia", "href": "https://en.wikipedia.org/wiki/Australia", "body": "A country"}]


def good(n, host="example.org"):
    return [{"title": f"Four day week trial results {i}", "href": f"https://{host}/{i}", "body": "companies saw productivity rise"}
            for i in range(n)]


@pytest.fixture
def engines(monkeypatch, tmp_path):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path))
    monkeypatch.delenv("PROPHET_SEARCH_BACKENDS", raising=False)
    monkeypatch.setenv("PROPHET_FR_SEARCH", "off")
    search.reset_backend_health()
    plan, asked = {}, []

    def answer(backend):
        asked.append(backend)
        return plan.get(backend, [])

    class Fake:
        def text(self, query, **kw):
            return answer(kw["backend"])
        news = text

    monkeypatch.setattr(ddgs, "DDGS", Fake)
    monkeypatch.setattr(search, "_native_rows", lambda kind, query, backend, **kw: answer(backend))
    return plan, asked


def test_home_pages_from_any_engine_are_not_an_answer(engines):
    plan, _ = engines
    plan.update(bingweb=JUNK, yahoo=JUNK, google=JUNK, openalex=good(4))
    found = search.web_search(Q, backoff_s=0)
    assert [h.backend for h in found] == ["openalex"] * 4
    assert "yahoo: 2 results, none about the question" in found.diagnostics


def test_a_thin_answer_is_topped_up_and_a_full_one_stops(engines):
    plan, asked = engines
    plan.update(bingweb=good(1), bingnews=good(4, "news.example"))
    found = search.web_search(Q, backoff_s=0)
    assert len(found) == 5 and {h.backend for h in found} == {"bingweb", "bingnews"}
    assert asked == ["bingweb", "bingnews"]


def test_one_result_is_still_returned_when_no_engine_adds_to_it(engines):
    engines[0].update(yahoo=good(1))
    assert len(search.web_search(Q, backoff_s=0)) == 1


def test_studies_ask_only_the_study_indexes_and_news_never_does(engines):
    plan, asked = engines
    search.web_search(Q, kind="studies", backoff_s=0)
    assert asked == ["openalex", "europepmc", "crossref"]
    asked.clear()
    search.web_search(Q, kind="news", backoff_s=0)
    assert not set(asked) & {"openalex", "crossref", "europepmc"}


def test_openalex_rows_carry_the_abstract_in_word_order(monkeypatch):
    work = {"title": "Four days", "doi": "https://doi.org/1", "publication_date": "2025-01-02",
            "abstract_inverted_index": {"rose": [1], "Output": [0], "again": [2]},
            "best_oa_location": {"landing_page_url": "https://repo.example/1"}, "primary_location": None}
    monkeypatch.setattr(search, "_http_get", lambda url: json.dumps({"results": [work]}).encode())
    row = search._study_rows("x", "openalex", timelimit=None, max_results=5)[0]
    assert (row["body"], row["href"], row["date"]) == ("Output rose again", "https://repo.example/1", "2025-01-02")


def test_a_page_about_the_question_outranks_an_official_page_about_another():
    off = search.Hit(title="Births by day of week", url="https://www.ncbi.nlm.nih.gov/1", snippet="Australia")
    on = search.Hit(title="Four day week trial results", url="https://blog.example/1", snippet="Australian companies productivity")
    assert rank_hits([off, on], queries=[Q])[0].url == on.url


def _pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
             b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             b"<</Length %d>>stream\n" % len(stream) + stream + b"\nendstream", b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, at = b"%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj" % n + part + b"endobj\n"
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref


def test_a_pdf_is_read_as_text_with_its_page_marked(tmp_path):
    page = fetch._pdf_page("https://a.example/r.pdf", "https://a.example/r.pdf", _pdf("Grants follow population after a lag"), None,
                           status=200, use_cache=True, path=tmp_path / "p.json")
    assert page.ok and "[page 1]" in page.text and "Grants follow population after a lag" in page.text
    assert (tmp_path / "p.json").exists()


@pytest.mark.parametrize("body, stopped, why", [(b"%PDF-1.4 broken", None, "PDF not read"), (b"%PDF-1.4", "size", "stopped early")])
def test_an_unreadable_pdf_says_why_and_may_go_to_the_reader(body, stopped, why):
    page = fetch._pdf_page("https://a.example/r.pdf", "https://a.example/r.pdf", body, stopped, status=200, use_cache=False, path=None)
    assert not page.ok and why in page.note and fetch.reader_worthy(page.note)


def test_a_slow_pdf_is_given_up():
    assert "longer than" in pdf_text.read(_pdf("x"), timeout=0.001)["error"]


@pytest.fixture
def offline(monkeypatch, tmp_path):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path))
    monkeypatch.setattr(rt, "web_search", lambda q, **kw: search.SearchResult([]))
    read = []
    monkeypatch.setattr(rt, "fetch_page", lambda url: read.append(url) or fetch._failed(url, "HTTP 403"))
    return read


def test_the_words_of_a_question_never_pull_in_an_official_series(offline):
    out = rt.web_research_tool({"queries": ["four-day week labour force unemployment"]}, "k")
    assert offline == [] and out["family"] is None
    rt.web_research_tool({"queries": ["unemployment"], "family": "labour", "region": "Australia"}, "k")
    assert offline


def test_a_missing_region_costs_the_official_pages_not_the_search(offline, monkeypatch):
    asked = []
    monkeypatch.setattr(rt, "web_search", lambda q, **kw: asked.append(q) or search.SearchResult([]))
    out = rt.web_research_tool({"queries": ["electricity demand"], "family": "electricity"}, "k")
    assert asked == ["electricity demand"] and "give region" in out["family_note"]


def test_a_study_whose_page_is_refused_keeps_its_abstract(offline, monkeypatch):
    abstract = "The four day week trial found that productivity rose in most of the companies that took part. " * 3
    hit = search.Hit(title="A four day week trial", url="https://doi.org/1", snippet=abstract, date="2025-01-02", backend="openalex")
    monkeypatch.setattr(rt, "web_search", lambda q, **kw: search.SearchResult([hit]))
    source = rt.web_research_tool({"queries": ["four day week trial productivity"], "kind": "studies"}, "k")["sources"][0]
    assert source["note"].startswith("only the abstract was read") and source["passages"]
    assert fetch.resolve_span(source["passages"][0]["span"])["ok"]


@pytest.mark.parametrize("query,title,kept", [
    ("gold price", "Gold at record", True),
    ("Australian companies four day week trials", "Company trial of the four-day week in Australia", True),
    ("Australian companies four day week trials", "Visit Australia: holidays and maps", False),
    ("tỷ lệ thất nghiệp Việt Nam", "Việt Nam: tỷ lệ thất nghiệp quý 3", True),
    ("日本 インフレ率 見通し", "日銀の物価見通し", True),
])
def test_the_word_check_drops_only_pages_that_share_nothing_with_the_question(query, title, kept):
    from prophet_agent.research import search
    assert bool(search._on_topic([{"title": title, "href": "https://example.org/a", "body": ""}], query)) is kept
