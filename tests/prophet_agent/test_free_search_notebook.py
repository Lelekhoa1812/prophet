"""A notebook can keep its missions off the owner's paid search keys, so an all-day loop does not spend the day's allowance."""
from __future__ import annotations

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.research import freerouter, keyed, search
from prophet_agent.tools import default_tools
from prophet_agent.tools import research_tools
from prophet_agent.usage import CURRENT_RUN, run_scope


def _with_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(freerouter, "_env", lambda: {"EXA_API_KEY": "exa-1"})
    monkeypatch.setattr(keyed, "_budget_path", lambda: tmp_path / "keyed.json")
    keyed.reset()


def test_a_free_run_is_offered_no_paid_engine_and_other_runs_are(monkeypatch, tmp_path):
    _with_keys(monkeypatch, tmp_path)
    keyed.free_only("loop-run", True)
    with run_scope("loop-run"):
        assert keyed.configured() == ()
    with run_scope("owner-run"):
        assert keyed.configured() == ("exa",)
    keyed.free_only("loop-run", False)
    with run_scope("loop-run"):
        assert keyed.configured() == ("exa",)
    keyed.reset()


def test_the_search_threads_know_which_run_they_work_for(monkeypatch, tmp_path):
    seen = []

    def one(query, **_):
        seen.append(CURRENT_RUN.get())
        return search.SearchResult([])

    with run_scope("a-run"):
        search.discover("inflation and wages in Australia", search=one)

    def page(url):
        seen.append(CURRENT_RUN.get())
        return research_tools.Page(url, url, note="x")

    monkeypatch.setattr(research_tools, "fetch_page", page)
    hits = [search.Hit("t", "https://example.org/a", "s", "bingweb")]
    with run_scope("a-run"):
        research_tools._fetch_with_backfill(hits, 1)
    assert seen and set(seen) == {"a-run"}


class _Brain:
    def decide(self, messages, schema, name):
        if name == "plan":
            return {"action": "finish", "rationale": "done"}
        return {"verdict": "met", "reason": "ok", "answer": "all good"}


def test_the_setting_is_kept_per_notebook_and_applied_when_a_mission_starts(monkeypatch, tmp_path):
    _with_keys(monkeypatch, tmp_path)
    service = MissionService(tmp_path / "s.sqlite", lambda model=None: _Brain(), default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    free = client.post("/api/notebooks", json={"title": "loop"}).json()["id"]
    mine = client.post("/api/notebooks", json={"title": "mine"}).json()["id"]
    assert client.get(f"/api/notebooks/{mine}/sharing").json()["paid_search"] is True
    put = client.put(f"/api/notebooks/{free}/sharing", json={"web_research": True, "paid_search": False})
    assert put.status_code == 200 and put.json()["paid_search"] is False
    assert client.put(f"/api/notebooks/{free}/sharing", json={"paid_search": "no"}).status_code == 400 or \
        client.put(f"/api/notebooks/{free}/sharing", json={"paid_search": "no"}).status_code == 422
    for nid, engines in ((free, ()), (mine, ("exa",))):
        turn = client.post(f"/api/notebooks/{nid}/turns", json={"goal": "summarise the file"}).json()
        service.wait(turn["id"], timeout=10)
        with run_scope(turn["id"]):
            assert keyed.configured() == engines
    keyed.reset()
