"""A page can be read as far as it goes, and the links in its text can be followed (mission ELECTION, 2026-12-22)."""
import json

import pytest

import prophet_agent.tools.research_tools as rt
from prophet_agent.research.fetch import Page, article_links
from prophet_agent.tools import refuse_walled_hosts

BODY = "\n\n".join(f"Paragraph {i}. Labour support moved by {i} points in month {i}." + " More words follow here." * 20 for i in range(24))
HTML = """<html><body><nav><a href="/menu">Menu</a></nav><article><p>Support has moved. <a href="/docs/full.pdf">See the full breakdown
of voting intention here</a>.</p><p>Unrelated <a href="https://other.test/story#part">story</a> <a href="#top">top</a>
<a href="/docs/full.pdf">again</a></p></article><footer><a href="/privacy">Privacy</a></footer></body></html>"""


@pytest.fixture
def page(monkeypatch):
    p = Page(url="https://poll.test/a", final_url="https://poll.test/a", text=BODY, sha256="ab" * 32, ok=True, media="text/html",
             links=[{"url": "https://other.test/story", "text": "story", "around": "Unrelated story"},
                    {"url": "https://poll.test/docs/full.pdf", "text": "here", "around": "Full breakdown of voting intention here"}])
    monkeypatch.setattr(rt, "fetch_page", lambda url, **kw: p)
    return p


def test_links_in_the_text_are_kept_with_their_words_and_menus_are_not():
    links = article_links(HTML, "https://poll.test/a")
    assert [link["url"] for link in links] == ["https://poll.test/docs/full.pdf", "https://other.test/story"]
    assert "full breakdown" in links[0]["text"] and "Support has moved" in links[0]["around"]


def test_asking_for_more_of_a_page_gives_more_of_it(page):
    few = rt.web_fetch_tool({"url": page.url, "queries": ["Labour support", "voting intention breakdown"]}, "k")
    many = rt.web_fetch_tool({"url": page.url, "queries": ["Labour support"], "max_chars": 20000}, "k")
    assert len(few["passages"]) == 4 and len(many["passages"]) > 15 and "start 0" in few["read_on"]
    assert few["links"][0]["url"].endswith("full.pdf"), "the link nearest the question comes first"


def test_the_running_text_can_be_read_to_the_end_without_a_gap(page):
    text, start = "", 0
    for _ in range(20):
        seen = rt.observe(rt.web_fetch_tool({"url": page.url, "start": start, "max_chars": 20000}, "k"))
        assert seen["start"] == start and len(json.dumps(seen)) < rt.OBSERVE_CHARS + 500
        text += seen["text"]
        if not seen["text_truncated"]:
            break
        start = seen["next_start"]
    assert text == BODY


def test_only_reads_that_bring_nothing_new_count_towards_the_refusal(page):
    fetch = refuse_walled_hosts(rt.web_fetch_tool)
    for i in range(5):
        fetch({"url": page.url, "start": i * 1000, "max_chars": 1000}, f"k{i}")
    ask = {"url": page.url, "queries": ["month 3"]}
    for i in range(3):
        fetch(ask, f"q{i}")
    with pytest.raises(ValueError, match="nothing new.*start"):
        for i in range(3):
            fetch(ask, f"r{i}")
    assert fetch({"url": page.url, "start": 9000}, "s")["text"], "the rest of the page can still be read"


@pytest.mark.parametrize("note,tries", [("HTTP 502", 2), ("HTTP 404", 1), ("HTTP 403", 1)])
def test_a_server_error_is_given_a_second_try_and_a_missing_page_is_not(monkeypatch, note, tries):
    """ONS answered 502 once (2026-12-22) and its wages page was closed to every researcher for the rest of the mission."""
    asked = []
    monkeypatch.setattr(rt, "fetch_page", lambda url, **kw: asked.append(url) or Page(url=url, final_url=url, note=note, ok=False))
    fetch = refuse_walled_hosts(rt.web_fetch_tool)
    for i in range(tries):
        fetch({"url": "https://stats.test/wages"}, f"k{i}")
    with pytest.raises(ValueError, match=f"already answered {note}"):
        fetch({"url": "https://stats.test/wages"}, "last")
    assert len(asked) == tries
