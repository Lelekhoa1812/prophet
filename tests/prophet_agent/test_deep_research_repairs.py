"""Deep research repairs (2026-12-23): a topic has one claimant, no cap on how many sub-agents a mission starts, a figure is
checked against the citing agent's own reads, the digest says what it left out, a long brief never cuts a predecessor's
findings, an explicit recency is kept, and a figure with a current value is looked up whatever the question type."""
from __future__ import annotations

import threading

import pytest

from prophet_agent.runtime import grounding as gr
from prophet_agent.runtime import lanes, research_plan as rp
from prophet_agent.runtime.goal import BRANCH_BLOCK, GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime
from prophet_agent.runtime.store import Store
from prophet_agent.tools import research_tools as rt
from tests.prophet_agent.test_lane_successors import HandoffBrain
from tests.prophet_agent.test_lanes import _fan_out, _tool


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "deep.sqlite")
    yield s
    s.close()


class _Ctx:
    def __init__(self, store, mission_id):
        self.store, self.mission_id = store, mission_id


# 1. One topic, one claimant.

def test_a_stale_read_cannot_let_a_second_lane_take_a_claimed_topic(store, monkeypatch):
    mid = store.create_mission("g", {})
    a1 = lanes.board_tool(_Ctx(store, mid), "a1", ["a2"])
    a2 = lanes.board_tool(_Ctx(store, mid), "a2", ["a1"])
    real_read = store.board_read

    def stale_claims(mission_id, reader=None, after=0, limit=50, kinds=None):
        # a2 reads the board just before a1's claim lands: the window the read-then-post check left open
        if kinds == ("claim",):
            return []
        return real_read(mission_id, reader, after=after, limit=limit, kinds=kinds)

    monkeypatch.setattr(store, "board_read", stale_claims)
    assert a1.fn({"action": "claim", "topic": "RBA minutes 2026"}, "k1")["claimed"] is True
    taken = a2.fn({"action": "claim", "topic": "rba minutes 2026"}, "k2")
    assert taken["claimed"] is False and taken["by"] == "a1"


def test_concurrent_claims_on_one_topic_have_exactly_one_winner(store):
    mid = store.create_mission("g", {})
    boards = [lanes.board_tool(_Ctx(store, mid), f"a{k}", []) for k in range(1, 9)]
    results: list[dict] = []
    gate = threading.Barrier(len(boards))

    def claim(board, k):
        gate.wait()
        results.append(board.fn({"action": "claim", "topic": "gold price 2026"}, f"claim-{k}"))

    threads = [threading.Thread(target=claim, args=(b, k)) for k, b in enumerate(boards)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(1 for r in results if r.get("claimed")) == 1


def test_a_store_claim_is_refused_for_a_second_sender_and_a_retry_returns_the_first(store):
    mid = store.create_mission("g", {})
    assert store.board_claim(mid, "a1", "rba minutes", "k1")["claimed"] is True
    assert store.board_claim(mid, "a2", "rba minutes", "k2") == {"claimed": False, "by": "a1", "topic": "rba minutes"}
    assert store.board_claim(mid, "a1", "rba minutes", "k1")["claimed"] is True, "a retried claim returns the first"


# 2. No mission cap on sub-agents (owner, 1 January 2027: a cap can end a mission before its goal is met).

def test_a_mission_past_150_sub_agents_can_still_start_lanes_and_a_successor(store):
    def one_agent(ctx, brain, spec, number, tools, cfg, context, history, lane=None):
        return {"kind": "subagent", "agent_id": f"a{number}", "name": spec["task"], "agent_type": spec["agent_type"],
                "task": spec["task"], "status": "failed" if number == 151 else "met", "answer": "", "evidence": []}

    def program(ctx):
        history = [{"kind": "subagent", "agent_id": f"a{k}", "task": f"earlier {k}"} for k in range(1, 151)]
        ran = lanes.run_lanes(ctx, None, _fan_out(3), {}, GoalConfig(), "", history, one_agent, BRANCH_BLOCK)
        return {"status": "met", "ran": ran}

    out = Runtime(store).run(store.create_mission("g", {}), program)
    ran = out["result"]["ran"]
    assert not [h for h in ran if h.get("error")], ran
    assert [h["agent_id"] for h in ran if h.get("kind") == "subagent"] == ["a151", "a152", "a153", "a154"]


# 3. A figure attributed to a sub-agent is found in that sub-agent's report or reads.

def test_a_figure_a_lead_tool_printed_does_not_pass_a_citation_to_another_agent():
    empty = {"kind": "subagent", "agent_id": "a7", "name": "Staff survey", "status": "partial",
             "answer": "No survey results could be read.", "evidence": []}
    lead_read = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://x"}, "result": {"text": "35 to 40 per cent"}}
    text = 'Staff surveys show 35-40% cannot cope [our research on "Staff survey"].'
    assert {b.rstrip("%") for b in gr.miscited(text, [empty, lead_read], "")} == {"35", "40"}


def test_a_figure_in_the_cited_agents_own_reads_passes():
    survey = {"kind": "subagent", "agent_id": "a7", "name": "Staff survey", "status": "met", "answer": "Done.",
              "evidence": [{"kind": "tool", "tool": "web_fetch", "result": {"text": "35 to 40 per cent"}}]}
    assert gr.miscited('Staff surveys show 35-40% cannot cope [our research on "Staff survey"].', [survey], "") == []


# 4. The digest says what it left out; a successor's brief is cut, its predecessor's work is not.

def test_the_digest_says_how_many_findings_figures_and_files_it_left_out():
    results = [{"agent_id": "a1", "status": "met", "task": "t",
                "findings": [f"finding {i}" for i in range(7)],
                "figures": [{"name": f"n{i}", "value": str(i)} for i in range(9)],
                "files": [{"path": f"f{i}"} for i in range(8)]}]
    row = lanes._digest(results, [])["lanes"][0]
    assert row["left_out"] == {"findings": 3, "figures": 3, "files": 2}


def test_a_long_brief_is_cut_and_the_predecessors_work_is_kept_whole():
    task = "Find the table. " + "x" * 5_000
    work = "FOUND-MARK " + "y" * 2_400
    obs = {"answer": work, "reason": "repeating the same step", "evidence": []}
    out = lanes.handoff_task(task, obs, "a3")
    assert "HANDOFF from lane a3" in out
    assert work[:lanes.SUCCESSOR_HANDOFF] in out, "the earlier lane's findings are not cut"
    assert out.startswith("Find the table.") and "x" * 5_000 not in out
    assert len(out) <= lanes.SUCCESSOR_HANDOFF + 1_800 + 200


# 5. An explicit recency is kept.

def test_an_explicit_recency_is_kept_even_for_a_dataset_or_monthly_query():
    assert rt._recency({"recency": "year"}, ["Vietnam unemployment quarterly data download"]) == rt.RECENCY["year"]
    assert rt._recency({"recency": "year"}, ["Vietnam monthly statistics", "Vietnam election news"]) == rt.RECENCY["year"]
    assert rt._recency({}, ["Vietnam monthly data"]) == (None, None), "no recency asked, none applied"


# 6. A number with a current value is looked up for any question type.

def test_a_number_the_question_measures_is_looked_up_whatever_its_type():
    plan = {"question_type": "explain", "decision": "d", "factors": [], "set_aside": [], "catalogue": "none", "place": "",
            "measured": {"what": "electric car share of new sales", "a_number": True, "where": "VFACTS"}}
    assert rp.measured(plan) == "electric car share of new sales"
    assert "electric car share" in rp.block(plan)
    assert rp.measured({**plan, "measured": {**plan["measured"], "a_number": False}}) == ""


# 7-9. Contrary evidence, conflicts between lanes, and the as-of date of every figure.

def _verdict(**extra):
    return {"verdict": "met", "reason": "enough", "answer": "a report", "findings": ["a finding"], **extra}


def test_the_sub_report_schema_takes_unit_as_of_source_and_contrary_optionally():
    from prophet_agent.nim.schema import validate
    from prophet_agent.runtime import goal
    schema = lanes.extend_sub_schema(goal.SUB_EVAL_SCHEMA)
    figure = {"name": "electric share of new car sales", "value": "25", "unit": "%", "as_of": "2026-11", "source": "S4"}
    assert validate(_verdict(figures=[figure], contrary=["Fleet sales fell in October (2026-10)."]), schema) is None
    assert validate(_verdict(figures=[{"name": "share", "value": "25"}]), schema) is None, "the new fields are optional"
    assert validate(_verdict(contrary=["x"] * 5), schema) is not None, "at most four contrary points"
    assert validate(_verdict(figures=[{**figure, "colour": "red"}]), schema) is not None, "no other fields"
    assert lanes.extend_sub_schema(goal.SUB_EVAL_SCHEMA)["required"] == goal.SUB_EVAL_SCHEMA["required"]


def test_a_report_keeps_each_figures_fields_and_its_contrary_evidence_into_the_digest():
    fig = {"name": "share", "value": "25", "unit": "%", "as_of": "2026-11", "source": "S4", "sourced": True}
    row = lanes._digest([{"agent_id": "a1", "status": "met", "figures": [fig], "contrary": ["Sales fell (2026-10)."]}], [])["lanes"][0]
    assert row["figures"][0] == {"name": "share", "value": "25", "unit": "%", "as_of": "2026-11", "source": "S4", "sourced": True}
    assert row["contrary"] == ["Sales fell (2026-10)."]
    undated = lanes._digest([{"agent_id": "a2", "status": "met", "figures": [{"name": "n", "value": "1"}]}], [])["lanes"][0]
    assert undated["figures"][0]["as_of"] is None, "a figure with no date says so"


def test_two_lanes_giving_different_values_for_one_figure_are_listed_as_a_conflict():
    a1 = {"agent_id": "a1", "status": "met", "figures": [{"name": "EV share of new car sales", "value": "14.5", "unit": "%",
                                                          "as_of": "2026-11", "source": "S1"}]}
    a2 = {"agent_id": "a2", "status": "met", "figures": [{"name": "ev share of new car sales", "value": "25", "unit": "%",
                                                          "as_of": "2026-11", "source": "S4"}]}
    digest = lanes._digest([a1, a2], [])
    (c,) = digest["conflicts"]
    assert c["as_of"] == "2026-11" and c["unit"] == "%"
    assert {(v["lane"], v["value"]) for v in c["values"]} == {("a1", "14.5"), ("a2", "25")}
    assert "conflict" in digest["summary"] and "resolve" in c["action"]


def test_figures_that_agree_or_differ_only_in_date_unit_or_lane_are_not_conflicts():
    base = {"name": "share", "value": "14.5", "unit": "%", "as_of": "2026-11"}
    same = lanes._digest([{"agent_id": "a1", "figures": [base]},
                          {"agent_id": "a2", "figures": [{**base, "value": "14.52"}]}], [])
    other_date = lanes._digest([{"agent_id": "a1", "figures": [base]},
                                {"agent_id": "a2", "figures": [{**base, "value": "25", "as_of": "2026-10"}]}], [])
    other_unit = lanes._digest([{"agent_id": "a1", "figures": [base]},
                                {"agent_id": "a2", "figures": [{**base, "value": "25", "unit": "$m"}]}], [])
    one_lane = lanes._digest([{"agent_id": "a1", "figures": [base, {**base, "value": "25"}]}], [])
    undated = lanes._digest([{"agent_id": "a1", "figures": [{**base, "as_of": ""}]},
                             {"agent_id": "a2", "figures": [{**base, "as_of": "", "value": "25"}]}], [])
    for digest in (same, other_date, other_unit, one_lane, undated):
        assert "conflicts" not in digest


def test_the_planner_is_told_to_date_headline_figures_and_to_resolve_conflicts():
    from prophet_agent import prompts
    text = " ".join(prompts.current("planner").text.split())
    assert "as-of date" in text and "conflicts" in text
    assert prompts.current("planner").version == "planner.v53"


def test_the_lead_accepts_dated_figures_and_contrary_evidence_from_a_researcher():
    from prophet_agent.runtime import goal
    props = goal.SUB_EVAL_SCHEMA["properties"]
    assert {"unit", "as_of", "source"} <= set(props["figures"]["items"]["properties"])
    assert "contrary" in props
    view = goal._view({"kind": "subagent", "agent_id": "a1", "contrary": ["2026-11: ABS shows a fall"]})
    assert view["contrary"] == ["2026-11: ABS shows a fall"]
