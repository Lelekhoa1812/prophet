"""Chat features: search across conversations, answer feedback, Markdown export and follow-up suggestions."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from prophet_agent.api import chat_features as chat
from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


def _client(tmp_path, ask=None):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    service.suggestions = chat.Suggestions(ask_model=ask or (lambda _t: None), use_model=ask is not None)
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def _finished(service, goal, answer, status="completed", notebook_id=None):
    mid = service.store.create_mission(goal, {}, notebook_id=notebook_id) if notebook_id else service.store.create_mission(goal, {})
    service.store.set_answer(mid, {"answer": answer, "status": status})
    service.store.set_status(mid, status)
    return mid


def test_search_finds_a_figure_inside_an_answer_and_a_notebook_by_title(tmp_path):
    client, service = _client(tmp_path)
    mid = _finished(service, "Forecast the RBA cash rate", "The cash rate is forecast at **3.85%** by June 2027.")
    nb = client.post("/api/notebooks", json={"title": "Retail demand review"}).json()
    hits = client.get("/api/search", params={"q": "3.85%"}).json()["results"]
    assert [h["id"] for h in hits] == [mid] and "3.85%" in hits[0]["snippet"] and hits[0]["kind"] == "forecast"
    hits = client.get("/api/search", params={"q": "retail"}).json()["results"]
    assert hits[0]["kind"] == "notebook" and hits[0]["id"] == nb["id"]
    assert client.get("/api/search", params={"q": "x"}).json()["results"] == []           # too short to search
    assert client.get("/api/search", params={"q": "100%_"}).json()["results"] == []       # LIKE wildcards are literal


def test_feedback_is_stored_cleared_and_summarised_and_refused_while_running(tmp_path):
    client, service = _client(tmp_path)
    mid = _finished(service, "Forecast gold", "Gold centres on $4,469.")
    assert client.post(f"/api/missions/{mid}/feedback", json={"rating": "down", "reason": "wrong figure",
                                                                "note": "the range is off"}).status_code == 201
    got = client.get(f"/api/missions/{mid}/feedback").json()
    assert got["feedback"]["rating"] == "down" and got["feedback"]["reason"] == "wrong figure"
    assert client.get("/api/feedback/summary").json() == {"up": 0, "down": 1, "down_reasons": {"wrong figure": 1},
                                                          "flags": 0}
    client.post(f"/api/missions/{mid}/feedback", json={"rating": "clear"})
    assert client.get(f"/api/missions/{mid}/feedback").json()["feedback"] is None
    assert client.post(f"/api/missions/{mid}/feedback", json={"rating": "meh"}).status_code == 422
    assert client.post("/api/missions/nope/feedback", json={"rating": "up"}).status_code == 404
    running = service.store.create_mission("still going", {})
    service.store.set_status(running, "running")
    assert client.post(f"/api/missions/{running}/feedback", json={"rating": "up"}).status_code == 409


def test_a_passage_is_flagged_as_wrong_listed_withdrawn_and_counted(tmp_path):
    client, service = _client(tmp_path)
    answer = ("| Group | Driver | Reading |\n|---|---|---|\n| Social | Consumer confidence | ANZ–Roy Morgan index **84.5** "
              "(Nov 2026) |\n\nThe cash rate holds at [3.85%](https://example.org/rba) through June.")
    mid = _finished(service, "Forecast the RBA cash rate", answer)
    # Text selected across rendered table cells: no pipes or bold marks, tabs between cells, a partial first word.
    r = client.post(f"/api/missions/{mid}/flags", json={"quote": "onsumer confidence\tANZ–Roy Morgan index 84.5", "note": "it is 67"})
    assert r.status_code == 201 and r.json()["quote"].startswith("onsumer confidence ANZ")
    second = client.post(f"/api/missions/{mid}/flags", json={"quote": "holds at 3.85% through June"}).json()
    got = client.get(f"/api/missions/{mid}/feedback").json()
    assert [f["quote"] for f in got["flags"]] == ["onsumer confidence ANZ–Roy Morgan index 84.5", "holds at 3.85% through June"]
    assert got["flags"][0]["note"] == "it is 67" and got["feedback"] is None          # a flag is not a rating
    assert client.get("/api/feedback/summary").json()["flags"] == 2
    assert client.delete(f"/api/missions/{mid}/flags/{second['id']}").json() == {"removed": second["id"]}
    assert len(client.get(f"/api/missions/{mid}/feedback").json()["flags"]) == 1
    assert client.get("/api/feedback/summary").json()["flags"] == 1
    assert client.delete(f"/api/missions/{mid}/flags/{second['id']}").status_code == 404     # already withdrawn
    assert client.post(f"/api/missions/{mid}/flags", json={"quote": "the index is 99.9"}).status_code == 422   # not in the answer
    assert client.post(f"/api/missions/{mid}/flags", json={"quote": " "}).status_code == 422
    assert client.post("/api/missions/nope/flags", json={"quote": "anything"}).status_code == 404
    running = service.store.create_mission("still going", {})
    service.store.set_status(running, "running")
    assert client.post(f"/api/missions/{running}/flags", json={"quote": "still"}).status_code == 409
    md = client.get(f"/api/missions/{mid}/export.md").text
    assert "## Flagged as wrong" in md and "- “onsumer confidence ANZ–Roy Morgan index 84.5” (it is 67)" in md


def test_markdown_export_carries_the_question_and_answer(tmp_path):
    client, service = _client(tmp_path)
    mid = _finished(service, "Forecast the S&P 500", "The index centres on **9,740**.")
    r = client.get(f"/api/missions/{mid}/export.md")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert "## Question" in r.text and "9,740" in r.text
    nb = client.post("/api/notebooks", json={"title": "Q4 review"}).json()
    r = client.get(f"/api/notebooks/{nb['id']}/export.md")
    assert r.status_code == 200 and r.text.startswith("# Q4 review")
    assert client.get("/api/notebooks/nope/export.md").status_code == 404


def test_rule_suggestions_name_only_what_the_agent_can_do_and_none_while_running(tmp_path):
    client, service = _client(tmp_path)
    mid = _finished(service, "Forecast monthly sales", "Sales centre on 120 units.", status="partial")
    got = client.get(f"/api/missions/{mid}/suggestions").json()
    assert got["source"] == "rules" and len(got["suggestions"]) == 3
    assert got["suggestions"][0].startswith("What would you need")              # a partial answer asks what is missing
    running = service.store.create_mission("still going", {})
    service.store.set_status(running, "running")
    assert client.get(f"/api/missions/{running}/suggestions").json()["suggestions"] == []


def test_model_suggestions_replace_the_rules_only_when_they_invent_no_figure(tmp_path):
    replies = iter(['{"suggestions": ["Why is the centre 4,469?", "What if gold falls to 3,000?", "Back-test this method?"]}'])
    client, service = _client(tmp_path, ask=lambda _t: next(replies))
    mid = _finished(service, "Forecast gold", "Gold centres on $4,469 with a range of $3,608 to $5,608.")
    client.get(f"/api/missions/{mid}/suggestions")
    for _ in range(50):
        got = client.get(f"/api/missions/{mid}/suggestions").json()
        if not got["pending"]:
            break
        time.sleep(0.02)
    assert got["source"] == "model"
    assert got["suggestions"] == ["Why is the centre 4,469?", "Back-test this method?"]   # 3,000 is not in the answer


def test_clean_suggestions_refuses_malformed_replies():
    assert chat.clean_suggestions("not json", "x") is None
    assert chat.clean_suggestions('{"suggestions": [42, ""]}', "x") is None
    assert chat.clean_suggestions('```json\n["Why?"]\n```', "x") == ["Why?"]


def test_run_time_stats_needs_three_ended_runs_and_reports_measured_quantiles(tmp_path):
    from prophet_agent.api import chat_features as chat
    from prophet_agent.runtime.store import Store

    store = Store(str(tmp_path / "t.sqlite"))
    ids = []
    for n, minutes in enumerate((2, 4, 10)):
        mid = store.create_mission(f"q{n}", {})
        ids.append(mid)
        with store.lock:
            created = store.conn.execute("SELECT created FROM missions WHERE id = ?", (mid,)).fetchone()[0]
        store.append_event(mid, "note", {})
        with store.lock, store.conn:
            store.conn.execute("UPDATE events SET ts = ? WHERE mission_id = ?", (created + minutes * 60, mid))
        if n < 2:
            store.set_status(mid, "completed")
    assert chat.run_time_stats(store) == {"runs": 2, "median_s": None, "p90_s": None}
    store.set_status(ids[2], "failed")
    out = chat.run_time_stats(store)
    assert out["runs"] == 3 and out["median_s"] == 240.0 and out["p90_s"] == 528.0
    # A rating given a day later is not run time (a live answer read "Took 383m 33s" after a flag was added).
    store.append_event(ids[0], "feedback", {"rating": "up"})
    with store.lock, store.conn:
        store.conn.execute("UPDATE events SET ts = ts + 86400 WHERE mission_id = ? AND kind = 'feedback'", (ids[0],))
    assert chat.run_time_stats(store) == out


def test_needs_you_lists_only_waiting_runs_that_are_not_hidden(tmp_path):
    from prophet_agent.api import chat_features as chat
    from prophet_agent.runtime.store import Store

    store = Store(str(tmp_path / "t.sqlite"))
    waiting = store.create_mission("which horizon?", {})
    store.set_status(waiting, "waiting_user")
    hidden = store.create_mission("hidden one", {})
    store.set_status(hidden, "waiting_user")
    with store.lock, store.conn:
        store.conn.execute("UPDATE missions SET archived = 1 WHERE id = ?", (hidden,))
    done = store.create_mission("done", {})
    store.set_status(done, "completed")
    assert [r["id"] for r in chat.needs_you(store)] == [waiting]


def test_audit_export_filters_by_time_mission_and_kind_and_writes_csv(tmp_path):
    from fastapi.testclient import TestClient

    from prophet_agent.api import chat_features as chat
    from prophet_agent.runtime.store import Store

    store = Store(str(tmp_path / "t.sqlite"))
    a = store.create_mission("first", {})
    b = store.create_mission("second", {})
    store.append_event(a, "note", {"text": "a, with a comma"})
    store.append_event(b, "note", {"text": "b"})
    rows = chat.audit_events(store, mission_id=a, kinds=["note"])
    assert [r["payload"] for r in rows] == [{"text": "a, with a comma"}] and rows[0]["at"].endswith("Z")
    assert chat.audit_events(store, since=10**12) == []
    csv_text = chat.audit_csv(rows)
    assert csv_text.splitlines()[0] == "at,ts,mission_id,notebook_id,seq,kind,payload"
    assert '"{""text"":""a, with a comma""}"' in csv_text

    from prophet_agent.api.app import create_app
    from prophet_agent.api.service import MissionService
    from prophet_agent.tools import default_tools

    # No mission runs here, so the brain factory is never called.
    service = MissionService(tmp_path / "api.sqlite", lambda model=None: None, default_tools())
    a = service.store.create_mission("first", {})
    b = service.store.create_mission("second", {})
    service.store.append_event(a, "note", {"text": "a"})
    service.store.append_event(b, "note", {"text": "b"})
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    res = client.get("/api/audit/events", params={"mission_id": b, "format": "csv"})
    assert res.status_code == 200 and "attachment" in res.headers["content-disposition"] and res.text.count("\n") >= 2
    assert client.get("/api/audit/events", params={"format": "xml"}).status_code == 422
    body = client.get("/api/audit/events", params=[("kind", "note"), ("mission_id", a)]).json()
    assert body["count"] == 1


def test_same_question_matches_words_in_the_same_place_only(tmp_path):
    from prophet_agent.api import chat_features as chat
    from prophet_agent.runtime.store import Store

    store = Store(str(tmp_path / "t.sqlite"))
    first = store.create_mission("Forecast gold  for next year", {"model": "fr-fast"})
    again = store.create_mission("forecast gold for next year", {"model": "fr-auto"})
    store.set_answer(again, {"status": "met", "answer": "Synthetic test answer."})
    store.create_mission("Forecast silver for next year", {})
    runs = chat.same_question(store, first)
    assert [(r["id"], r["model"], r["answer"]) for r in runs] == [(again, "fr-auto", "Synthetic test answer.")]
    assert [r["id"] for r in chat.same_question(store, again)] == [first]



def test_saved_prompts_store_placeholders_fill_and_order_by_use(tmp_path):
    import pytest

    from prophet_agent.api import chat_features as chat
    from prophet_agent.runtime.store import Store

    store = Store(str(tmp_path / "t.sqlite"))
    a = chat.save_prompt(store, "", "Forecast {{measure}} for {{ place }} over the next {{horizon}}; {{place}} only.")
    assert a["title"].startswith("Forecast") and a["placeholders"] == ["measure", "place", "horizon"]
    b = chat.save_prompt(store, "Gold check", "What is the gold price today?")
    assert [p["id"] for p in chat.list_prompts(store)][0] == b["id"]
    chat.update_prompt(store, a["id"], used=True)
    listed = chat.list_prompts(store)
    assert listed[0]["id"] == a["id"] and listed[0]["uses"] == 1
    filled = chat.fill_prompt(a["body"], {"measure": "unemployment", "place": "Australia"})
    assert filled == "Forecast unemployment for Australia over the next {{horizon}}; Australia only."
    assert chat.update_prompt(store, b["id"], title="Gold today")["title"] == "Gold today"
    with pytest.raises(ValueError):
        chat.save_prompt(store, "x", "hi")
    chat.delete_prompt(store, b["id"])
    with pytest.raises(KeyError):
        chat.delete_prompt(store, b["id"])


def test_a_quick_answer_gets_lookup_follow_ups_not_back_tests():
    from prophet_agent.api import chat_features as chat

    s = chat.Suggestions(use_model=False)
    m = {"id": "q1", "updated": 1.0, "status": "completed", "goal": "Gold price today?", "budget": {"mode": "quick"},
         "answer": {"text": "Gold is $4,212 [1]."}}
    got = s.get(m)["suggestions"]
    assert got == list(chat.QUICK_RULES) and not any("Back-test" in x for x in got)
    full = s.get({**m, "id": "f1", "budget": {}})["suggestions"]
    assert any("Back-test" in x for x in full)


def test_quick_answers_do_not_pull_the_full_run_time_down_and_the_overview_counts_runs(tmp_path):
    from prophet_agent.api import chat_features as chat
    from prophet_agent.runtime.store import Store

    store = Store(str(tmp_path / "o.sqlite"))
    for k in range(3):
        full = store.create_mission(f"Forecast {k}", {})
        store.append_event(full, "mission.progress", {})
        store.set_status(full, "completed")
        quick = store.create_mission(f"Price {k}", {"mode": "quick"})
        store.set_answer(quick, {"status": "not_met", "reason": "The model service did not answer."})
        store.set_status(quick, "failed")
    with store.lock, store.conn:
        store.conn.execute("UPDATE missions SET created = created - 600 WHERE json_extract(budget_json, '$.mode') IS NULL")
    full_stats, quick_stats = chat.run_time_stats(store), chat.run_time_stats(store, quick=True)
    assert full_stats["runs"] == 3 and full_stats["median_s"] >= 600
    assert quick_stats["runs"] == 3 and quick_stats["median_s"] < 60
    o = chat.overview(store, 30, [{"provider": "fr", "model": "fr-auto", "calls": 2, "tokens": 900}])
    assert o["runs"] == 6 and o["kinds"] == {"quick": 3, "full": 3}
    assert o["outcome"] == {"answered": 3, "failed": 3} and o["answered_share"] == 0.5
    assert o["failures"] == [{"reason": "The model service did not answer.", "runs": 3}]
    assert o["tokens"][0]["model"] == "fr-auto" and sum(d["runs"] for d in o["per_day"]) == 6
    stopped = store.create_mission("Forecast stopped", {})
    store.append_event(stopped, "mission.status", {"status": "interrupted", "reason": "the runtime stopped"})
    store.set_status(stopped, "interrupted")
    assert {"reason": "the runtime stopped", "runs": 1} in chat.overview(store, 30)["failures"]


def test_search_matches_every_word_in_any_order_ranks_the_title_first_and_skips_the_evidence(tmp_path):
    client, service = _client(tmp_path)
    in_answer = _finished(service, "What moves bullion?", "A forecast for gold centres on $4,469 next quarter.")
    in_title = _finished(service, "Gold forecast for 2027", "It centres on $4,500.")
    evidence_only = service.store.create_mission("Forecast copper", {})
    service.store.set_answer(evidence_only, {"answer": "Copper centres on $11,200.", "status": "completed",
                                             "evidence": [{"tool": "web_fetch", "result": "gold prices today"}]})
    body = client.get("/api/search", params={"q": "gold forecast"}).json()
    assert body["terms"] == ["gold", "forecast"]
    assert [h["id"] for h in body["results"]] == [in_title, in_answer]           # evidence is not searched
    assert client.get("/api/search", params={"q": '"forecast for gold"'}).json()["results"][0]["id"] == in_answer
    assert client.get("/api/search", params={"q": '"gold forecast" bullion'}).json()["results"] == []


def test_a_search_snippet_reads_as_plain_text():
    text = "The yield is **5.01%** [[5]](https://fred.stlouisfed.org/series/dgs10).\n\n**Sources**\n\n5. [FRED](https://fred.org)"
    snip = chat._snippet(text, ["yield"])
    assert snip.startswith("The yield is 5.01% [5].") and "http" not in snip and "**" not in snip


def test_a_temporary_chat_is_out_of_the_history_and_search_and_swept_a_day_after_it_ends(tmp_path, monkeypatch):
    from prophet_agent.api import service as svc
    client, service = _client(tmp_path)
    monkeypatch.setattr(service, "start", lambda *a, **k: None, raising=False)
    kept = _finished(service, "Forecast gold for 2027", "Gold centres on $4,500.")
    temp = service.create("Forecast gold quietly", temporary=True)
    service.store.set_answer(temp, {"answer": "Gold centres on $4,480.", "status": "completed"})
    service.store.set_status(temp, "completed")
    waiting = service.create_quick("What is gold today?", temporary=True)
    service.store.set_status(waiting, "waiting_user")
    assert service.store.mission(temp)["budget"]["temporary"] is True
    assert [m["id"] for m in client.get("/api/missions").json()] == [kept]
    assert [h["id"] for h in client.get("/api/search", params={"q": "gold"}).json()["results"]] == [kept]
    assert client.get(f"/api/missions/{temp}").status_code == 200              # still open by its link
    assert service.sweep_temporary() == []                                     # ended just now
    later = time.time() + svc.TEMPORARY_HOURS * 3600 + 60
    assert service.sweep_temporary(now=later) == [temp]                        # the waiting one is kept
    assert client.get(f"/api/missions/{temp}").status_code == 404
    assert client.get(f"/api/missions/{waiting}").status_code == 200 and client.get(f"/api/missions/{kept}").status_code == 200
    nb = client.post("/api/notebooks", json={"title": "Desk"}).json()["id"]
    turn = service.create_quick("What is gold today?", notebook_id=nb, temporary=True)
    assert "temporary" not in service.store.mission(turn)["budget"]            # a notebook turn is part of the notebook
