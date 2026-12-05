"""Live context probe: SHA-256 was mistaken for an unsupported measured value."""
from prophet_agent.runtime.grounding import figures, unverified


def test_standard_hash_algorithm_name_is_a_label_but_version_and_measurements_are_checked():
    assert figures("File version 2 (SHA-256 digest).") == ["2"]
    assert figures("SHA-512 and SHA-1 are algorithm names; measured count 256.") == ["256"]
    assert figures("SHA-999 is not a known algorithm label here.") == ["999"]
    history = [{"kind": "tool", "tool": "context_files", "args": {"action": "read"},
                "result": {"version": 2, "sha256": "a" * 64, "content": "PATCHED_CANARY"}}]
    assert unverified("The file is at version 2 (SHA-256: `" + "a" * 64 + "`).", history, "") == []
    assert unverified("The file is at version 3; measured count 256.", history, "") == ["3", "256"]
