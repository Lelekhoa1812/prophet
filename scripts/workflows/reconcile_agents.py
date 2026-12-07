"""Settle stale agent sessions under closed missions and prune old sandbox runs. Dry run unless --apply.

Mission 19 (owner, 2026-12-07): "Partly done" sub-agents under closed missions, and 14 GB of sandbox run folders. New missions are
settled by ``store.reconcile_agents`` when they end; this script does the same for missions that ended before that change, and
removes sandbox run folders older than --days that no running mission refers to. data/ is git-ignored working data.

    PYTHONPATH=src .venv/bin/python scripts/workflows/reconcile_agents.py            # report only
    PYTHONPATH=src .venv/bin/python scripts/workflows/reconcile_agents.py --apply     # settle and prune
"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from prophet_agent.runtime.store import reconcile_agents

ROOT = Path(__file__).resolve().parents[2]
RUN_ID = re.compile(r"\b[0-9a-f]{32}\b")
OPEN_MISSIONS = ("running", "created")


def settle(conn: sqlite3.Connection, apply: bool) -> dict[str, int]:
    conn.row_factory = sqlite3.Row
    ended = [r["id"] for r in conn.execute(
        f"SELECT id FROM missions WHERE status NOT IN ({','.join('?' * len(OPEN_MISSIONS))}, 'interrupted', 'checkpoint')",
        OPEN_MISSIONS)]
    out = {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        for mid in ended:
            n = reconcile_agents(conn, mid)
            if n:
                out[mid[:8]] = n
        if apply:
            conn.execute("COMMIT")
        else:
            conn.execute("ROLLBACK")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return out


def referenced_runs(conn: sqlite3.Connection) -> set[str]:
    live = [r[0] for r in conn.execute(f"SELECT id FROM missions WHERE status IN ({','.join('?' * len(OPEN_MISSIONS))})", OPEN_MISSIONS)]
    found: set[str] = set()
    for mid in live:
        for (res,) in conn.execute("SELECT result_json FROM tool_calls WHERE mission_id=?", (mid,)):
            found.update(RUN_ID.findall(res or ""))
    return found


def prune(sandbox: Path, keep: set[str], days: int, apply: bool) -> tuple[int, int]:
    cutoff = time.time() - days * 86400
    count = size = 0
    for d in sandbox.iterdir() if sandbox.is_dir() else []:
        if not d.is_dir() or d.name in keep or d.stat().st_mtime >= cutoff:
            continue
        count += 1
        size += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
        if apply:
            shutil.rmtree(d, ignore_errors=True)
    return count, size


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(ROOT / "data" / "prophet.sqlite"))
    ap.add_argument("--sandbox", default=str(ROOT / "data" / "sandbox"))
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    conn = sqlite3.connect(a.db, timeout=30, isolation_level=None)
    settled = settle(conn, a.apply)
    n, size = prune(Path(a.sandbox), referenced_runs(conn), a.days, a.apply)
    verb = "settled" if a.apply else "would settle"
    print(f"{verb} agent sessions in {len(settled)} missions: {sum(settled.values())}")
    print(f"{'removed' if a.apply else 'would remove'} {n} sandbox runs older than {a.days} days ({size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
