"""Research lanes: many sub-agents at once, each with its own loop, a shared board, failure isolation and replay stability
(runtime/lanes.py; owner request 2026-11-27)."""
from __future__ import annotations

import threading

import pytest

from prophet_agent.runtime import lanes
from prophet_agent.runtime.goal import PLAN_SCHEMA, GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store
from prophet_agent.nim.schema import validate


class LaneBrain:
    """Plans by the brief a loop works on, so concurrent lanes cannot swap scripts. Counts calls."""

    def __init__(self, lead, lane_plans=None, fail_marker=None):
        self.lead = list(lead)
        self.lane_plans = {k: list(v) for k, v in (lane_plans or {}).items()}
        self.fail_marker = fail_marker
        self.lock = threading.Lock()
        self.calls = 0
        self.seen: dict[str, list[str]] = {}

    def decide(self, messages, schema, name):
        with self.lock:
            self.calls += 1
            text = messages[1]["content"]
            head = text.split("Available tools")[0]
            task = head.split("Task: ", 1)[1].split("\n", 1)[0] if "Task: " in head else ""
            if self.fail_marker and self.fail_marker == task:
                raise ValueError("this lane's model broke")
            if name == "eval":
                return {"verdict": "met", "reason": "enough", "answer": "lane report" if "research lane" in head else "final",
                        "findings": ["a finding"]}
            for marker, plans in self.lane_plans.items():
                if marker == task:
                    self.seen.setdefault(marker, []).append(text)
                    return plans.pop(0) if plans else {"action": "finish", "rationale": "done"}
            return self.lead.pop(0) if self.lead else {"action": "finish", "rationale": "done"}


def _tool(name, fn=None):
    return Tool(name, fn or (lambda args, key: {"ok": True, "echo": args}), idempotent=True)


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "lanes.sqlite")
    yield s
    s.close()


def _fan_out(n, **extra):
    return {"action": "lanes", "rationale": "broad question",
            "lanes": [{"task": f"angle {k}", "agent_type": "researcher", **extra} for k in range(n)]}


def test_the_plan_schema_accepts_up_to_fifty_lanes_and_requires_them():
    assert validate(_fan_out(50), PLAN_SCHEMA) is None
    assert validate(_fan_out(51), PLAN_SCHEMA) is not None
    assert validate({"action": "lanes", "rationale": "r"}, PLAN_SCHEMA) is not None


def test_twenty_lanes_run_on_a_bounded_pool_and_replay_without_new_model_calls(store):
    plans = {f"angle {k}": [{"action": "call_tool", "tool": "web_search", "args": {"q": f"q{k}"}, "rationale": "x"},
                            {"action": "finish", "rationale": "d"}] for k in range(20)}
    brain = LaneBrain([_fan_out(20), {"action": "finish", "rationale": "d"}], plans)
    tools = {"web_search": _tool("web_search")}
    mid = store.create_mission("g", {})
    out = Runtime(store).run(mid, goal_program("g", tools, brain, GoalConfig(lane_workers=6)))
    assert out["status"] == "completed"
    ev = out["result"]["evidence"]
    subs = [h for h in ev if h.get("kind") == "subagent"]
    assert len(subs) == 20 and len({s["agent_id"] for s in subs}) == 20 and all(s.get("lane") for s in subs)
    digest = next(h for h in ev if h.get("kind") == "lanes")
    assert len(digest["lanes"]) == 20 and digest["summary"].startswith("20 lanes")
    assert brain.calls > 20
    store.set_status(mid, "running")
    replay = LaneBrain([], {})
    Runtime(store).run(mid, goal_program("g", tools, replay, GoalConfig(lane_workers=6)))
    assert replay.calls == 0, "a resumed mission reads every lane's steps from the ledger"


def test_one_lane_failing_does_not_sink_the_others(store):
    brain = LaneBrain([_fan_out(3), {"action": "finish", "rationale": "d"}], {}, fail_marker="angle 1")
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", {"web_search": _tool("web_search")}, brain))
    assert out["status"] == "completed"
    digest = next(h for h in out["result"]["evidence"] if h.get("kind") == "lanes")
    statuses = {row["task"]: row["status"] for row in digest["lanes"]}
    assert statuses["angle 1"] == "failed" and statuses["angle 0"] == statuses["angle 2"] == "met"
    assert "this lane's model broke" in next(r for r in digest["lanes"] if r["task"] == "angle 1")["error"]


def test_a_lane_reads_board_messages_before_it_plans_and_cannot_ask_the_person(store):
    mid = store.create_mission("g", {})
    store.board_post(mid, "lead", "all", "note", "the RBA cash rate file is already downloaded as rba.csv")
    brain = LaneBrain([_fan_out(1), {"action": "finish", "rationale": "d"}],
                      {"angle 0": [{"action": "ask_user", "rationale": "x", "questions": [
                          {"question": "Which?", "header": "Pick", "multiSelect": False,
                           "options": [{"label": "A", "description": "a"}, {"label": "B", "description": "b"}]}]},
                          {"action": "finish", "rationale": "d"}]})
    out = Runtime(store).run(mid, goal_program("g", {"web_search": _tool("web_search")}, brain))
    assert out["status"] == "completed"
    lane = next(h for h in out["result"]["evidence"] if h.get("kind") == "subagent")
    inbox = [h for h in lane["evidence"] if h.get("kind") == "board"]
    assert inbox and "rba.csv" in inbox[0]["messages"][0]["text"]
    refused = [h for h in lane["evidence"] if h.get("kind") == "ask_user"]
    assert refused and "cannot ask the person" in refused[0]["error"]
    assert "research lane a1" in brain.seen["angle 0"][0] and "angle 0" in brain.seen["angle 0"][0]


def test_each_lane_prompt_names_the_other_lane_tasks(store):
    plans = {"RBA decisions": [{"action": "finish", "rationale": "done"}],
             "inflation measures": [{"action": "finish", "rationale": "done"}]}
    fanout = {"action": "lanes", "rationale": "parallel evidence",
              "lanes": [{"task": task, "agent_type": "researcher"} for task in plans]}
    brain = LaneBrain([fanout, {"action": "finish", "rationale": "done"}], plans)
    out = Runtime(store).run(store.create_mission("RBA cash rate", {}),
                             goal_program("RBA cash rate", {"web_search": _tool("web_search")}, brain))
    assert out["status"] == "completed"
    for own, sibling, sibling_id in (("RBA decisions", "inflation measures", "a2"),
                                     ("inflation measures", "RBA decisions", "a1")):
        prompt = brain.seen[own][0]
        assert "Other lanes cover:" in prompt
        assert sibling in prompt
        assert f"- {sibling_id}:" in prompt


def test_the_board_posts_reads_and_claims_topics_once(store):
    mid = store.create_mission("g", {})

    class _Ctx:
        def __init__(self):
            self.store, self.mission_id = store, mid

    a1 = lanes.board_tool(_Ctx(), "a1", ["a2"])
    a2 = lanes.board_tool(_Ctx(), "a2", ["a1"])
    assert a1.fn({"action": "claim", "topic": "RBA minutes 2026"}, "k1")["claimed"] is True
    taken = a2.fn({"action": "claim", "topic": "rba  minutes, 2026"}, "k2")
    assert taken["claimed"] is False and taken["by"] == "a1"
    a1.fn({"action": "post", "to": "a2", "kind": "question", "text": "Do you have the 2025 decisions?"}, "k3")
    a1.fn({"action": "post", "to": "a2", "kind": "question", "text": "Do you have the 2025 decisions?"}, "k3")   # retried call
    got = a2.fn({"action": "read"}, "k4")
    questions = [m for m in got["messages"] if m["kind"] == "question"]
    assert len(questions) == 1 and questions[0]["sender"] == "a1"
    assert {"topic": "rba minutes 2026", "by": "a1"} in got["claimed_topics"]
    assert a1.fn({"action": "read"}, "k5")["messages"] == [m for m in a1.fn({"action": "read"}, "k5")["messages"]
                                                           if m["sender"] != "a1"]
    with pytest.raises(ValueError, match="to must be"):
        a1.fn({"action": "post", "to": "a9", "text": "x"}, "k6")


def test_an_identical_web_call_by_another_lane_is_answered_from_the_first(store):
    fetched = []

    def search(args, key):
        fetched.append(args["q"])
        return {"ok": True, "hits": ["page"]}

    same = [{"action": "call_tool", "tool": "web_search", "args": {"q": "rba cash rate"}, "rationale": "x"},
            {"action": "finish", "rationale": "d"}]
    brain = LaneBrain([_fan_out(3), {"action": "finish", "rationale": "d"}],
                      {f"angle {k}": [dict(p) for p in same] for k in range(3)})
    out = Runtime(store).run(store.create_mission("g", {}),
                             goal_program("g", {"web_search": _tool("web_search", search)}, brain, GoalConfig(lane_workers=1)))
    assert out["status"] == "completed"
    assert fetched == ["rba cash rate"], "the page is fetched once for three lanes"
    shared = [h for s in out["result"]["evidence"] if s.get("kind") == "subagent" for h in s["evidence"]
              if isinstance(h.get("result"), dict) and "shared_from_step" in h["result"]]
    assert len(shared) == 2


def test_a_lane_cannot_start_lanes():
    class Cfg:
        depth = 1
    assert "cannot start lanes" in lanes.run_lanes(None, None, _fan_out(2), {}, Cfg(), "", [], None, 100_000)[0]["error"]


def test_a_nested_planner_is_not_offered_lanes_or_delegate():
    """Round 20261128-063203: sub-agents planned "lanes" 924 times in VNUNEMP and 14 times in a row in SPX and EPL; each
    was refused and planned again."""
    from prophet_agent.runtime.goal import PLAN_SCHEMA_NESTED
    assert PLAN_SCHEMA_NESTED["properties"]["action"]["enum"] == ["call_tool", "ask_user", "finish"]
    assert validate(_fan_out(2), PLAN_SCHEMA_NESTED) is not None
    assert validate({"action": "call_tool", "tool": "web_search", "args": {}, "rationale": "r"}, PLAN_SCHEMA_NESTED) is None
    assert "lanes" in PLAN_SCHEMA["properties"]["action"]["enum"], "the lead keeps them"


def test_the_same_briefs_are_not_started_again(store):
    """Live AURATE re-sent the same six lane briefs fifteen times in a row."""
    done = {f"angle {k}": [{"action": "finish", "rationale": "d"}] for k in range(3)}
    brain = LaneBrain([_fan_out(2), _fan_out(3), _fan_out(2), {"action": "finish", "rationale": "d"}], done)
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", {"web_search": _tool("web_search")}, brain))
    ev = out["result"]["evidence"]
    subs = [h for h in ev if h.get("kind") == "subagent"]
    assert sorted(s["task"] for s in subs) == ["angle 0", "angle 1", "angle 2"], "only the new brief ran the second time"
    digests = [h for h in ev if h.get("kind") == "lanes"]
    assert digests[1]["not_started_again"] and len(digests[1]["lanes"]) == 1
    assert "already ran" in digests[2]["error"]


def test_a_lane_that_fell_short_can_be_sent_again_with_another_method(store):
    """Run through the ledger, because the stored record is what the next plan is compared with (FOURDAY, 2026-12-22)."""
    def plan(method):
        p = _fan_out(1)
        p["lanes"][0]["constraints"] = method
        return p
    short = {"angle 0": [{"action": "finish", "rationale": "d"}] * 8}
    brain = LaneBrain([plan("search"), plan("search"), plan("read the report"), {"action": "finish", "rationale": "d"}], short)
    judge = brain.decide

    def decide(messages, schema, name):
        out = judge(messages, schema, name)
        lane = "research lane" in messages[1]["content"].split("Available tools")[0]
        return {"verdict": "not_met", "reason": "nothing found", "answer": ""} if name == "eval" and lane else out
    brain.decide = decide
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", {"web_search": _tool("web_search")}, brain))
    ev = out["result"]["evidence"]
    ran = [h for h in ev if h.get("kind") == "subagent" and h.get("lane")]
    assert [h["status"] != "met" for h in ran] == [True, True], "the changed method ran, the word-for-word repeat did not"
    assert "word for word" in [h for h in ev if h.get("kind") == "lanes"][1]["error"]


def test_a_brief_can_name_mission_tools_outside_its_type(store):
    """Live AURATE: analyst lanes sent to download drivers reported "download_open_data is not available"."""
    plan = {"action": "lanes", "rationale": "drivers",
            "lanes": [{"task": "download and test the yield", "agent_type": "analyst",
                       "tools": ["download_open_data", "sandbox_python"]}]}
    lane = {"download and test the yield": [{"action": "call_tool", "tool": "download_open_data", "args": {"s": 1},
                                             "rationale": "x"}, {"action": "finish", "rationale": "d"}]}
    brain = LaneBrain([plan, {"action": "finish", "rationale": "d"}], lane)
    tools = {"download_open_data": _tool("download_open_data"), "sandbox_python": _tool("sandbox_python")}
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", tools, brain))
    sub = next(h for h in out["result"]["evidence"] if h.get("kind") == "subagent")
    assert "download_open_data" in sub["tools"]
    assert any(e.get("tool") == "download_open_data" and "result" in e for e in sub.get("evidence") or [])


def test_a_lane_that_stops_on_its_own_allowance_keeps_what_it_read(store):
    """Gold round 20261204-045512: lane a7 read a forecast page, then reached its call allowance; its report was stored empty,
    so a figure the lead took from the board failed the answer as one no tool had printed."""
    from prophet_agent.runtime.runner import BudgetExceeded

    class BudgetBrain(LaneBrain):
        def decide(self, messages, schema, name):
            head = messages[1]["content"].split("Available tools")[0]
            if "Task: angle 0" in head and name != "eval" and self.calls_for_lane >= 1:
                raise BudgetExceeded("max_delegated_calls")
            if "Task: angle 0" in head and name != "eval":
                self.calls_for_lane += 1
            return super().decide(messages, schema, name)
        calls_for_lane = 0

    page = {"ok": True, "text": "Goldman cuts gold forecasts to $4,150 for 2026, $4,800 for 2027"}
    plans = {"angle 0": [{"action": "call_tool", "tool": "web_search", "args": {"q": "goldman"}, "rationale": "x"}]}
    brain = BudgetBrain([_fan_out(1), {"action": "finish", "rationale": "d"}], plans)
    tools = {"web_search": _tool("web_search", lambda args, key: page)}
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", tools, brain))
    assert out["status"] == "completed"
    sub = next(h for h in out["result"]["evidence"] if h.get("kind") == "subagent")
    assert sub["status"] == "budget" and "allowance" in sub["reason"]
    assert sub["evidence"], "the lane's tool results are kept"
    assert "$4,800 for 2027" in str(sub["evidence"])
    assert "4,800" not in __import__("prophet_agent.runtime.grounding", fromlist=["x"]).unverified(
        "Goldman's end-2027 target is $4,800.", out["result"]["evidence"], "")


def test_a_researcher_lane_is_not_asked_to_write_the_series():
    """Gold round 20261204-093648: four plans sent researcher lanes to deliver "out/series.json"; a researcher has no sandbox, both
    lanes reported the values were never printed, and the mission ended partial after 61 minutes with no series."""
    class Cfg:
        depth = 0
    brief = {"action": "lanes", "rationale": "series not available",
             "lanes": [{"agent_type": "researcher", "name": "Gold price series open",
                        "task": "Search for gold price series in open data sources", "deliverable": "out/series.json with gold price series",
                        "tools": ["search_open_data", "download_open_data"]}]}
    out = lanes.run_lanes(None, None, brief, {}, Cfg(), "", [], None, 100_000)
    assert len(out) == 1 and "cannot write files" in out[0]["error"] and "pl.save_series" in out[0]["error"]
    briefing = {"action": "lanes", "rationale": "events", "lanes": [
        {"agent_type": "researcher", "task": "Find the latest news on central bank gold buying",
         "deliverable": "A dated briefing: the current regime and level, each with source id, site and date"}]}
    # a reading brief is not refused (it proceeds to the checks after this one; with no store it fails there, not here)
    try:
        res = lanes.run_lanes(None, None, briefing, {}, Cfg(), "", [], None, 100_000)
        assert "cannot write files" not in str(res)
    except AttributeError:
        pass
    analyst = {"action": "lanes", "rationale": "x", "lanes": [{"agent_type": "analyst", "task": "Extract the gold column",
                                                              "deliverable": "out/series.json"}]}
    try:
        res = lanes.run_lanes(None, None, analyst, {}, Cfg(), "", [], None, 100_000)
        assert "cannot write files" not in str(res)
    except AttributeError:
        pass


def test_a_researcher_lane_gets_driver_map_and_is_told_to_record_what_it_finds(store):
    """Round 20261210-181102 (AURATE f3f4ae03): researcher lanes had no driver_map, so 19 sub-agents fetched 167 pages and
    recorded 4 findings while the fundamentals check refused the finish for unrecorded driver research."""
    task = "find the RBA forward guidance"
    plan = {"action": "lanes", "rationale": "drivers", "lanes": [{"task": task, "agent_type": "researcher"}]}
    marker = task                                             # the Task line; the record line follows after a blank line
    lane = {marker: [{"action": "call_tool", "tool": "driver_map",
                      "args": {"action": "record", "family": "monetary_policy"}, "rationale": "record"},
                     {"action": "finish", "rationale": "d"}]}
    brain = LaneBrain([plan, {"action": "finish", "rationale": "d"}], lane)
    tools = {"web_search": _tool("web_search"), "driver_map": _tool("driver_map")}
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", tools, brain))
    sub = next(h for h in out["result"]["evidence"] if h.get("kind") == "subagent")
    assert "driver_map" in sub["tools"] and sub["task"] == task
    assert "Before you finish, record each driver" in brain.seen[marker][0], "the lane's prompt carries the record line"
    assert any(e.get("tool") == "driver_map" for e in sub.get("evidence") or [])


def test_lanes_without_driver_map_in_the_mission_are_unchanged():
    spec, lane = {"task": "angle 0", "agent_type": "researcher"}, {"brief": "b"}
    assert lanes._with_recording(spec, {"web_search": _tool("web_search")}, lane) == (spec, lane)
    analyst = {"task": "x", "agent_type": "analyst"}
    assert lanes._with_recording(analyst, {"driver_map": _tool("driver_map")}, lane) == (analyst, lane)


def test_a_researcher_lane_named_without_a_search_tool_gets_one_from_the_mission():
    # Audit 2026-12-20 (INFL_UK): a lead named download_open_data only for a researcher lane, so the lane's web_research and
    # web_fetch calls were refused as unknown tools. The lane keeps the lead's list and gains one search tool.
    spec = {"task": "angle 0", "agent_type": "researcher", "tools": ["download_open_data"]}
    tools = {"web_research": _tool("web_research"), "web_search": _tool("web_search"), "download_open_data": _tool("download_open_data")}
    out, _ = lanes._with_recording(spec, tools, {"brief": "b"})
    assert out["tools"] == ["download_open_data", "web_research"]


def test_a_researcher_lane_already_named_with_a_search_tool_is_unchanged():
    spec = {"task": "angle 0", "agent_type": "researcher", "tools": ["web_fetch"]}
    tools = {"web_research": _tool("web_research"), "web_fetch": _tool("web_fetch")}
    assert lanes._with_recording(spec, tools, {"brief": "b"})[0] == spec


def test_a_non_researcher_lane_is_not_given_search_tools():
    spec = {"task": "x", "agent_type": "analyst", "tools": ["sandbox_python"]}
    tools = {"web_research": _tool("web_research"), "sandbox_python": _tool("sandbox_python")}
    assert lanes._with_recording(spec, tools, {"brief": "b"})[0] == spec
