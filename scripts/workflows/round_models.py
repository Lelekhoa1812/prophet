"""Which models served each panel round, from data/usage.sqlite and data/panel_loop/rounds.jsonl.

    PYTHONPATH=src .venv/bin/python scripts/workflows/round_models.py          # every recorded round, newest last
    PYTHONPATH=src .venv/bin/python scripts/workflows/round_models.py 5        # the last five

Motivation vs Logic
Motivation: rounds on one commit scored 6/6, 1/6 and 0/6 in a day (2026-12-02). The share of model calls served by the largest
model in the chain was 89 %, 62 % and 2 % in those rounds (it answered HTTP 503 in the last); the smaller models omit required
fields and skip steps, so a round's score says as much about the service as about the code.
Logic: each round's window is its start (from the round's start time in rounds.jsonl) to its end (start plus its minutes); the
calls table of the usage database counts calls per model in that window. Reads only; prints the share of the first model of the
chain beside each round's missions, so a failed round on a degraded chain is told apart from one on a healthy chain."""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUNDS = ROOT / "data" / "panel_loop" / "rounds.jsonl"
USAGE = ROOT / "data" / "usage.sqlite"


def mix(conn: sqlite3.Connection, start: float, end: float) -> list[tuple[str, int]]:
    rows = conn.execute("select model, count(*) from calls where ts between ? and ? group by model order by 2 desc",
                        (start, end)).fetchall()
    return [(str(m), int(n)) for m, n in rows]


def main(argv: list[str]) -> int:
    if not ROUNDS.is_file() or not USAGE.is_file():
        print("no rounds.jsonl or usage.sqlite yet")
        return 1
    conn = sqlite3.connect(f"file:{USAGE}?mode=ro", uri=True)
    lines = [json.loads(x) for x in ROUNDS.read_text(encoding="utf-8").splitlines() if x.strip()]
    keep = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else len(lines)
    for line in lines[-keep:]:
        start = datetime.fromisoformat(line["started"]).timestamp()
        end = start + 60.0 * float(line.get("minutes") or 0)
        counts = mix(conn, start, end)
        total = sum(n for _, n in counts) or 1
        top = counts[0] if counts else ("-", 0)
        verified = sum(1 for m in line.get("missions", {}).values() if m.get("stop") == "done_verified")
        share = " ".join(f"{m.split('/')[-1][:18]} {100 * n // total}%" for m, n in counts[:3])
        print(f"{line['run']} sha {str(line.get('sha'))[:7]} verified {verified}/{len(line.get('missions', {}))}  calls {total}  {share}"
              f"{'' if top[0] == '-' else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
