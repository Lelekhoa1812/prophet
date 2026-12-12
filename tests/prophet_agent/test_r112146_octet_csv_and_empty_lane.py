"""Panel round 20261212-112146 (AURATE).

1. rba.gov.au serves its statistical tables (statistics/tables/csv/f2-data.csv) as application/octet-stream. web_fetch
   refused every one as "not text", and two researcher lanes re-tried the addresses until they stalled. An octet-stream
   response at a .csv, .json or .txt address is read as that text file; an Excel or ZIP body behind the name is still refused.
2. Successor lane a18 finished twice with "No monthly financial conditions series ... have been retrieved", every criterion
   not_met and no figure or finding. The second refusal made it met with limits, and a met successor supersedes its
   predecessor, so a14's partial report was marked replaced by a report holding nothing. Such a lane now ends partial."""
import httpx
import pytest

from prophet_agent.research.fetch import fetch_page
from prophet_agent.research.netguard import HostThrottle, Robots
from prophet_agent.runtime import goal
from tests.prophet_agent.test_subagent_durability import ARGS, _run, store  # noqa: F401  (store is a fixture)

PUBLIC = "93.184.216.34"
CSV = "﻿F2 CAPITAL MARKET YIELDS\nTitle,Australian Government 3 year bond\n30-Nov-2026,4.12\n".encode()


def _fetch(tmp_path, monkeypatch, url, body, content_type="application/octet-stream"):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path / "cache"))

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": content_type}, content=body)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    resolver = lambda host, port: [PUBLIC]
    return fetch_page(url, client=client, resolver=resolver, robots=Robots(client=client, resolver=resolver),
                      throttle=HostThrottle(0.0), use_cache=False)


@pytest.mark.parametrize("url", ["https://www.rba.gov.au/statistics/tables/csv/f2-data.csv?v=2026-12-12-07-02-08",
                                 "https://www.rba.gov.au/statistics/tables/csv/F2-DATA.CSV"])
def test_an_octet_stream_csv_address_is_read_as_csv(tmp_path, monkeypatch, url):
    page = _fetch(tmp_path, monkeypatch, url, CSV)
    assert page.ok is True, page.note
    assert "Australian Government 3 year bond" in page.text and "4.12" in page.text


def test_an_excel_body_behind_a_csv_name_is_still_refused(tmp_path, monkeypatch):
    for magic in (b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):
        page = _fetch(tmp_path, monkeypatch, "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv",
                      magic + b"rest of a spreadsheet container")
        assert page.ok is False and "binary" in page.note


def test_an_octet_stream_at_another_address_is_still_not_text(tmp_path, monkeypatch):
    page = _fetch(tmp_path, monkeypatch, "https://www.rba.gov.au/statistics/tables/xls/f02hist.xls", CSV)
    assert page.ok is False and page.note.startswith("content type application/octet-stream is not text")


def test_a_declared_type_is_kept_whatever_the_suffix(tmp_path, monkeypatch):
    page = _fetch(tmp_path, monkeypatch, "https://example.org/report.csv", b"%PDF-1.7 ...", "application/pdf")
    assert page.ok is False and "PDF" in page.note


EMPTY = {"verdict": "not_met", "reason": "no series retrieved",
         "answer": "No monthly financial conditions series to November 2026 have been retrieved.",
         "criteria": [{"id": "C1", "status": "not_met", "evidence": "steps 1-2"},
                      {"id": "C2", "status": "not_met", "evidence": "steps 1-2"}],
         "figures": [], "findings": []}


def test_delivers_is_false_only_when_every_criterion_is_not_met_and_nothing_is_listed():
    assert goal._delivers(EMPTY) is False
    assert goal._delivers({**EMPTY, "findings": ["RBA tables are served as files"]}) is True
    assert goal._delivers({**EMPTY, "figures": [{"name": "3y", "value": "4.12"}]}) is True
    assert goal._delivers({**EMPTY, "criteria": [{"id": "C1", "status": "unavailable"}]}) is True
    assert goal._delivers({**EMPTY, "criteria": [{"id": "C1", "status": "met"}, {"id": "C2", "status": "not_met"}]}) is True
    assert goal._delivers({"verdict": "not_met", "answer": "S1 states the decision."}) is True     # no marks: not judged empty


def test_a_lane_whose_finishes_deliver_nothing_ends_partial_not_met(store):
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    finish = {"action": "finish", "rationale": "nothing more can be retrieved"}
    obs, _ = _run(store, [call, finish, finish], [EMPTY, EMPTY])
    assert obs["status"] == "partial", (obs["status"], obs.get("limits"))
    assert obs["answer"].startswith("PARTIAL REPORT") and "limits" not in obs


def test_the_same_lane_with_a_finding_is_still_met_with_limits(store):
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    finish = {"action": "finish", "rationale": "done"}
    found = {**EMPTY, "findings": ["S1 is the policy decision page"]}
    obs, _ = _run(store, [call, finish, finish], [found, found])
    assert obs["status"] == "met" and obs["limits"] == "no series retrieved"
