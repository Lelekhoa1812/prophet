"""The panel corpus: every panel mission kept, so every check change can be measured against real answers.

    PYTHONPATH=src .venv/bin/python -m prophet_agent.panel_corpus seed      # archive every mission still stored
    PYTHONPATH=src .venv/bin/python -m prophet_agent.panel_corpus list      # one line per kept mission

Motivation vs Logic
Motivation: the architecture review of 2026-12-12 found that 25 of the 49 fixes since 2026-12-10 repaired a check that blocked
a correct answer, and that each repair was tested against one hand-written sentence. The panel loop deletes each round once the
next one ends, and the sandbox folders behind 52 stored answers were already gone, so nothing could show whether a check
change helped or hurt across real answers. The owner chose (2026-12-12) to keep every panel mission in data/panel_corpus, every
round, with no expiry while the disk allows.
Logic: one gzip JSON file per mission at data/panel_corpus/<round>/<key>.json.gz holding the mission as the API returned it,
the panel record, the commit the API ran on, and the sandbox run folders the mission's tool results name. Sandbox files are
kept whole except Python sources and caches (no check reads them) and files over SANDBOX_FILE_LIMIT; those are listed with
their size and sha256 only. Archiving is idempotent: a mission already kept is not written again. Key-shaped strings are
redacted before anything is written. ``materialise`` writes a kept mission's sandbox files under a folder so the file-backed
checks can read them as they read data/sandbox.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import sys
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from .config import DATA, DB_PATH

CORPUS = DATA / "panel_corpus"
PANELS = DATA / "research_panel"
AUDITS = DATA / "panel_audits"
ROUNDS = DATA / "panel_loop" / "rounds.jsonl"           # read only: the panel loop owns it
SANDBOX = DATA / "sandbox"
SCHEMA = 2       # 2 (2026-12-13): web_passages, the page text the live figure check read, from the mission's tool ledger
SANDBOX_FILE_LIMIT = 2_000_000                          # bytes; a larger file is listed, not kept
SKIPPED_SUFFIXES = (".py", ".pyc")
SECRET = re.compile(r"(nvapi-|sk-fr-)[A-Za-z0-9_\-]{8,}")


def _redact(text: str) -> str:
    return SECRET.sub(lambda m: m.group(1) + "[redacted]", text)


def sandbox_ids(mission: dict) -> list[str]:
    """The sandbox run folders a mission's tool results name, in first-seen order."""
    seen: dict[str, None] = {}

    def walk(node) -> None:
        if isinstance(node, dict):
            rid = node.get("run_id")
            if isinstance(rid, str) and re.fullmatch(r"[A-Za-z0-9._\-]{1,128}", rid):
                seen.setdefault(rid, None)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(mission)
    return list(seen)


def capture_sandbox(run_id: str, root: Path = SANDBOX) -> dict | None:
    """A sandbox run folder as {files: {path: {text | b64}}, listed: {path: {size, sha256}}}; None when the folder is gone."""
    folder = root / run_id
    if not folder.is_dir():
        return None
    files: dict[str, dict] = {}
    listed: dict[str, dict] = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(folder).as_posix()
        if "__pycache__" in path.parts:
            continue
        data = path.read_bytes()
        if path.suffix in SKIPPED_SUFFIXES or len(data) > SANDBOX_FILE_LIMIT:
            listed[rel] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            continue
        try:
            files[rel] = {"text": _redact(data.decode("utf-8"))}
        except UnicodeDecodeError:
            files[rel] = {"b64": base64.b64encode(data).decode("ascii")}
    return {"files": files, "listed": listed}


def entry_path(run: str, key: str, dest: Path = CORPUS) -> Path:
    return dest / run / f"{key}.json.gz"


def ledger_web_passages(mission_id: str, db: Path = DB_PATH) -> list[str] | None:
    """The page passages of a mission's web calls in the store's tool ledger, read only; None when the store or the mission
    is not there.

    Round 20261213-045056 (SPX): the corpus rebuilt the pages from the act steps, which keep the planner's clipped view
    (no passages), while the live figure check read the full ledger results (16,000 to 286,000 characters per mission). A
    kept answer was then checked against far less text than its live finish. The panel loop deletes a round's notebooks only
    after the next round, so the missions are still in the store when the round's hook keeps them."""
    if not mission_id or not Path(db).is_file():
        return None
    from .runtime.goal import WEB_TOOLS_READ, web_passages
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
        try:
            rows = con.execute("SELECT result_json FROM tool_calls WHERE mission_id=? AND status='done' AND tool IN (?, ?) "
                               "ORDER BY step_idx", (mission_id, *WEB_TOOLS_READ)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    if not rows:
        return None
    results = []
    for (raw,) in rows:
        try:
            results.append(json.loads(raw or "null"))
        except ValueError:
            continue
    return web_passages(results)


def archive(mission: dict, *, run: str, key: str, record: dict | None = None, sha: str | None = None,
            dest: Path = CORPUS, sandbox_root: Path = SANDBOX, db: Path | None = DB_PATH) -> Path | None:
    """Keep one mission. Returns the corpus file, or None when it was already kept."""
    out = entry_path(run, key, dest)
    if out.exists():
        return None
    sandbox = {rid: capture_sandbox(rid, sandbox_root) for rid in sandbox_ids(mission)}
    passages = ledger_web_passages(str(mission.get("id") or ""), db) if db is not None else None
    entry = {"schema": SCHEMA, "run": run, "key": key, "sha": sha, "archived": datetime.now().isoformat(timespec="seconds"),
             "record": record or {}, "mission": mission,
             "sandbox": {rid: snap for rid, snap in sandbox.items() if snap is not None},
             "sandbox_missing": [rid for rid, snap in sandbox.items() if snap is None],
             **({"web_passages": passages} if passages is not None else {})}
    _write(out, entry)
    return out


def load(path: Path) -> dict:
    with gzip.open(path, "rb") as gz:
        return json.loads(gz.read().decode("utf-8"))


def entries(dest: Path = CORPUS) -> list[Path]:
    return sorted(dest.glob("*/*.json.gz")) if dest.is_dir() else []


def materialise(entry: dict, root: Path) -> Path:
    """Write a kept mission's sandbox files under ``root`` (as data/sandbox is laid out) and return ``root``."""
    for rid, snap in (entry.get("sandbox") or {}).items():
        base = (root / rid).resolve()
        for rel, item in (snap.get("files") or {}).items():
            target = (base / rel).resolve()
            if base not in target.parents:
                continue                                   # a path that leaves its run folder is not written
            target.parent.mkdir(parents=True, exist_ok=True)
            if "text" in item:
                target.write_text(item["text"], encoding="utf-8")
            else:
                target.write_bytes(base64.b64decode(item.get("b64", "")))
    return root


def round_shas(rounds: Path = ROUNDS) -> dict[str, str]:
    """Round folder name to the commit the API ran on, from the panel loop's record (read only)."""
    out: dict[str, str] = {}
    if rounds.is_file():
        for line in rounds.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("run") and row.get("sha"):
                out[row["run"]] = row["sha"]
    return out


def archive_round(run_dir: Path, sha: str | None = None, dest: Path = CORPUS) -> list[Path]:
    """Keep every mission of one round folder (data/research_panel/<run> or data/panel_audits/<run>)."""
    kept = []
    # A one-mission audit round keeps mission.json at the top of its folder and names the mission in record.json.
    for mission_file in sorted(run_dir.glob("*/mission.json")) + sorted(run_dir.glob("mission.json")):
        record_file = mission_file.parent / "record.json"
        try:
            mission = json.loads(mission_file.read_text(encoding="utf-8"))
            record = json.loads(record_file.read_text(encoding="utf-8")) if record_file.is_file() else {}
        except (OSError, ValueError):
            continue
        key = mission_file.parent.name if mission_file.parent != run_dir else str(record.get("key") or "")
        if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", key):
            continue
        out = archive(mission, run=run_dir.name, key=key, record=record, sha=sha, dest=dest)
        if out is not None:
            kept.append(out)
    return kept


def _write(out: Path, entry: dict) -> None:
    body = _redact(json.dumps(entry, ensure_ascii=False, default=str)).encode("utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=6, mtime=0) as gz:
            gz.write(body)
        os.replace(tmp, out)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def backfill_passages(dest: Path = CORPUS, db: Path = DB_PATH) -> list[Path]:
    """Add the tool ledger's page passages to kept entries that lack them, for missions the store still holds (a round's
    missions stay until the panel loop cleans that round, after the next one). Nothing else in an entry changes."""
    done = []
    for path in entries(dest):
        entry = load(path)
        if isinstance(entry.get("web_passages"), list):
            continue
        passages = ledger_web_passages(str((entry.get("mission") or {}).get("id") or ""), db)
        if passages is None:
            continue
        _write(path, {**entry, "schema": SCHEMA, "web_passages": passages})
        done.append(path)
    return done


def seed(dest: Path = CORPUS) -> list[Path]:
    shas = round_shas()
    kept = []
    for parent in (PANELS, AUDITS):
        for run_dir in sorted(p for p in parent.iterdir() if p.is_dir()) if parent.is_dir() else []:
            kept += archive_round(run_dir, shas.get(run_dir.name), dest)
    return kept


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "seed":
        kept = seed()
        print(f"kept {len(kept)} new missions; corpus holds {len(entries())}")
        return 0
    if cmd == "backfill":
        done = backfill_passages()
        print(f"added the ledger's page passages to {len(done)} kept missions")
        return 0
    if cmd == "list":
        for path in entries():
            print(path.relative_to(CORPUS).as_posix(), path.stat().st_size)
        return 0
    print(f"unknown command {cmd!r}; use seed, backfill or list", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
