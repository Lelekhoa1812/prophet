"""Quick answers: one search, one cited reply, every figure checked against the passages it came from."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from prophet_agent.api import quick_answer as qa
from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools

RESEARCH = {"sources": [
    {"url": "https://example.org/gold", "title": "Gold closes higher", "date": "2026-12-09",
     "passages": [{"text": "Spot gold settled at $4,212.40 an ounce on Tuesday, up 0.8% on the day."}]},
    {"url": "https://example.org/empty", "title": "No passages", "date": None, "passages": []},
]}


def test_the_prompt_numbers_sources_and_forbids_new_figures():
    prompt = qa.build_prompt("What is the gold price today?", qa._sources(RESEARCH), "2026-12-10")
    assert "[1] Gold closes higher (https://example.org/gold), dated 2026-12-09" in prompt
    assert "No passages" not in prompt                       # a source with no passage is not offered
    assert "Do not calculate, estimate or forecast" in prompt


def test_figures_are_checked_against_the_passages():
    srcs = qa._sources(RESEARCH)
    assert qa.figures_not_in_sources("Gold was $4,212.40 [1], up 0.8% on 9 December 2026.", srcs) == []
    assert qa.figures_not_in_sources("Gold was $4,250 [1] and may reach 4,600.", srcs) == ["4,250", "4,600"]
    # Live FreeRouter answer: a source dated 2026-09-09 and a 4:19 p.m. time were read as the figure "09".
    assert qa.figures_not_in_sources("Kitco (dated 2026-09-09, at 4:19 p.m.): $4,212.40 [1], 9/12/2026.", srcs) == []


def test_compose_labels_the_answer_and_lists_unverified_figures():
    out = qa.compose("gold today?", RESEARCH, lambda p: "Gold settled at $4,212.40 [1]; analysts see 4,600.", "2026-12-10")
    assert out["mode"] == "quick" and out["status"] == "partial" and out["unverified"] == ["4,600"]
    assert "**Sources**\n\n" in out["answer"] and "- **[1]** [Gold closes higher](https://example.org/gold), 2026-12-09" in out["answer"]
    assert out["answer"].rstrip().endswith(f"_{qa.LABEL}_")
    clean = qa.compose("gold today?", RESEARCH, lambda p: "Gold settled at $4,212.40 an ounce [1].", "2026-12-10")
    assert clean["status"] == "met" and "not verified" not in clean["answer"]
    nothing = qa.compose("gold today?", {"sources": []}, lambda p: "unused")
    assert nothing["status"] == "not_met" and nothing["answer"] == qa.NOTHING_FOUND


def test_the_route_runs_the_quick_lane_and_never_the_goal_loop(tmp_path):
    def no_brain(model=None):
        raise AssertionError("a quick answer must not start the goal loop")

    service = MissionService(tmp_path / "q.sqlite", no_brain, default_tools())
    asked: list[str | None] = []
    service.quick_ask = lambda model: (asked.append(model) or (lambda prompt: "Gold settled at $4,212.40 an ounce [1]."))
    service.quick_research = lambda q, key: RESEARCH
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    mid = client.post("/api/quick-answers", json={"goal": "What is the gold price today?"}).json()["id"]
    for _ in range(100):
        m = service.store.mission(mid)
        if m["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert m["status"] == "completed", m
    assert m["budget"]["mode"] == "quick" and asked == [None]
    assert m["answer"]["sources"][0]["url"] == "https://example.org/gold"
    kinds = [e["kind"] for e in service.store.events(mid)]
    assert "tool.started" in kinds and "tool.done" in kinds


def test_a_failed_search_ends_the_run_with_a_plain_reason(tmp_path):
    service = MissionService(tmp_path / "q.sqlite", lambda model=None: None, default_tools())
    service.quick_ask = lambda model: (lambda prompt: "unused")

    def broken(q, key):
        raise TimeoutError("search timed out")

    service.quick_research = broken
    mid = service.create_quick("What is the gold price today?")
    service.start(mid)
    for _ in range(100):
        if service.store.mission(mid)["status"] == "failed":
            break
        time.sleep(0.05)
    m = service.store.mission(mid)
    reason = m["answer"]["reason"]
    assert m["status"] == "failed" and "TimeoutError" not in reason and "Try again" in reason


def test_stop_during_the_search_ends_the_run_as_stopped_without_an_answer(tmp_path):
    service = MissionService(tmp_path / "q.sqlite", lambda model=None: None, default_tools())
    service.quick_ask = lambda model: (lambda prompt: "Gold settled at $4,212.40 an ounce [1].")
    mid = service.create_quick("What is the gold price today?")

    def slow(q, key):
        assert service.cancel(mid) == "cancelling"
        return RESEARCH

    service.quick_research = slow
    service.start(mid)
    for _ in range(100):
        if service.store.mission(mid)["status"] == "cancelled":
            break
        time.sleep(0.05)
    m = service.store.mission(mid)
    assert m["status"] == "cancelled" and not m["answer"]


def test_only_cited_sources_are_listed():
    research = {"sources": [*RESEARCH["sources"][:1],
                            {"url": "https://example.org/other", "title": "Other bank", "date": "2026-11-05",
                             "passages": [{"text": "Bank Rate held at 3.75%."}]}]}
    out = qa.compose("gold today?", research, lambda p: "Gold settled at $4,212.40 an ounce [1].", "2026-12-10")
    assert [s["n"] for s in out["sources"]] == [1] and "Other bank" not in out["answer"]
    uncited = qa.compose("gold today?", research, lambda p: "The sources do not say.", "2026-12-10")
    assert uncited["sources"] == [] and uncited["status"] == "not_met" and qa.NOT_ANSWERED in uncited["answer"]
    assert "Other bank" not in uncited["answer"]          # pages that answered nothing are not presented as sources


def test_the_search_adds_a_keyword_query_and_a_busy_service_gets_one_more_try(monkeypatch):
    from prophet_agent.api import quick_answer as qa
    from prophet_agent.nim.errors import Exhausted

    assert qa.keyword_query("What is Vietnam's latest unemployment rate?") == "Vietnam unemployment rate latest"
    assert qa.keyword_query("Who is top of the English Premier League table right now?") == (
        "top English Premier League table latest")
    calls = []

    class Client:
        def complete(self, models, msgs, max_tokens, budget_s):
            calls.append(models)
            if len(calls) == 1:
                raise Exhausted("fr-auto: HTTP 503")
            return type("R", (), {"text": "ok [1]"})()

    monkeypatch.setattr("prophet_agent.nim.transport.shared_client", lambda provider: Client())
    monkeypatch.setattr(qa, "RETRY_PAUSE_S", 0.0)
    assert qa.model_asker("fr-auto")("prompt") == "ok [1]" and calls == [["fr-auto"], ["fr-auto"]]
    assert "even after a second try" in qa.failure_reason(Exhausted("x"))


def _notebook_client(tmp_path):
    service = MissionService(tmp_path / "q.sqlite", lambda model=None: None, default_tools())
    service.quick_ask = lambda model: (lambda prompt: "Gold settled at $4,212.40 an ounce [1].")
    service.quick_research = lambda q, key: RESEARCH
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    nid = client.post("/api/notebooks", json={"title": "Prices"}).json()["id"]
    return service, client, nid


def _wait(service, mid, status="completed"):
    for _ in range(100):
        if service.store.mission(mid)["status"] == status:
            return service.store.mission(mid)
        time.sleep(0.05)
    return service.store.mission(mid)


def test_a_notebook_quick_answer_is_the_next_turn(tmp_path):
    service, client, nid = _notebook_client(tmp_path)
    res = client.post(f"/api/notebooks/{nid}/quick-answers", json={"goal": "What is the gold price today?"})
    assert res.status_code == 201 and res.json()["seq"] == 1
    m = _wait(service, res.json()["id"])
    assert m["status"] == "completed" and m["notebook_id"] == nid and m["budget"]["mode"] == "quick"
    assert [t["id"] for t in client.get(f"/api/notebooks/{nid}/turns").json()] == [res.json()["id"]]


def test_a_notebook_with_web_research_off_refuses_a_quick_answer_before_any_row(tmp_path):
    service, client, nid = _notebook_client(tmp_path)
    assert client.put(f"/api/notebooks/{nid}/sharing", json={"web_research": False}).status_code == 200
    res = client.post(f"/api/notebooks/{nid}/quick-answers", json={"goal": "What is the gold price today?"})
    assert res.status_code == 409 and "web research turned off" in res.json()["detail"]
    assert client.get(f"/api/notebooks/{nid}/turns").json() == []


def test_the_age_of_a_figure_is_worked_out_in_code_not_by_the_model():
    from prophet_agent.api.quick_answer import age_note, dates_in

    assert [d.isoformat() for d in dates_in("on 9 December 2026, Dec 1, 2026 and 2026-11-02; not 31 Feb 2026")] == [
        "2026-12-09", "2026-12-01", "2026-11-02"]
    assert age_note("The cash rate is 4.85%, effective 9 December 2026 [1].", "2026-12-10") is None
    note = age_note("Unemployment was 4.3% in September; released 16 October 2026 [2].", "2026-12-10")
    assert note and "16 October 2026, 55 days before today" in note
    assert age_note("No date here [1].", "2026-12-10") is None
    assert age_note("Expected on 3 February 2027 [1].", "2026-12-10") is None     # a future date is not an age


def test_citations_link_to_their_sources():
    from prophet_agent.api.quick_answer import link_citations

    listed = [{"n": 2, "url": "https://example.org/a"}, {"n": 4, "url": "javascript:alert(1)"}]
    out = link_citations("Gold is $4,212 [2], silver $45 [4] and copper [7]; see [2](x).", listed)
    assert out == "Gold is $4,212 [[2]](https://example.org/a), silver $45 [4] and copper [7]; see [2](x)."


def test_a_streamed_reply_is_shown_as_it_is_written(monkeypatch):
    from prophet_agent.api import quick_answer as qa

    class Client:
        def stream(self, models, msgs, max_tokens, budget_s):
            for piece in ("Gold ", "is ", "$4,212 [1]."):
                yield "delta", piece
            yield "done", type("R", (), {"text": "Gold is $4,212 [1]."})()

    monkeypatch.setattr("prophet_agent.nim.transport.shared_client", lambda provider: Client())
    monkeypatch.setattr(qa, "DRAFT_EVERY_S", 0.0)
    shown: list[str] = []
    assert qa.model_asker("fr-auto", on_text=shown.append)("prompt") == "Gold is $4,212 [1]."
    assert shown == ["Gold ", "Gold is ", "Gold is $4,212 [1]."]


def test_a_question_about_an_earlier_answer_is_searched_by_a_written_query(tmp_path):
    """Live: "About this passage ... “$12,223.50 per tonne” What is that in Australian dollars?" searched copper prices."""
    goal = ("About this passage of your answer to my earlier question (What is the price of copper today per tonne?): "
            "“$12,223.50 per tonne”\n\nWhat is that in Australian dollars?")
    assert qa.search_query("What is the gold price today?", lambda p: "never asked") == "What is the gold price today?"
    assert qa.search_query(goal, lambda p: '"AUD USD exchange rate 10 December 2026"\n') == "AUD USD exchange rate 10 December 2026"
    assert qa.search_query(goal, lambda p: None) == goal                       # no reply: the question as asked
    seen: list[str] = []
    qa.search_query(goal, lambda p: seen.append(p) or "q")
    assert seen[0].startswith("Today is ") and time.strftime("%Y") in seen[0]   # the model is told the date
    def broken(p):
        raise RuntimeError("gateway busy")
    assert qa.search_query(goal, broken) == goal
    service = MissionService(tmp_path / "q.sqlite", lambda model=None: None, default_tools())
    prompts: list[str] = []
    searched: list[str] = []
    service.quick_ask = lambda model: (lambda p: prompts.append(p) or ("AUD USD exchange rate today" if "search query" in p
                                                                        else "One US dollar buys 1.52 Australian dollars [1]."))
    service.quick_research = lambda q, key: searched.append(q) or RESEARCH
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    mid = client.post("/api/quick-answers", json={"goal": goal}).json()["id"]
    for _ in range(100):
        if service.store.mission(mid)["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert searched == ["AUD USD exchange rate today"]
    assert any(e["kind"] == "tool.started" and e["payload"].get("query") == "AUD USD exchange rate today"
               for e in service.store.events(mid))
    assert any("What is that in Australian dollars?" in p for p in prompts if "search query" not in p)  # answered in full


def test_the_prompt_asks_for_the_sourced_inputs_of_a_calculation_not_the_result():
    prompt = qa.build_prompt("What is $12,223.50 in Australian dollars?", [], "2026-12-11")
    assert "Do not calculate" in prompt and "give the sourced inputs it needs" in prompt


def test_a_stream_cut_before_its_final_message_is_tried_once_more_and_explained(monkeypatch):
    from prophet_agent.nim import transport
    from prophet_agent.nim.errors import NimError
    # model_asker(None) reads the planner's chain from the machine's real settings.json and .env, which a clean checkout lacks
    # (NotConfigured). Pin the chain so this test does not depend on the machine it runs on.
    monkeypatch.setattr("prophet_agent.settings.Settings.planner_choice",
                        lambda self, model=None, environ=None: ("nim", ("nim/test-model",)))
    calls = []

    class Cut:
        def stream(self, models, msgs, **kw):
            calls.append(1)
            yield ("delta", "Gold settled")
            if len(calls) == 2:
                yield ("done", type("R", (), {"text": "Gold settled at $4,212.40 [1]."})())

    # The reply is scripted, so the test must not depend on a key in .env: it failed in every clean checkout.
    from prophet_agent.settings import Settings
    monkeypatch.setattr(Settings, "planner_choice", lambda self, *a, **k: ("nim", ("a-model",)))
    monkeypatch.setattr(transport, "shared_client", lambda provider: Cut())
    monkeypatch.setattr(qa, "RETRY_PAUSE_S", 0.0)
    drafts = []
    ask = qa.model_asker(None, on_text=drafts.append)
    assert ask("q") == "Gold settled at $4,212.40 [1]." and len(calls) == 2 and "" in drafts
    calls.clear(); calls.append(1)                      # every try cut: the second failure is raised and explained
    class AlwaysCut(Cut):
        def stream(self, models, msgs, **kw):
            yield ("delta", "x")
    monkeypatch.setattr(transport, "shared_client", lambda provider: AlwaysCut())
    try:
        qa.model_asker(None, on_text=drafts.append)("q")
        raise AssertionError("expected a NimError")
    except NimError as exc:
        assert "stopped before finishing" in qa.failure_reason(exc)


def test_a_figure_from_the_question_is_not_listed_as_unverified():
    q = "About this passage of the answer: “$12,223.50 per tonne”\n\nWhat is that in Australian dollars?"
    research = {"sources": [{"url": "https://example.org/fx", "title": "USD to AUD", "date": "2026-12-10",
                             "passages": [{"text": "1 USD = 1.5266 AUD at 14:58 UTC on 10 December 2026."}]}]}
    out = qa.compose(q, research, lambda p: "Converting $12,223.50 needs the rate: 1 USD = 1.5266 AUD [1].", "2026-12-11")
    assert out["status"] == "met" and out["unverified"] == []
    out = qa.compose(q, research, lambda p: "That is about 18,660 AUD at 1.5266 [1].", "2026-12-11")
    assert out["unverified"] == ["18,660"]                       # a computed figure is still caught


def test_a_source_dated_before_the_event_it_is_cited_for_is_noted():
    """Gap analysis 2026-12-11, D13: live, "The decision was unanimous" about the 8 December meeting cited a preview dated
    30 November. Forward-looking sentences and well-dated citations are left alone."""
    from prophet_agent.api.quick_answer import compose, early_citations
    listed = [{"n": 1, "date": "2026-12-08"}, {"n": 2, "date": "2026-11-30"}, {"n": 4, "date": "2026-12-08"}]
    reply = ("At its December 2026 meeting on 8 December, the RBA left the cash rate at 4.85 per cent [1]. "
             "The decision was unanimous [2]. The next decision is scheduled for Tuesday 9 February 2027 [2][4].")
    assert [(n, str(p), str(e)) for n, p, e in early_citations(reply, listed, "2026-12-11")] == [
        (2, "2026-11-30", "2026-12-08")]
    assert early_citations("The decision was unanimous [4].", listed, "2026-12-11") == []          # no event date named
    assert early_citations("On 8 December the rate was held [1]. Markets had expected a hold [2].", listed,
                           "2026-12-11") == []                                                      # expectation, not outcome
    research = {"sources": [{"title": "RBA", "url": "https://rba.gov.au/a", "date": "2026-12-08",
                             "passages": [{"text": "held at 4.85 per cent"}]},
                            {"title": "Preview", "url": "https://x.example/p", "date": "2026-11-30",
                             "passages": [{"text": "a unanimous hold is expected, 4.85"}]}]}
    out = compose("What did the RBA decide on 8 December 2026?", research,
                  lambda _p: "On 8 December 2026 the RBA held the rate at 4.85 per cent [1]. It was unanimous [2].",
                  today="2026-12-11")
    assert out["status"] == "partial" and "Source [2] is dated 30 November 2026, before the 8 December 2026 event" in out["answer"]


def test_a_reply_saying_the_sources_do_not_answer_is_not_met_even_when_it_cites_them():
    from prophet_agent.api.quick_answer import compose
    research = {"sources": [{"title": "Fed live", "url": "https://x.example/f", "date": "2026-12-09",
                             "passages": [{"text": "the dot plot shows two hikes"}]}]}
    out = compose("What did the Fed decide?", research,
                  lambda _p: "The sources do not contain the decision. Source [1] discusses the dot plot.", today="2026-12-11")
    assert out["status"] == "not_met"


def test_a_written_date_that_is_a_sources_own_date_is_not_an_unverified_figure():
    from prophet_agent.api.quick_answer import figures_not_in_sources
    sources = [{"date": "2026-11-19", "passages": ["Unemployment rate rises to 4.9%"]}]
    assert figures_not_in_sources("4.9% for October, released 19 November 2026 [1].", sources) == []
    assert figures_not_in_sources("4.9%, released 21 November 2026 [1].", sources) == ["21"]


def test_sources_keep_their_numbers_and_a_cited_range_lists_every_source_in_it():
    # Live 2026-12-11: sources 1, 5 and 6 were an ordered list, which Markdown renumbers 1, 2, 3, and "[1]\u2013[5]" listed
    # only 1 and 5.
    research = {"sources": [{"title": f"Page {i}", "url": f"https://example.org/{i}", "date": "2026-12-10",
                             "passages": [{"text": "The cash rate is 4.85%."}]} for i in range(1, 7)]}
    reply = "The cash rate is 4.85% [6]. Sources [1]\u2013[3] cover other banks."
    out = qa.compose("What is the cash rate?", research, lambda _p: reply, today="2026-12-11")
    assert [s["n"] for s in out["sources"]] == [1, 2, 3, 6]
    assert "- **[6]** [Page 6](https://example.org/6)" in out["answer"]
    assert "\n6. " not in out["answer"] and "\n1. " not in out["answer"]
    assert qa.cited_numbers("see [2] to [4] and [9]") == {2, 3, 4, 9}


def test_a_partial_quick_answer_is_explained_in_terms_of_its_sources():
    from prophet_agent.api import outcome
    quick = outcome.outcome_for("completed", {"status": "partial", "mode": "quick", "unverified": ["4.25"]}, {}, [])
    r = quick["reasons"][0]
    assert r["code"] == "unverified_figures" and r["figures"] == ["4.25"] and r["figures_label"] == "Not found in the sources"
    assert "sources" in r["user_reason"] and "files" not in r["next_step"] and "analysis results" not in r["user_reason"]
    full = outcome.outcome_for("completed", {"status": "partial", "unverified": ["4.25"]}, {}, [])["reasons"][0]
    assert "figures_label" not in full and "analysis results" in full["user_reason"]


def test_a_source_dated_after_today_carries_no_date():
    # Live 2026-12-11: a BLS page carried 2027-01-13, its next release, and was listed as that day's source.
    research = {"sources": [{"title": "CPI", "url": "https://www.bls.gov/cpi/", "date": "2027-01-13",
                             "passages": [{"text": "The CPI rose 3.7 percent over the last 12 months."}]},
                            {"title": "TE", "url": "https://example.org/te", "date": "2026-12-11",
                             "passages": [{"text": "Annual inflation 3.7% in November."}]}]}
    out = qa.compose("What is US CPI?", research, lambda p: "US CPI is 3.7% [1][2].", today="2026-12-11")
    assert [s["date"] for s in out["sources"]] == [None, "2026-12-11"]
    assert "2027-01-13" not in out["answer"]
    seen = []
    qa.compose("What is US CPI?", research, lambda p: seen.append(p) or "US CPI is 3.7% [1].", today="2026-12-11")
    assert "2027-01-13" not in seen[0]
