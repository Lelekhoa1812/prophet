import pytest

from scripts.workflows.capability_probe import _case_goal, _case_succeeded, make_probe_tool


def test_probe_echo_accepts_only_the_expected_nonce():
    expected = "nonce-123"
    observed = []
    tool = make_probe_tool(expected, observed)

    assert tool.fn({"nonce": expected}, "key") == {"receipt": "probe_echo_verified", "nonce": expected}
    assert observed == [{"args": {"nonce": expected}, "result": {"receipt": "probe_echo_verified", "nonce": expected}}]
    with pytest.raises(ValueError, match="did not match"):
        tool.fn({"nonce": "other"}, "key")
    with pytest.raises(ValueError, match="exactly the nonce"):
        tool.fn({"nonce": expected, "extra": True}, "key")


def test_capability_case_selects_four_skills_and_canary_tool_with_links():
    goal, expected = _case_goal("capability", "nonce-456", ("one", "two", "three", "four"))
    assert expected == ["one", "two", "three", "four", "probe_echo"]
    assert all(f"prophet:skill/{name}" in goal for name in expected[:4])
    assert "prophet:tool/probe_echo" in goal and "nonce-456" in goal


def test_context_case_requests_write_search_patch_and_read():
    goal, expected = _case_goal("context", "nonce-789", ("one", "two", "three", "four"))
    assert expected[-1] == "context_files"
    assert all(action in goal for action in ("write", "search", "patch", "read"))
    assert "PATCHED_nonce-789" in goal and "prophet:tool/context_files" in goal
    assert "report its final content and version" in goal


@pytest.mark.parametrize("status", ["checkpoint", "failed", "partial", "cancelled", "running"])
def test_noncompleted_mission_never_counts_as_success(status):
    assert not _case_succeeded(status=status, outcome={"status": "met", "stop_reason": "done_verified"},
                                capability_load_verified=True, load_preceded_first_request=True,
                                execution_verified=True)


@pytest.mark.parametrize("outcome", [{"status": "partial", "stop_reason": "partial_unverified"},
                                      {"status": "met", "stop_reason": "stalled"}, {}])
def test_nonmet_or_unverified_outcome_never_counts_as_success(outcome):
    assert not _case_succeeded(status="completed", outcome=outcome, capability_load_verified=True,
                                load_preceded_first_request=True, execution_verified=True)
