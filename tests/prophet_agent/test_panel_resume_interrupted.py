"""An interrupted panel mission is resumed, not recorded as final (rounds 20261216-095300 and 20261216-104827: GOLD and SPX)."""
from __future__ import annotations

import importlib.util
from pathlib import Path


def _panel():
    path = Path(__file__).resolve().parents[2] / "scripts" / "workflows" / "research_panel.py"
    spec = importlib.util.spec_from_file_location("research_panel_for_resume_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_an_interrupted_mission_is_resumed_while_attempts_remain():
    panel = _panel()
    assert panel.should_resume("interrupted", 0) is True
    assert panel.should_resume("interrupted", panel.MAX_RESUME_TRIES - 1) is True


def test_resuming_stops_after_the_bounded_attempts_so_the_panel_cannot_spin_forever():
    panel = _panel()
    assert panel.should_resume("interrupted", panel.MAX_RESUME_TRIES) is False


def test_only_an_interrupted_mission_is_resumed():
    panel = _panel()
    for status in ("running", "created", "completed", "checkpoint", "waiting_user", "failed", "cancelled", None):
        assert panel.should_resume(status, 0) is False, status
