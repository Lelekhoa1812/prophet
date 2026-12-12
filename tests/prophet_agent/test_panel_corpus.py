"""The panel corpus keeps every panel mission, and the corpus check compares today's verdicts with reviewed ones.

The architecture review of 2026-12-12 found the panel loop deleted each round once the next one ended, and the sandbox folders
behind 52 stored answers were gone, so no check change could be measured against real answers. These tests pin the archive
(what is kept, what is only listed, redaction, idempotency, safe restore) and the comparison the offline gate relies on.
"""
from __future__ import annotations

import gzip
import hashlib
import json

from prophet_agent import corpus_check, panel_corpus


def _sandbox(tmp_path):
    root = tmp_path / "sandbox"
    run = root / "run-abc"
    (run / "out").mkdir(parents=True)
    (run / "out" / "ledger.json").write_text('{"stages": ["scan"]}', encoding="utf-8")
    (run / "chart.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)))
    (run / "cell.py").write_text("print('hi')\n", encoding="utf-8")
    (run / "__pycache__").mkdir()
    (run / "__pycache__" / "cell.cpython-312.pyc").write_bytes(b"\x00\x01")
    return root


MISSION = {"goal": "Forecast gold", "answer": {"status": "met", "answer": "Gold ends at 4,100.",
                                                "evidence": [{"kind": "tool", "result": {"run_id": "run-abc"}},
                                                             {"kind": "tool", "result": {"run_id": "run-gone"}}]}}


def test_archive_keeps_small_files_lists_python_and_restores_them(tmp_path):
    root = _sandbox(tmp_path)
    dest = tmp_path / "corpus"
    out = panel_corpus.archive(MISSION, run="20261212-000000", key="GOLD", record={"key": "GOLD"}, sha="abc1234",
                               dest=dest, sandbox_root=root)
    entry = panel_corpus.load(out)
    assert entry["sha"] == "abc1234" and entry["mission"]["goal"] == "Forecast gold"
    snap = entry["sandbox"]["run-abc"]
    assert set(snap["files"]) == {"out/ledger.json", "chart.png"}
    assert snap["listed"]["cell.py"]["sha256"] == hashlib.sha256(b"print('hi')\n").hexdigest()
    assert entry["sandbox_missing"] == ["run-gone"]
    restored = panel_corpus.materialise(entry, tmp_path / "restore")
    assert (restored / "run-abc" / "out" / "ledger.json").read_text(encoding="utf-8") == '{"stages": ["scan"]}'
    assert (restored / "run-abc" / "chart.png").read_bytes() == (root / "run-abc" / "chart.png").read_bytes()


def test_archive_is_idempotent(tmp_path):
    dest = tmp_path / "corpus"
    first = panel_corpus.archive(MISSION, run="r1", key="GOLD", dest=dest, sandbox_root=tmp_path)
    assert first is not None
    assert panel_corpus.archive(MISSION, run="r1", key="GOLD", dest=dest, sandbox_root=tmp_path) is None
    assert panel_corpus.entries(dest) == [first]


def test_key_shaped_strings_are_redacted(tmp_path):
    mission = {"goal": "g", "answer": {"answer": "header nvapi-ABCDEFGH12345678 and sk-fr-ZYXWVUTS9876"}}
    out = panel_corpus.archive(mission, run="r1", key="SPX", dest=tmp_path / "c", sandbox_root=tmp_path)
    raw = gzip.open(out).read().decode("utf-8")
    assert "ABCDEFGH12345678" not in raw and "ZYXWVUTS9876" not in raw
    assert "nvapi-[redacted]" in raw


def test_materialise_does_not_write_outside_the_run_folder(tmp_path):
    entry = {"sandbox": {"run-1": {"files": {"../../escape.txt": {"text": "x"}, "ok.txt": {"text": "y"}}}}}
    root = panel_corpus.materialise(entry, tmp_path / "restore")
    assert (root / "run-1" / "ok.txt").is_file()
    assert not (tmp_path / "escape.txt").exists()


def test_archive_round_reads_key_folders_and_a_one_mission_round(tmp_path):
    rounds = tmp_path / "panels"
    (rounds / "r1" / "EPL").mkdir(parents=True)
    (rounds / "r1" / "EPL" / "mission.json").write_text(json.dumps(MISSION), encoding="utf-8")
    (rounds / "r2").mkdir()
    (rounds / "r2" / "mission.json").write_text(json.dumps(MISSION), encoding="utf-8")
    (rounds / "r2" / "record.json").write_text(json.dumps({"key": "SPX"}), encoding="utf-8")
    (rounds / "r3").mkdir()
    (rounds / "r3" / "mission.json").write_text(json.dumps(MISSION), encoding="utf-8")
    (rounds / "r3" / "record.json").write_text(json.dumps({"key": "../bad"}), encoding="utf-8")
    dest = tmp_path / "corpus"
    kept = [p for run in ("r1", "r2", "r3") for p in panel_corpus.archive_round(rounds / run, "sha", dest)]
    assert sorted(p.relative_to(dest).as_posix() for p in kept) == ["r1/EPL.json.gz", "r2/SPX.json.gz"]


def test_compare_names_each_changed_verdict():
    expected = {"r/GOLD": {"blocking": ["answer_total_withheld"], "unsupported": ["635"]},
                "r/SPX": {"blocking": [], "unsupported": []},
                "r/EPL": {"blocking": ["x"], "unsupported": []}}
    actual = {"r/GOLD": {"blocking": [], "unsupported": []},
              "r/SPX": {"blocking": ["market_probability_traced"], "unsupported": [], "error": "ValueError: boom"},
              "r/EPL": {"blocking": ["x"], "unsupported": []}}
    lines = corpus_check.compare(expected, actual)
    assert "r/GOLD: answer_total_withheld no longer blocks" in lines
    assert any(line.startswith("r/GOLD: unsupported figures") for line in lines)
    assert "r/SPX: market_probability_traced now blocks" in lines
    assert any(line.startswith("r/SPX: error was None") for line in lines)
    assert not [line for line in lines if line.startswith("r/EPL")]


def test_the_gate_skips_when_this_machine_has_no_corpus(monkeypatch, capsys):
    monkeypatch.setattr(panel_corpus, "entries", lambda dest=None: [])
    assert corpus_check.main(["corpus_check"]) == 0
    assert "skipped" in capsys.readouterr().out


def test_a_mission_without_answer_text_is_skipped_not_checked():
    out = corpus_check.verdict({"mission": {"answer": {"status": "partial", "answer": ""}}})
    assert out == {"stored": "partial", "skipped": "no answer text"}


def test_today_comes_from_the_recorded_brief():
    mission = {"steps": [{"name": "plan:d0:0"}, {"name": "contracts", "output": {"v": {"today": "2026-12-12"}}}]}
    assert corpus_check._today(mission) == "2026-12-12"


def test_code_blocks_split_the_model_text_from_the_appended_blocks():
    from prophet_agent.runtime import market_block, scan_table
    text = f"Gold ends at 4,100.\n\n{scan_table.HEADER}: none helped.\n\n{market_block.HEADER}\n| a | 1% |"
    model, blocks = corpus_check.code_blocks(text)
    assert model == "Gold ends at 4,100.\n\n"
    assert [name for name, _ in blocks] == ["scan", "market"]
    assert blocks[1][1].startswith(market_block.HEADER)
    assert corpus_check.code_blocks("No blocks here.") == ("No blocks here.", [])


def test_web_pages_the_mission_read_join_the_figure_check():
    mission = {"steps": [{"name": "act:d0:3", "output": {"tool": "web_research", "result": {
        "sources": [{"passages": [{"text": "Debt rose $635 billion."}]}]}}},
        {"name": "plan:d0:4", "output": {"tool": "web_fetch", "result": {"text": "ignored: not an act"}}}]}
    assert corpus_check.web_evidence(mission)[0]["result"]["passages"] == ["Debt rose $635 billion."]


def test_a_code_written_block_that_disagrees_with_the_sources_is_reported():
    expected = {"r/SPX": {"blocking": [], "unsupported": [], "delivered": []}}
    actual = {"r/SPX": {"blocking": [], "unsupported": [], "delivered": ["market: answer_market_range_matches_benchmark"]}}
    assert corpus_check.compare(expected, actual) == [
        "r/SPX: code-written market: answer_market_range_matches_benchmark now fails"]


def test_a_mission_that_timed_out_is_checked_again_alone(monkeypatch, tmp_path):
    path = panel_corpus.archive({"goal": "g", "answer": {"answer": "x"}}, run="r1", key="GOLD", dest=tmp_path,
                                sandbox_root=tmp_path)
    calls = []

    def fake(entry, timeout_s=corpus_check.MISSION_TIMEOUT_S):
        calls.append(timeout_s)
        return {"error": f"timeout after {timeout_s} s"} if len(calls) == 1 else {"blocking": []}

    monkeypatch.setattr(corpus_check, "verdict", fake)
    assert corpus_check.run([path], workers=1) == {"r1/GOLD": {"blocking": []}}
    assert calls == [corpus_check.MISSION_TIMEOUT_S, corpus_check.MISSION_TIMEOUT_S * 4]


def test_the_checks_read_the_restored_sandbox_and_the_live_one_comes_back(tmp_path):
    from prophet_agent.runtime import goal as goal_mod
    from prophet_agent.sandbox import runner
    live = (runner.SANDBOX_ROOT, goal_mod.SANDBOX_ROOT)
    with corpus_check._sandbox_at(tmp_path):
        assert runner.SANDBOX_ROOT == tmp_path and goal_mod.SANDBOX_ROOT == tmp_path
    assert (runner.SANDBOX_ROOT, goal_mod.SANDBOX_ROOT) == live


def _ledger(tmp_path, mission_id):
    import json as _json
    import sqlite3 as _sqlite3
    db = tmp_path / "store.sqlite"
    con = _sqlite3.connect(db)
    con.execute("CREATE TABLE tool_calls (mission_id TEXT, step_idx INT, tool TEXT, status TEXT, result_json TEXT)")
    con.execute("INSERT INTO tool_calls VALUES (?,?,?,?,?)", (mission_id, 3, "web_fetch", "done",
                                                              _json.dumps({"text": "FOMC meets May 4-5, 2027"})))
    con.execute("INSERT INTO tool_calls VALUES (?,?,?,?,?)", (mission_id, 5, "web_research", "done", _json.dumps(
        {"sources": [{"passages": [{"text": "Kalshi bracket 7,200 to 7,399.99: 25.0%"}]}]})))
    con.execute("INSERT INTO tool_calls VALUES (?,?,?,?,?)", (mission_id, 6, "sandbox_python", "done", _json.dumps({"text": "x"})))
    con.commit()
    con.close()
    return db


def test_the_ledger_passages_are_kept_and_the_corpus_check_reads_them(tmp_path):
    db = _ledger(tmp_path, "m1")
    path = panel_corpus.archive({"id": "m1", "goal": "g", "answer": {"answer": "x"}, "steps": []}, run="r1", key="SPX",
                                dest=tmp_path / "c", sandbox_root=tmp_path, db=db)
    entry = panel_corpus.load(path)
    assert entry["schema"] == 2
    assert entry["web_passages"] == ["FOMC meets May 4-5, 2027", "Kalshi bracket 7,200 to 7,399.99: 25.0%"]
    pages = corpus_check.web_evidence(entry["mission"], entry)
    assert pages[0]["result"]["passages"] == entry["web_passages"]


def test_backfill_adds_passages_to_an_entry_kept_without_them(tmp_path):
    db = _ledger(tmp_path, "m2")
    path = panel_corpus.archive({"id": "m2", "goal": "g", "answer": {"answer": "x"}}, run="r2", key="GOLD",
                                dest=tmp_path / "c", sandbox_root=tmp_path, db=None)
    assert "web_passages" not in panel_corpus.load(path)
    assert panel_corpus.backfill_passages(tmp_path / "c", db) == [path]
    assert len(panel_corpus.load(path)["web_passages"]) == 2
    assert panel_corpus.backfill_passages(tmp_path / "c", db) == []          # once only


def test_a_mission_the_store_no_longer_holds_keeps_no_passages(tmp_path):
    assert panel_corpus.ledger_web_passages("gone", _ledger(tmp_path, "m3")) is None
    assert panel_corpus.ledger_web_passages("m3", tmp_path / "missing.sqlite") is None
