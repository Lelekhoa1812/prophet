"""Files that a deleted notebook or quick forecast leaves behind.

Motivation vs Logic
Motivation: deleting something in the app should delete what it owns. Sandbox run folders keep copies of the inputs and
outputs of every run, and dataset folders keep the uploaded file. Left behind, they are still downloadable and take up
disk, and they outlive the thing the person deleted.
Logic: callers delete the database rows inside their own transaction, while they still know which run ids and dataset
ids belonged to the item. After the commit they search for run folders something else still names (without the write
lock) and remove the rest, so a failed delete never removes files.
A dataset is removed only when no remaining source or mission still names it. Run ids are read from the stored ledger
JSON, so the lookup needs no new bookkeeping for runs created by mission tools.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable

from prophet_agent.datasets import ID as DATASET_ID
from prophet_agent.sandbox.runner import SANDBOX_ROOT

RUN_ID = re.compile(r"^[0-9a-f]{32}$")
# canonical() writes JSON without spaces, json.dumps with them; accept both.
_RUN_REF = re.compile(r'"run_id"\s*:\s*"([0-9a-f]{32})"')

# Every hex digit to "h" and every other byte to a space, so a long run of hex is found by a plain byte search.
_HEX_MASK = bytes(ord("h") if chr(i) in "0123456789abcdef" else ord(" ") for i in range(256))

# (table, column) pairs of the ledger that can name a run folder, all keyed by mission_id.
_MISSION_LEDGER = (("tool_calls", "result_json"), ("steps", "output_json"), ("events", "payload_json"))


def run_ids_in(*texts: object) -> set[str]:
    found: set[str] = set()
    for text in texts:
        if text:
            found.update(_RUN_REF.findall(str(text)))
    return found


def mission_run_ids(c, mission_ids: Iterable[str]) -> set[str]:
    """Run ids named anywhere in the ledger of these missions. Call before their rows are deleted."""
    found: set[str] = set()
    for mid in mission_ids:
        for table, column in _MISSION_LEDGER:
            found |= run_ids_in(*(r[0] for r in c.execute(f"SELECT {column} FROM {table} WHERE mission_id=?", (mid,))))
    return found


@contextmanager
def ledger_reader(path: str | Path):
    """A read-only connection of its own, for a long search that must not hold the ledger's write lock or the shared connection."""
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=10.0)
    try:
        yield conn
    finally:
        conn.close()


def _hex_runs(raw: bytes):
    """The runs of 32 or more hex digits in this text. A regular expression took seven seconds over 170 MB; this is C speed."""
    mask = raw.translate(_HEX_MASK)
    start = mask.find(b"h" * 32)
    while start != -1:
        end = mask.find(b" ", start)
        end = len(mask) if end == -1 else end
        yield raw[start:end]
        start = mask.find(b"h" * 32, end)


def runs_still_named(c, run_ids: Iterable[str]) -> set[str]:
    """The run ids among these that something still in the ledger names. Call after the owner's rows are deleted and
    committed, on a ledger_reader: the search reads the whole ledger.

    A fork shares run folders with the turns it was copied from, so deleting one side must leave a folder the other still
    uses. Each column is read once, whatever the number of ids. One search per id held the write lock for minutes on a
    1.6 GB ledger (30 December 2026)."""
    wanted = {r.encode() for r in run_ids if RUN_ID.match(r)}
    kept: set[bytes] = set()
    for table, column in (*_MISSION_LEDGER, ("sources", "run_id"), ("derived_versions", "lineage_json")):
        if len(kept) == len(wanted):
            break
        for (raw,) in c.execute(f"SELECT CAST({column} AS BLOB) FROM {table}"):
            for hexes in _hex_runs(raw or b""):
                # An id can sit inside a longer run of hex digits, so every 32-character window counts.
                kept.update(w for i in range(len(hexes) - 31) if (w := hexes[i:i + 32]) in wanted)
    return {r.decode() for r in kept}


def unreferenced_datasets(c, dataset_ids: Iterable[str]) -> list[str]:
    """Dataset ids that no remaining source row or mission budget names. Call after the owner's rows are deleted."""
    orphans = []
    for did in dict.fromkeys(dataset_ids):
        if not DATASET_ID.match(did):
            continue
        in_source = c.execute("SELECT 1 FROM sources WHERE dataset_id=? LIMIT 1", (did,)).fetchone()
        in_mission = c.execute("SELECT 1 FROM missions WHERE budget_json LIKE ? LIMIT 1", (f"%{did}%",)).fetchone()
        if in_source is None and in_mission is None:
            orphans.append(did)
    return orphans


def remove_runs(run_ids: Iterable[str]) -> None:
    for rid in run_ids:
        if RUN_ID.match(rid):
            shutil.rmtree(SANDBOX_ROOT / rid, ignore_errors=True)


def remove_datasets(root: Path, dataset_ids: Iterable[str]) -> None:
    for did in dataset_ids:
        if DATASET_ID.match(did):
            shutil.rmtree(Path(root) / did, ignore_errors=True)
