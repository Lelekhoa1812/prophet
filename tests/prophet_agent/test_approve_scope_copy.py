"""Approve actions covers what the toggle and the API say it covers: a notebook table save and a send, nothing else."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_api_says_web_search_and_downloads_never_wait():
    text = (ROOT / "API.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("`approve_actions`"))
    assert "saves a table to the notebook or sends text outside this machine" in line
    assert "Web search, page fetches and downloads never wait" in line


def test_home_quick_forecasts_do_not_offer_or_send_approve_actions():
    app = (ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "<ApproveActionsToggle on={approveActions}" not in app
    assert "planFirst, false);" in app
