"""The E1 search-evaluation planner plans the comparison and never searches (scripts/search_eval.py)."""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("search_eval", ROOT / "scripts" / "search_eval.py")
search_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search_eval)

FREE = ("bingweb", "yahoo", "bingnews")


def test_the_arms_are_the_current_order_freerouter_first_and_each_free_backend_alone():
    names = [a["name"] for a in search_eval.arms(FREE)]
    assert names == ["current order", "FreeRouter first", "bingweb alone", "yahoo alone", "bingnews alone"]
    alone = [a for a in search_eval.arms(FREE) if a["name"].endswith(" alone")]
    assert [a["env"] for a in alone] == [{"PROPHET_SEARCH_BACKENDS": b} for b in FREE]


def test_the_plan_counts_every_search_call_and_names_the_arms_that_may_spend_freerouter_quota():
    items = [{"id": f"E1-{n:02d}", "topic": "rba", "gold_url": "https://x"} for n in range(1, 4)]
    p = search_eval.plan(items, FREE, repeats=3)
    assert p["search_calls"] == 3 * 5 * 3
    assert p["arms_using_freerouter"] == 2


def test_only_usable_items_are_planned(tmp_path):
    gold = tmp_path / "gold.json"
    gold.write_text(json.dumps({"items": [{"id": "A", "usable": True, "topic": "rba", "gold_url": "u"},
                                          {"id": "B", "usable": False, "topic": "rba", "gold_url": "u"}]}))
    assert [i["id"] for i in search_eval.usable_items(gold)] == ["A"]


def test_the_real_draft_plans_all_its_usable_items():
    items = search_eval.usable_items()
    # 17 usable after the 2026-12-15 relevance rule dropped E1-02, E1-08 and E1-11 (see the draft's label_rule)
    assert len(items) == 17
    assert all(i["gold_url"].startswith("http") for i in items)


def test_a_live_run_is_refused_without_the_dry_run_flag(capsys):
    assert search_eval.main([]) == 2
    assert "refused" in capsys.readouterr().err


def test_the_dry_run_makes_no_search_call(capsys, monkeypatch):
    import prophet_agent.research.search as search
    monkeypatch.setattr(search, "DEFAULT_BACKENDS", FREE)
    assert search_eval.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "No search was made" in out and "FreeRouter first" in out
