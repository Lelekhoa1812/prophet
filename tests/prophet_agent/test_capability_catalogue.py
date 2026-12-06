from types import SimpleNamespace

import pytest

from prophet_agent.catalogue import skill_catalogue, tool_catalogue, validate_catalogue


def test_skill_catalogue_keeps_legacy_id_and_exposes_compact_alias():
    row = skill_catalogue([{"name": "choose_model", "summary": "Choose a model.", "title": "Choose model by backtest",
                            "aliases": ["choose-model-by-backtest"]}])[0]
    assert row["name"] == row["id"] == row["command"] == "choose_model"      # Mission 16: the id is the short command
    assert row["title"] == "Choose model by backtest" and row["aliases"] == ["choose-model-by-backtest"]
    assert skill_catalogue([{"name": "seasonality", "summary": "s"}])[0]["title"] == "Seasonality"
    assert row["group"] and row["usage"] == "playbook" and row["visibility"] == "user"


def test_skill_aliases_are_unique_and_at_most_three_words():
    rows = skill_catalogue([{"name": "sample"}, {"name": "another-sample"}])
    assert all(len(row["command"].split("_")) <= 3 for row in rows)
    with pytest.raises(ValueError, match="duplicate skill command"):
        skill_catalogue([{"name": "alpha"}, {"name": "alpha"}])


def test_tools_keep_execution_name_and_hide_internal_helpers_from_user_menu():
    tools = [SimpleNamespace(name="inspect_data", title="Inspect", activity="Inspecting", doc="Inspect data"),
             SimpleNamespace(name="notes", title="Notes", activity="Saving notes", doc="Internal context")]
    rows = tool_catalogue(tools)
    assert rows[0]["name"] == rows[0]["id"] == "inspect_data"
    assert rows[0]["command"] == "inspect_data"
    assert rows[0]["visibility"] == "user"
    assert rows[1]["name"] == "notes" and rows[1]["visibility"] == "agent"
    assert rows[1]["group"] == "Memory and coordination"        # Mission 17: runtime tools have a feature group too
    assert tool_catalogue([SimpleNamespace(name="brand_new_tool", doc="d")])[0]["group"] == "Agent tools"   # unknown: fallback


def test_tool_aliases_are_short_and_unique():
    tools = [SimpleNamespace(name="inspect_data", title="Inspect"),
             SimpleNamespace(name="web_search", title="Search")]
    rows = [row for row in tool_catalogue(tools) if row["visibility"] == "user"]
    aliases = [row["command"] for row in rows]
    assert len(aliases) == len(set(aliases))
    assert all(len(alias.split("_")) <= 3 for alias in aliases)


def test_skill_metadata_overrides_are_used():
    row = skill_catalogue([{"name": "new-skill", "title": "New Skill", "command": "new_alias",
                            "group": "Research", "usage": "research", "visibility": "user"}])[0]
    assert (row["command"], row["group"], row["usage"], row["visibility"]) == (
        "new_alias", "Research", "research", "user")


def test_cross_kind_command_collisions_are_rejected():
    skills = [{"name": "research_playbook", "command": "web_research"}]
    tools = [SimpleNamespace(name="web_research")]
    with pytest.raises(ValueError, match="duplicate catalogue command 'web_research'"):
        validate_catalogue(skills, tools)


def test_catalogue_uses_distinct_usage_groups():
    skills = skill_catalogue([{"name": "profile_data"}, {"name": "market_research"},
                              {"name": "handover"}, {"name": "choose_model"}])
    assert {row["group"] for row in skills} == {
        "Profiling and preparation", "Research", "Reporting", "Modelling and validation"}


def test_mission16_every_default_tool_has_a_feature_group_and_a_short_snake_name():
    import re
    from prophet_agent.tools import default_tools
    rows = tool_catalogue(default_tools().values())
    assert [r["name"] for r in rows if r["group"] == "Agent tools"] == []
    assert [r["name"] for r in rows if not re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+){0,2}", r["name"])] == []
