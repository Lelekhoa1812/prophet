"""Resolving a citation span to its stored text (roadmap item 8, Phase 3 groundwork). Nothing is fetched: the span is read
from the cached page it names, and refused when that page is missing, ambiguous or the range is outside the text."""
import json

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.research.fetch import resolve_span
from prophet_agent.tools import default_tools

SHA = "a1b2c3d4e5f6" + "0" * 52
TEXT = "The cash rate was held at 3.60 per cent on 4 November. Inflation eased to 2.8 per cent."


def _store(cache, name, sha, text, ok=True, url="https://rba.example.org/decision"):
    folder = cache / "pages"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps({"ok": ok, "url": url, "final_url": url, "title": "Decision",
                                                     "sha256": sha, "text": text}), encoding="utf-8")


def test_a_passage_span_returns_the_stored_text_it_names(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT)
    start = TEXT.index("3.60")
    out = resolve_span(f"a1b2c3d4e5f6:{start}-{start + 4}", cache_dir=tmp_path)
    assert out["ok"] is True and out["kind"] == "passage" and out["text"] == "3.60"
    assert out["url"] == "https://rba.example.org/decision" and out["title"] == "Decision"
    assert out["before"].endswith("held at ") and out["after"].startswith(" per cent")


def test_a_span_outside_the_stored_text_is_refused(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT)
    out = resolve_span(f"a1b2c3d4e5f6:0-{len(TEXT) + 5}", cache_dir=tmp_path)
    assert out["ok"] is False and "outside the stored text" in out["note"]


def test_a_span_with_no_stored_page_is_refused(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT)
    out = resolve_span("ffffffffffff:0-4", cache_dir=tmp_path)
    assert out["ok"] is False and "no stored page" in out["note"]


def test_a_hash_prefix_shared_by_two_pages_is_refused(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT)
    _store(tmp_path, "p2", SHA[:12] + "f" * 52, TEXT, url="https://other.example.org/x")
    out = resolve_span("a1b2c3d4e5f6:0-4", cache_dir=tmp_path)
    assert out["ok"] is False and "more than one" in out["note"]


def test_a_failed_stored_page_is_not_read(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT, ok=False)
    assert resolve_span("a1b2c3d4e5f6:0-4", cache_dir=tmp_path)["ok"] is False


def test_a_table_span_returns_its_locator_and_rows_not_text(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT)
    out = resolve_span("a1b2c3d4e5f6:table[2]:0-9", cache_dir=tmp_path)
    assert out == {**out, "ok": True, "kind": "table", "locator": "table[2]", "row_count": 9}
    assert "text" not in out


def test_something_that_is_not_a_span_is_refused(tmp_path):
    assert resolve_span("see page 3", cache_dir=tmp_path)["ok"] is False


def test_the_route_returns_the_span_text_and_refuses_a_bad_one(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    _store(cache, "p1", SHA, TEXT)
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(cache))
    service = MissionService(tmp_path / "span.sqlite", lambda model=None: None, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    ok = client.get("/api/research/span", params={"span": "a1b2c3d4e5f6:0-3"}).json()
    assert ok["ok"] is True and ok["text"] == "The"
    bad = client.get("/api/research/span", params={"span": "x"}).json()
    assert bad["ok"] is False


def test_a_data_span_is_refused_here_because_it_names_a_landed_file(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT)
    out = resolve_span("a1b2c3d4e5f6:data:0-9", cache_dir=tmp_path)
    assert out["ok"] is False and "landed file" in out["note"]


def test_a_landed_csv_result_carries_a_data_span_from_its_bytes():
    from prophet_agent.tools.opendata_tools import _result
    meta = {"id": "d1", "name": "rates.csv", "preview": {"row_count": 9, "columns": ["date", "rate"], "rows": []},
            "provenance": {"sha256": SHA, "format": "csv"}}
    out = _result(meta, "rates.csv", {"source": "web"})
    assert out["span"] == "a1b2c3d4e5f6:data:0-9"


def test_a_non_csv_result_carries_no_data_span():
    from prophet_agent.tools.opendata_tools import _result
    meta = {"id": "d1", "name": "page.json", "preview": {"row_count": 9, "columns": [], "rows": []},
            "provenance": {"sha256": SHA, "format": "json"}}
    assert "span" not in _result(meta, "page.json", {"source": "web"})


def test_each_printed_row_and_the_last_row_have_their_own_span():
    from prophet_agent.tools.opendata_tools import _result
    meta = {"id": "d1", "name": "rates.csv",
            "preview": {"row_count": 9, "columns": ["date", "rate"], "rows": [["2026-01-01", "3.6"], ["2026-02-01", "3.5"]],
                        "last_row": ["2026-09-01", "2.8"]},
            "provenance": {"sha256": SHA, "format": "csv"}}
    out = _result(meta, "rates.csv", {"source": "web"})
    assert out["row_spans"] == ["a1b2c3d4e5f6:row[0]", "a1b2c3d4e5f6:row[1]"]
    assert out["last_row_span"] == "a1b2c3d4e5f6:row[8]"


def test_a_row_span_is_refused_here_because_it_names_a_landed_file(tmp_path):
    _store(tmp_path, "p1", SHA, TEXT)
    out = resolve_span("a1b2c3d4e5f6:row[3]", cache_dir=tmp_path)
    assert out["ok"] is False and "landed file" in out["note"]


def test_a_table_span_returns_the_rows_of_the_table_it_names_and_no_other(tmp_path):
    folder = tmp_path / "pages"
    folder.mkdir()
    tables = [{"locator": "table[1]", "csv": "a,b\n9,9\n"}, {"locator": "table[2]", "csv": "Quarter,CPI\nSep 2026,3.8\nJun 2026,3.6\n"}]
    (folder / "p.json").write_text(json.dumps({"ok": True, "url": "https://x.example/t", "sha256": SHA, "text": TEXT, "tables": tables}))
    out = resolve_span("a1b2c3d4e5f6:table[2]:0-2", cache_dir=tmp_path)
    assert out["columns"] == ["Quarter", "CPI"] and out["rows"] == [["Sep 2026", "3.8"], ["Jun 2026", "3.6"]]
    assert out["rows_omitted"] == 0
