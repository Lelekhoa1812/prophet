import pytest

from prophet_agent.runtime.commands import Command, mission_brief, parse_command, validate_orchestration_plan


@pytest.mark.parametrize("text,expected", [
    ("/agents find the unemployment release", Command("agents", "find the unemployment release")),
    ("  /btw explain the distinction", Command("btw", "explain the distinction")),
    ("agents: compare the two sources", Command("agents", "compare the two sources")),
    ("btw: give me the date", Command("btw", "give me the date")),
    ("/agents", Command("agents", "")),
    ("/btw", Command("btw", "")),
])
def test_explicit_leading_commands(text, expected):
    assert parse_command(text) == expected


@pytest.mark.parametrize("text", [
    "Please use /agents to find this",
    "I mentioned /btw earlier",
    "`/agents find two sources`",
    "```text\n/agents do this\n```",
    "/agent find something",
    "/agents/data/file.csv",
    "./agents/file.csv",
    "ordinary text with agents: embedded",
    "btw we should consider this",
])
def test_not_a_command_when_mentioned_quoted_or_path_like(text):
    assert parse_command(text) is None


def test_structured_frontend_command_and_unrecognized_shape():
    assert parse_command({"type": "prophet:command", "command": "/agents", "task": "Compare paths"}) == \
        Command("agents", "Compare paths")
    assert parse_command({"type": "other", "command": "agents", "task": "x"}) is None
    with pytest.raises(ValueError, match="command must be agents or btw"):
        parse_command({"type": "prophet:command", "command": "delegate", "task": "x"})


def test_bare_command_can_be_identified_but_cannot_start_a_mission():
    cmd = parse_command("/agents")
    assert cmd == Command("agents", "")
    with pytest.raises(ValueError, match="Input required"):
        mission_brief(cmd)
    with pytest.raises(ValueError, match="Input required"):
        mission_brief(Command("btw", "  "))


def test_agents_brief_preserves_request_and_sets_objective_plan_deliverable_and_constraints():
    request = "Compare the two public release dates for the unemployment series."
    brief = mission_brief(Command("agents", request))
    assert request in brief
    assert "Objective:" in brief and "Plan:" in brief and "Deliverable:" in brief and "Constraints:" in brief
    assert "at least two agents" in brief
    assert "agent_messages" in brief and "main" in brief


def test_btw_brief_keeps_the_side_request_verbatim():
    request = "What does this warning mean?"
    brief = mission_brief(Command("btw", request))
    assert request in brief
    assert "side request" in brief


@pytest.mark.parametrize("plan", [
    {"action": "call_tool"},
    {"action": "finish"},
    {"action": "delegate", "task": "one task"},
    {"action": "lanes", "lanes": [{"task": "one lane"}]},
])
def test_orchestration_must_start_with_fanout_of_at_least_two(plan):
    assert validate_orchestration_plan(plan)


@pytest.mark.parametrize("plan", [
    {"action": "delegate", "tasks": [{"task": "Find release dates"}, {"task": "Read revision notes"}]},
    {"action": "lanes", "lanes": [{"task": "Inspect data"}, {"task": "Find official source"}]},
])
def test_distinct_fanout_plan_is_accepted(plan):
    assert validate_orchestration_plan(plan) is None


def test_fanout_rejects_duplicate_or_blank_target_tasks():
    assert "distinct" in validate_orchestration_plan({"action": "delegate", "tasks": [
        {"task": "Find dates"}, {"task": "  find   dates  "}]})
    assert "non-empty" in validate_orchestration_plan({"action": "lanes", "lanes": [
        {"task": "Inspect data"}, {"task": " "}]})
