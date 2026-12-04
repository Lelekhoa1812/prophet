"""Delete synthesised files, images, logs and sessions older than a chosen number of days.

Motivation vs Logic
Motivation: sandbox runs, charts, research cache and old sessions pile up under data/. A person should pick how many
days to keep and drop the rest, without touching settings, keys, or an uploaded file a notebook still uses.
Logic: sessions whose updated time is older than the cut-off are removed with the same file rules as a delete in the
app. A session that is still running is left. Image files, log files, research-cache files and run folders older than
the cut-off go next, except a run folder a remaining session or file still names. Uploaded datasets stay while a
source or a session still points at them.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import time
from pathlib import Path

from prophet_agent.cleanup import mission_run_ids, unreferenced_datasets
from prophet_agent.config import DATA, DB_PATH
from prophet_agent.datasets import ID as DATASET_ID
from prophet_agent.runtime.store import Store, purge_missions
from prophet_agent.sandbox.runner import SANDBOX_ROOT

RUN_ID = re.compile(r"^[0-9a-f]{32}$")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
# Live database files and the settings the app keeps. These are never treated as cache.
KEEP_NAMES = {"settings.json", "model_checks.json", "usage.sqlite", "prophet.sqlite", "prophet.sqlite-wal", "prophet.sqlite-shm"}
BUSY = ("running", "waiting_user")


def _inside(path: Path, root: Path) -> bool:
    try:
        resolved = path.resolve()
        return resolved.is_relative_to(root.resolve())
    except OSError:
        return False


def _older(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except OSError:
        return False


def _remove_run(sandbox_root: Path, run_id: str) -> bool:
    if not RUN_ID.match(run_id):
        return False
    folder = (sandbox_root / run_id).resolve()
    if not _inside(folder, sandbox_root) or not folder.is_dir():
        return False
    shutil.rmtree(folder)
    return True


def _remove_datasets(root: Path, dataset_ids: list[str]) -> int:
    removed = 0
    for did in dataset_ids:
        if not DATASET_ID.match(did):
            continue
        folder = (root / did).resolve()
        if _inside(folder, root) and folder.is_dir():
            shutil.rmtree(folder)
            removed += 1
    return removed


def _kept_run_ids(store: Store) -> set[str]:
    with store.lock:
        mission_ids = [r[0] for r in store.conn.execute("SELECT id FROM missions").fetchall()]
        found = mission_run_ids(store.conn, mission_ids)
        found |= {r[0] for r in store.conn.execute("SELECT run_id FROM sources WHERE run_id IS NOT NULL").fetchall() if r[0]}
    return found


def _delete_session(store: Store, datasets_root: Path, sandbox_root: Path, row) -> tuple[int, int]:
    """Remove one finished session and the run folders it owned. Returns (runs removed, datasets removed)."""
    mission_id = row["id"]
    with store._tx() as c:
        dataset_ids = json.loads(row["budget_json"] or "{}").get("dataset_ids", [])
        run_ids = mission_run_ids(c, [mission_id])
        if row["notebook_id"] is not None:
            versions = c.execute(
                "SELECT id, table_id, file_path FROM derived_versions WHERE turn_id=?", (mission_id,)).fetchall()
        else:
            versions = []
        purge_missions(c, [mission_id])
        for version in versions:
            c.execute("DELETE FROM derived_versions WHERE id=?", (version["id"],))
            left = c.execute("SELECT 1 FROM derived_versions WHERE table_id=? LIMIT 1", (version["table_id"],)).fetchone()
            if left is None:
                c.execute("DELETE FROM derived_tables WHERE id=?", (version["table_id"],))
        orphans = unreferenced_datasets(c, dataset_ids) if row["notebook_id"] is None else []
    runs = sum(_remove_run(sandbox_root, rid) for rid in run_ids)
    notebooks_root = datasets_root.parent / "notebooks"
    for version in versions:
        path = Path(version["file_path"])
        if _inside(path, notebooks_root) and path.is_file():
            path.unlink()
    datasets = _remove_datasets(datasets_root, orphans)
    return runs, datasets


def _delete_old_tables(store: Store, notebooks_root: Path, cutoff: float) -> int:
    with store._tx() as c:
        rows = c.execute(
            "SELECT v.id, v.table_id, v.file_path, v.created FROM derived_versions v").fetchall()
        gone = [r for r in rows if r["created"] < cutoff]
        for version in gone:
            c.execute("DELETE FROM derived_versions WHERE id=?", (version["id"],))
            left = c.execute("SELECT 1 FROM derived_versions WHERE table_id=? LIMIT 1", (version["table_id"],)).fetchone()
            if left is None:
                c.execute("DELETE FROM derived_tables WHERE id=?", (version["table_id"],))
    removed = 0
    for version in gone:
        path = Path(version["file_path"])
        if _inside(path, notebooks_root) and path.is_file():
            path.unlink()
            removed += 1
    return removed


def _unlink_old(root: Path, cutoff: float, *, suffix: set[str] | None, skip: set[Path]) -> int:
    """Delete old files under root. suffix None means every file. skip holds directory roots to leave alone."""
    if not root.is_dir():
        return 0
    removed = 0
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if not path.is_file() or path.name in KEEP_NAMES:
            continue
        if any(_inside(path, kept) for kept in skip):
            continue
        if suffix is not None and path.suffix.lower() not in suffix:
            continue
        if not _older(path, cutoff) or not _inside(path, root):
            continue
        path.unlink()
        removed += 1
    return removed


def clear_cache(*, data_root: Path, db_path: Path, sandbox_root: Path, datasets_root: Path,
                days: int, now: float | None = None) -> dict:
    """Delete cache older than ``days`` days. ``days`` is a whole number and may be 0, which drops everything already written."""
    if not isinstance(days, int) or isinstance(days, bool) or days < 0:
        raise ValueError("days must be a whole number from 0 up")
    clock = time.time() if now is None else now
    cutoff = clock - days * 86400
    summary = {"sessions": 0, "runs": 0, "datasets": 0, "tables": 0, "images": 0, "logs": 0,
               "cache_files": 0, "skipped_busy": 0}
    notebooks_root = data_root / "notebooks"
    if db_path.is_file():
        store = Store(db_path)
        try:
            with store.lock:
                rows = store.conn.execute(
                    "SELECT id, notebook_id, status, lease_owner, lease_until, budget_json, updated FROM missions "
                    "WHERE updated < ?", (cutoff,)).fetchall()
            for row in rows:
                live_lease = row["lease_owner"] is not None and row["lease_until"] > clock
                if row["status"] in BUSY or live_lease:
                    summary["skipped_busy"] += 1
                    continue
                runs, datasets = _delete_session(store, datasets_root, sandbox_root, row)
                summary["sessions"] += 1
                summary["runs"] += runs
                summary["datasets"] += datasets
            summary["tables"] += _delete_old_tables(store, notebooks_root, cutoff)
            kept = _kept_run_ids(store)
        finally:
            store.close()
    else:
        kept = set()
    if sandbox_root.is_dir():
        for child in list(sandbox_root.iterdir()):
            if RUN_ID.match(child.name) and child.name not in kept and _older(child, cutoff) and _inside(child, sandbox_root):
                shutil.rmtree(child)
                summary["runs"] += 1
    # Images and logs under the data root. Uploaded files stay. So do images inside a session that was kept.
    kept_runs = {(sandbox_root / rid) for rid in kept}
    summary["images"] += _unlink_old(data_root, cutoff, suffix=IMAGE_SUFFIXES, skip={datasets_root, *kept_runs})
    summary["logs"] += _unlink_old(data_root, cutoff, suffix={".log"}, skip={datasets_root})
    research = data_root / "research_cache"
    summary["cache_files"] += _unlink_old(research, cutoff, suffix=None, skip=set())
    missions_dir = data_root / "missions"
    if missions_dir.is_dir():
        for child in list(missions_dir.iterdir()):
            if _older(child, cutoff) and _inside(child, missions_dir):
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
                summary["cache_files"] += 1
    return summary


def _print(summary: dict, days: int) -> None:
    print(f"Deleted items older than {days} days.")
    print(f"Sessions: {summary['sessions']}.")
    print(f"Run folders: {summary['runs']}.")
    print(f"Uploaded files no session still uses: {summary['datasets']}.")
    print(f"Kept tables: {summary['tables']}.")
    print(f"Images: {summary['images']}.")
    print(f"Logs: {summary['logs']}.")
    print(f"Other cache files: {summary['cache_files']}.")
    if summary["skipped_busy"]:
        print(f"Left {summary['skipped_busy']} sessions that are still running.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Delete Prophet cache older than N days.")
    parser.add_argument("--days", type=int, required=True)
    parser.add_argument("--data-root", type=Path, default=DATA)
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--sandbox", type=Path, default=None)
    parser.add_argument("--datasets", type=Path, default=None)
    args = parser.parse_args(argv)
    data_root = args.data_root
    summary = clear_cache(
        data_root=data_root,
        db_path=args.db or (data_root / "prophet.sqlite" if args.data_root != DATA else DB_PATH),
        sandbox_root=args.sandbox or (data_root / "sandbox" if args.data_root != DATA else SANDBOX_ROOT),
        datasets_root=args.datasets or data_root / "datasets",
        days=args.days,
    )
    _print(summary, args.days)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
