"""A mission whose sandbox snapshot was not kept cannot prove its report exists, so its report check is unverifiable, not a block.

2026-12-16: all 71 recorded deliverable_exists blocks in the corpus expectations sat on missions with sandbox_missing set, and
none of their stored answers listed the check as a failure. Live, the run folder exists.
"""
from __future__ import annotations

from prophet_agent.corpus_check import split_snapshot_gap


def _check(name: str, ok: bool = False) -> dict:
    return {"name": name, "ok": ok, "severity": "block", "detail": "x"}


def test_a_missing_snapshot_moves_the_report_check_aside_and_keeps_other_blocks():
    found = [_check("deliverable_exists"), _check("driver_transmission")]
    kept, unverifiable = split_snapshot_gap(found, {"sandbox_missing": ["run-1"]})
    assert [c["name"] for c in kept] == ["driver_transmission"]
    assert unverifiable == ["deliverable_exists"]


def test_a_complete_snapshot_keeps_the_report_check_as_a_block():
    found = [_check("deliverable_exists")]
    kept, unverifiable = split_snapshot_gap(found, {"sandbox_missing": []})
    assert [c["name"] for c in kept] == ["deliverable_exists"]
    assert unverifiable == []


def test_the_ledger_file_check_is_moved_aside_too_when_its_snapshot_is_missing():
    """Waiver review 2026-12-16: 71 seeded analysis_ledger blocks, all on missions with no snapshot. The message said the
    ledger recorded 0 stages, because the file was not in the replay folder. Live, the file existed and the check passed."""
    found = [_check("analysis_ledger")]
    kept, unverifiable = split_snapshot_gap(found, {"sandbox_missing": ["run-1"]})
    assert kept == [] and unverifiable == ["analysis_ledger"]


def test_no_blocks_means_nothing_is_unverifiable():
    kept, unverifiable = split_snapshot_gap([], {"sandbox_missing": ["run-1"]})
    assert kept == [] and unverifiable == []
