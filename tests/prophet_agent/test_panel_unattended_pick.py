"""The unattended panel's answers never narrow the work (round 20261128-063203, AURATE: "Univariate forecast only (current
path)" was picked and the drivers were dropped)."""
from __future__ import annotations

import importlib.util
from pathlib import Path


def _panel():
    path = Path(__file__).resolve().parents[2] / "scripts" / "workflows" / "research_panel.py"
    spec = importlib.util.spec_from_file_location("research_panel_for_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_univariate_shortcut_is_not_picked_even_when_marked():
    panel = _panel()
    opts = [{"label": "Univariate forecast only (current path) (Recommended)", "description": ""},
            {"label": "Download the yield and test it", "description": "score it with control_lab"}]
    assert panel._pick(opts) == "Download the yield and test it"
    assert panel._pick([{"label": "Deliver now", "description": ""}, {"label": "Keep testing (Recommended)",
                                                                       "description": ""}]) == "Keep testing (Recommended)"


def test_a_multiple_choice_of_nested_scales_is_answered_with_the_widest_and_never_waits_for_a_person():
    """Round 20261203-023953 (EPL): Top 6, Top 8, All 20 clubs and Custom selection were all ticked and the mission ended partial."""
    panel = _panel()
    opts = [{"label": "Top 6 by current points", "description": "Arsenal, Liverpool ..."},
            {"label": "Top 8 by current points", "description": "Adds Bournemouth, Brentford"},
            {"label": "All 20 clubs", "description": "Full league table with every club's points path"},
            {"label": "Custom selection", "description": "I will list the clubs I want in a follow-up"}]
    assert panel._pick_many(opts) == ["All 20 clubs"]
    flat = [{"label": "Arsenal", "description": ""}, {"label": "Chelsea", "description": ""}]
    assert panel._pick_many(flat) == ["Arsenal", "Chelsea"]


def test_default_panel_skips_the_unemployment_missions():
    """Owner instruction 2026-12-03: the next rounds run AURATE, EPL, GOLD and SPX; explicit keys can still name the others."""
    mod = _panel()
    assert [k for k in mod.PANEL if k not in mod.SKIPPED_BY_DEFAULT] == ["AURATE", "EPL", "GOLD", "SPX"]
    assert set(mod.SKIPPED_BY_DEFAULT) <= set(mod.PANEL)
