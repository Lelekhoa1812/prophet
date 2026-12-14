"""The E1 search evaluation draft (docs/prophet/search_eval/gold_draft.json) keeps its own counts and provenance straight.

The draft is for owner review. These checks pin its shape, not its judgements: every usable item names its source and a
passage marked verbatim in the stored page; every DROP item says why; the summary counts match the items.
"""
import json
from pathlib import Path

GOLD = Path(__file__).resolve().parents[2] / "docs" / "prophet" / "search_eval" / "gold_draft.json"


def _gold() -> dict:
    return json.loads(GOLD.read_text(encoding="utf-8"))


def test_the_summary_counts_match_the_items():
    g = _gold()
    usable = [i for i in g["items"] if i["usable"]]
    assert g["usable_count"] == len(usable)
    assert len(g["items"]) == 20


def test_every_usable_item_names_its_source_and_a_verbatim_passage():
    for item in _gold()["items"]:
        if not item["usable"]:
            continue
        assert item["gold_url"].startswith("http"), item["id"]
        assert item["gold_passage"], item["id"]
        assert item["passage_verbatim_in_stored_page"] is True, item["id"]
        assert item["source_mission"], item["id"]
        assert item["owner_status"].startswith("provisional"), item["id"]


def test_every_drop_item_says_why():
    for item in _gold()["items"]:
        if not item["usable"]:
            assert item["good_answer_note"].startswith("DROP:"), item["id"]
