"""Round 3 follow-up (A3-06, A4-08, A3-08): the data facts (file and last date) that a brief names, and the research trigger
fires on pollution goals. The harness no longer writes a researcher brief (owner decision, 2026-12-22). Motivation: web_research now refuses to search a regional family without a
region and places dated events against data_end, but the harness brief named neither, so a Beijing PM2.5 mission was
never researched and an electricity researcher would get region_unknown on every call."""
from prophet_agent.runtime import goal as g
from prophet_agent.runtime.runner import Tool


def _inspect_full():
    return {"kind": "tool", "tool": "inspect_data", "args": {"file": "PRSA_Data_Beijing.csv"},
            "result": {"file": "PRSA_Data_Beijing.csv", "run_id": "ab" * 16,
                       "profile": {"rows": 10, "columns": [
                           {"name": "date", "kind": "time", "first": "2013-03-01 00:00:00", "last": "2017-02-28 23:00:00"},
                           {"name": "PM2.5", "kind": "number"}]}}}


def _inspect_compact():
    return {"kind": "tool", "tool": "inspect_data", "args": {},
            "result": {"file": "load.csv", "columns": ["ts: time, first=2011-01-01 00:00:00, last=2014-12-31 23:45:00; e.g. []",
                                                       "MT_001: number, min=0.0; e.g. []"]}}


def test_data_facts_read_the_full_profile_and_the_compact_view():
    assert g._data_facts([_inspect_full()]) == {"files": ["PRSA_Data_Beijing.csv"], "data_end": "2017-02-28"}
    assert g._data_facts([_inspect_compact()]) == {"files": ["load.csv"], "data_end": "2014-12-31"}
    assert g._data_facts([]) == {"files": [], "data_end": None}


def test_pollution_goals_trigger_research():
    for text in ("Forecast PM2.5 for the next 7 days", "forecast pm10 at each station", "air quality outlook next week",
                 "forecast pollution levels"):
        assert g.EXTERNAL_GOAL.search(text), text


def test_a_pollution_goal_gets_no_harness_researcher_brief():
    # Owner decision, 2026-12-22: the harness no longer starts a researcher, so it writes no brief for one. The planner asks for
    # outside context itself, and web_research's own region and data_end checks still apply to that call.
    tools = {"web_research": Tool("web_research", lambda a, k: {}, idempotent=True),
             "sandbox_python": Tool("sandbox_python", lambda a, k: {}, idempotent=False)}
    assert g._harness_plan("Forecast PM2.5 for the next 7 days", [_inspect_full()], tools) is None
