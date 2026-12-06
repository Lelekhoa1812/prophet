"""Keep the web bundle the local app serves (web/dist) built from the newest commit on main.

    PYTHONPATH=src .venv/bin/python scripts/workflows/web_sync.py           # poll every 60 s until data/web_sync/STOP appears
    PYTHONPATH=src .venv/bin/python scripts/workflows/web_sync.py --once    # build once if web/ changed, then exit

Motivation vs Logic
Motivation: the owner (2026-12-06) found features merged to main missing from the app on port 8010. The API there is served
from data/apiwt at HEAD and restarted between panel rounds, but the page it serves is web/dist in the main folder, and nothing
rebuilt it when web/ changed: a merged composer change stayed invisible until someone ran a build by hand.
Logic: a separate checkout (data/webwt) follows HEAD. When web/ differs from the commit last built, it builds there (type
check, then vite) with the main folder's node_modules, and copies the result over web/dist. The API reads static files on
every request, so no restart is needed and a running panel round is not touched. A failed build keeps the previous bundle
and is logged; the commit is retried when HEAD moves again.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TREE = ROOT / "data" / "webwt"
STATE_DIR = ROOT / "data" / "web_sync"
STATE = STATE_DIR / "state.json"
STOP = STATE_DIR / "STOP"
DIST = ROOT / "web" / "dist"


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def load() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def changed(old: str | None, head: str) -> bool:
    if not old:
        return True
    try:
        return bool(git("diff", "--name-only", old, head, "--", "web"))
    except subprocess.CalledProcessError:
        return True                      # the old commit is gone (rewritten history): build


def build(head: str) -> bool:
    if not (TREE / ".git").exists():
        git("worktree", "add", "--detach", str(TREE), head)
    git("checkout", "-q", "--detach", head, cwd=TREE)
    modules = TREE / "web" / "node_modules"
    if not modules.exists():
        modules.symlink_to(ROOT / "web" / "node_modules")
    out = TREE / "web" / "dist"
    done = subprocess.run(["npm", "run", "build"], cwd=TREE / "web", capture_output=True, text=True)
    if done.returncode != 0 or not (out / "index.html").exists():
        log(f"build of {head[:7]} failed; web/dist kept as it was:\n" + (done.stdout + done.stderr)[-2000:])
        return False
    staging = DIST.with_name("dist.next")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(out, staging)
    old = DIST.with_name("dist.old")
    shutil.rmtree(old, ignore_errors=True)
    if DIST.exists():
        DIST.rename(old)
    staging.rename(DIST)                 # two renames: the served folder is never half-written
    shutil.rmtree(old, ignore_errors=True)
    return True


def tick() -> None:
    state = load()
    head = git("rev-parse", "origin/main") if state.get("follow") == "origin" else git("rev-parse", "HEAD")
    if state.get("built") == head or not changed(state.get("built"), head):
        if state.get("built") != head:
            state["built"] = head        # no web change since the last build: the bundle already matches
            STATE.write_text(json.dumps(state))
        return
    if build(head):
        state["built"] = head
        STATE.write_text(json.dumps(state))
        log(f"web/dist built from {head[:7]}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--every", type=int, default=60)
    a = ap.parse_args(argv)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            tick()
        except Exception as exc:  # noqa: BLE001 - a bad tick must not end the watcher
            log(f"tick failed: {exc!r}")
        if a.once or STOP.exists():
            return 0
        time.sleep(a.every)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
