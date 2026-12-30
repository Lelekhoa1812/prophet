"""Open research panel for Mission 9 (docs/prophet/GOAL.md, criterion M9-8): open research missions across finance, sport,
science, economics and energy, run through the local HTTP API with web research on and no uploaded file.

Run the whole panel, or chosen keys, a few at a time:
    PYTHONPATH=src .venv/bin/python scripts/workflows/research_panel.py               # every mission
    PYTHONPATH=src .venv/bin/python scripts/workflows/research_panel.py GOLD EPL      # chosen keys
    PYTHONPATH=src .venv/bin/python scripts/workflows/research_panel.py --parallel 2

Motivation vs Logic
Motivation: Mission 9 is judged on open research missions that must find their own data, not on uploaded files. The same
goals must be re-run after each batch of fixes so rounds can be compared. The panel holds the owner's six topics
(2026-11-27): Vietnam and Australia monthly unemployment, the Australian cash rate, the EPL 2026/27 season, gold and the
S&P 500.
Logic: each mission gets its own notebook with web research on and one turn. Checkpoints are continued up to a limit. A
question for the person is answered as an unattended run must: the first option that neither waits for an upload nor
swaps in invented data, or else a free-text reply to keep researching. The record keeps every answer given. Each record keeps the final status, the outcome reasons, tool-call counts, sandbox cells, blocked
fetches and wall time; the run writes record.json per mission, the full mission JSON, and summary.json under
data/research_panel/ (git-ignored).
"""
from __future__ import annotations

import re
import argparse
import subprocess
import collections
import json
import sys
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prophet_workflows import CHECKPOINT_STATUSES, POLL_SECONDS, ROOT, call  # noqa: E402

MAX_CONTINUES = 10**9   # no boundary (owner, 2026-11-27): a mission runs until it finishes
MAX_ANSWERS = 8     # question rounds the panel answers for one mission; a mission past it is cancelled and the reason recorded
MAX_REFUSALS = 5     # refused continues (lease still held) retried before the panel stops watching
MAX_RESUME_TRIES = 60   # resume attempts for one interrupted mission, POLL_SECONDS apart (about two minutes), before it is recorded
MAX_MINUTES = 10**9     # no wall-clock limit


def should_resume(status: str | None, tries: int) -> bool:
    """An interrupted mission is run again rather than recorded as final.

    The API marks a mission interrupted when its runtime stopped (an API restart or a crash). The resume route re-reads the
    completed steps from the ledger, so no finished work is repeated. Rounds 20261216-095300 and 20261216-104827 recorded
    four missions (GOLD and SPX in each) as interrupted with no final answer, after 38 to 55 minutes of work."""
    return status == "interrupted" and tries < MAX_RESUME_TRIES

# Owner instruction, 2026-12-03: the two unemployment missions are not run in the next rounds. They stay in PANEL (a round on
# explicit keys still runs them) so their goals, tests and history are kept; the default set is the other four.
SKIPPED_BY_DEFAULT = ("VNUNEMP", "AUUNEMP")

PANEL: dict[str, dict] = {
    # The owner's six topics (2026-11-27). Every other mission was dropped from the panel and its notebooks deleted.
    "VNUNEMP": {"domain": "economics", "goal": (
        "Find Vietnam's monthly unemployment rate from public sources and forecast it month by month over the next 2 years "
        "with a range. Say which grain is published and how any monthly value was obtained. Cite the source of every "
        "figure.")},
    "AUUNEMP": {"domain": "economics", "goal": (
        "Find Australia's monthly unemployment rate (seasonally adjusted) from official open data and forecast it month by "
        "month over the next 2 years with a range. Cite the source of every figure.")},
    "AURATE": {"domain": "economics", "goal": (
        "Find Australia's official interest rate (the Reserve Bank of Australia cash rate target) and forecast it over the "
        "next 5 years with a range. Search for the drivers that move it, and cite the source of every figure.")},
    "EPL": {"domain": "sport", "goal": (
        "Research who can win the English Premier League in the 2026/27 season and forecast the points path for the main "
        "contenders until the end of the 2026/27 season.\nCollect public results or current standings as a table. If the "
        "file download returns a page or an error, diagnose that failure and extract the table from the page. Do not "
        "invent a results address.\nState the competition, the season, and the measure (points or position) as a claim. "
        "Separate observed results from any derived ranking. Ask me which clubs to keep if the table has many rows.")},
    "GOLD": {"domain": "finance", "goal": (
        "Find the gold price (US dollars per troy ounce) from public sources and forecast it month by month over the next "
        "year with a range. Search for the signals that move it, and say what is measured and what is a source claim.")},
    "SPX": {"domain": "finance", "goal": (
        "Find the S&P 500 index from public sources, check it, and forecast it month by month over the next 2 years with a "
        "range. Compare against the simple rules and say what is measured and what is a source claim.")},
}


UNATTENDED_REPLY = ("Nobody can upload a file in this run. Keep researching public sources and use the data you can find. "
                    "Do not use synthetic or approximate data in place of the real series.")
AVOID = ("upload", "synthetic", "approximat", "provide your own", "i'll provide", "i will provide", "api key",
         # Round 20261203-023953 (EPL): "Custom selection - I will list the clubs I want in a follow-up" waits for a person.
         "i will list", "i'll list", "in a follow-up")


SHORTCUT = ("deliver now", "deliver as is", "finish now", "stop here", "stop now", "skip", "no further", "without testing",
            "end here", "keep it as is", "accept as is",
            # Round 20261128-063203, AURATE: "Univariate forecast only (current path)" was picked and dropped the drivers.
            "univariate", "current path", "own history", "series only", "without driver", "no driver", "no covariate",
            "without covariate", "drop the driver", "skip the driver")


def _usable(options: list[dict]) -> list[dict]:
    """Options that neither wait for a file nor swap in invented data."""
    return [o for o in options if not any(w in f"{o.get('label', '')} {o.get('description', '')}".lower() for w in AVOID)]


def _pick(options: list[dict]) -> str:
    """One option for an unattended run: the one marked recommended, else the first that keeps working (round 22, AURATE:
    the first option was "Deliver now", which dropped the driver test the planner had offered), else the first usable one;
    otherwise a free-text reply."""
    usable = _usable(options)
    if not usable:
        return UNATTENDED_REPLY
    working = [o for o in usable if not any(w in f"{o.get('label', '')} {o.get('description', '')}".lower() for w in SHORTCUT)]
    marked = [o for o in (working or usable) if "recommended" in str(o.get("label", "")).lower()]
    if marked:
        return marked[0].get("label")
    return (working or usable)[0].get("label")


def _pick_many(options: list[dict]) -> list[str]:
    """Every usable option of a multiple-choice question (round 22, EPL: "which clubs to keep" was answered with the first
    club only, so the forecast covered one contender)."""
    usable = _usable(options)
    # Round 20261203-023953 (EPL): "Top 6", "Top 8", "All 20 clubs" and "Custom selection" were all ticked; the options were nested
    # scales of one choice, the lead read a contradiction as no answer and the mission ended partial. When one option takes all of
    # the others in ("All 20 clubs"), that option is the answer.
    wide = [o for o in usable if re.match(r"\s*(?:all|every|full)\b", str(o.get("label", "")), re.I)]
    if wide:
        return [wide[0].get("label")]
    return [o.get("label") for o in usable] or [UNATTENDED_REPLY]


def _answer_questions(mission: dict, record: dict) -> bool:
    """Answer every open question as an unattended run must. Returns False when nothing could be answered."""
    answered = False
    for q in mission.get("questions") or []:
        answers = {}
        items = q.get("questions") or (q.get("payload") or {}).get("questions") or []
        for item in items:
            options = item.get("options") or []
            key = item.get("header") or item.get("question", "")[:12]
            if item.get("multiSelect"):
                answers[key] = _pick_many(options) if options else [UNATTENDED_REPLY]
            else:
                answers[key] = _pick(options) if options else UNATTENDED_REPLY
        if not answers:
            continue
        call("POST", f"/api/questions/{q['id']}/answer", {"answers": answers})
        record.setdefault("auto_answers", []).append({"question_id": q["id"], "answers": answers})
        answered = True
    return answered


def _score(mission: dict) -> dict:
    """Counts that show where a run spent its effort and where it was blocked."""
    tools = collections.Counter()
    blocked = 0
    errors = 0
    for step in mission.get("steps") or []:
        out = step.get("output")
        if not (step.get("name", "").startswith("act:") and isinstance(out, dict)):
            continue
        args = out.get("args") or {}
        tool = out.get("tool") or ("sandbox_python" if isinstance(args, dict) and "code" in args else "other")
        tools[tool] += 1
        if out.get("error"):
            errors += 1
        result = out.get("result") or {}
        note = (result.get("note") or "") if isinstance(result, dict) else ""
        if isinstance(result, dict) and result.get("ok") is False and any(
                word in note.lower() for word in ("interstitial", "captcha", "bot check", "adblock", "consent", "login")):
            blocked += 1
    outcome = mission.get("outcome") or {}
    return {
        "tool_calls": dict(tools),
        "sandbox_cells": tools.get("sandbox_python", 0),
        "tool_errors": errors,
        "blocked_pages": blocked,
        "reason_codes": [r.get("code") for r in outcome.get("reasons") or []],
        "unverified_figures": [f for r in outcome.get("reasons") or [] for f in (r.get("figures") or [])],
        "stop_reason": (outcome.get("developer") or {}).get("stop_reason"),
        "steps": len(mission.get("steps") or []),
        "subagent_health": _subagent_health(mission),
    }


def _subagent_health(mission: dict) -> dict | None:
    try:
        from prophet_agent.runtime.agents import health
        return health(mission.get("steps") or [])
    except Exception as exc:     # a measure must never sink the record
        return {"error": f"{type(exc).__name__}: {exc}"[:200]}


OUTAGE_SECONDS = 600     # how long a poll waits for the API to come back before the mission is recorded as an error


def _poll(tid: str, record: dict) -> dict:
    """The mission, read from the API; a refused or reset connection is waited out for up to OUTAGE_SECONDS.

    Round 20261204-132101 (AURATE): the API was restarted while the mission ran (a commit by another session), the poll got
    "Connection refused", and the panel recorded an error with no final status after 46.5 minutes, though the other three
    missions finished. A restart is an outage to wait through, not the mission's failure; the outage is recorded."""
    deadline = time.time() + OUTAGE_SECONDS
    while True:
        try:
            return call("GET", f"/api/missions/{tid}?after=0")
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            if time.time() > deadline:
                raise
            record["api_outages"] = record.get("api_outages", 0) + 1
            record["last_outage"] = f"{type(exc).__name__}: {exc}"[:120]
            time.sleep(POLL_SECONDS)


def run_one(key: str, out_root: Path) -> dict:
    spec = PANEL[key]
    started = datetime.now()
    out_dir = out_root / key
    out_dir.mkdir(parents=True, exist_ok=True)
    record: dict = {"key": key, "domain": spec["domain"], "goal": spec["goal"], "started": started.isoformat()}
    try:
        nb = call("POST", "/api/notebooks", {"title": f"Panel M9 {key} {started:%m%d-%H%M}"})
        nid = nb["id"]
        record["notebook_id"] = nid
        call("PUT", f"/api/notebooks/{nid}/sharing", {"web_research": True, "paid_search": False})
        # No time limit: the panel runs each mission until it finishes (owner, 2026-11-27 and 2026-12-30).
        turn = call("POST", f"/api/notebooks/{nid}/turns", {"goal": spec["goal"], "time_limit": False})
        tid = turn["id"]
        record["turn_id"] = tid
        deadline = time.time() + MAX_MINUTES * 60
        continues = answers = refused = resume_tries = 0
        mission: dict = {}
        while True:
            mission = _poll(tid, record)
            status = mission.get("status")
            if status in ("created", "running"):
                if time.time() > deadline:
                    record["stopped"] = f"wall-clock limit of {MAX_MINUTES} minutes reached while {status}"
                    call("POST", f"/api/missions/{tid}/cancel")
                    mission = call("GET", f"/api/missions/{tid}?after=0")
                    break
                time.sleep(POLL_SECONDS)
                continue
            if should_resume(status, resume_tries):
                # The mission was interrupted (the API restarted under it). Run it again; the poll reads it as running next.
                resume_tries += 1
                try:
                    call("POST", f"/api/missions/{tid}/resume")
                    record["resumes"] = record.get("resumes", 0) + 1
                except RuntimeError as exc:           # refused (e.g. the lease is still held): try again
                    record.setdefault("resume_refusals", [])
                    if len(record["resume_refusals"]) < 5:
                        record["resume_refusals"].append(str(exc)[:200])
                except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
                    record["api_outages"] = record.get("api_outages", 0) + 1
                    record["last_outage"] = f"{type(exc).__name__}: {exc}"[:120]
                time.sleep(POLL_SECONDS)
                continue
            if status == "waiting_user" and answers < MAX_ANSWERS and _answer_questions(mission, record):
                answers += 1
                time.sleep(POLL_SECONDS)
                continue
            if status == "waiting_user":
                # Audit 2026-12-20 (planner v44 round): a mission the panel could no longer answer was left waiting_user with no
                # reason recorded (SPX, AURATE). It is cancelled here, and the record says why.
                record["stopped"] = (f"waiting for a person after {answers} rounds of answers (limit {MAX_ANSWERS}); "
                                     "the panel cancelled it")
                call("POST", f"/api/missions/{tid}/cancel")
                mission = call("GET", f"/api/missions/{tid}?after=0")
                break
            if status in CHECKPOINT_STATUSES and continues < MAX_CONTINUES:
                try:
                    call("POST", f"/api/missions/{tid}/continue")
                    continues += 1
                    time.sleep(POLL_SECONDS)
                    continue
                except RuntimeError as exc:
                    # Round 2 AUUNEMP (2026-11-26): the checkpoint was read while the worker still held its lease, the
                    # continue was refused once and the panel stopped; the mission then ran on unwatched. Retry a few times.
                    if "already running" in str(exc):
                        # Round 20261128-205823 (GOLD): the API had continued the mission itself (auto-continue), so every
                        # continue was refused as "already running", the panel stopped after six and recorded a checkpoint
                        # while the mission ran on to its finish. A running mission is watched, not counted as a refusal.
                        record["already_running"] = record.get("already_running", 0) + 1
                        time.sleep(POLL_SECONDS)
                        continue
                    refused += 1
                    record.setdefault("continue_refusals", []).append(str(exc)[:200])
                    if refused <= MAX_REFUSALS:
                        time.sleep(POLL_SECONDS * 2)
                        continue
            break
        record.update({"final_status": mission.get("status"), "continues": continues, "auto_answer_rounds": answers})
        record.update(_score(mission))
        (out_dir / "mission.json").write_text(json.dumps(mission, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    except Exception as exc:  # one mission's failure is recorded and the panel goes on
        record["error"] = f"{type(exc).__name__}: {exc}"[:500]
    record["finished"] = datetime.now().isoformat()
    record["minutes"] = round((datetime.now() - started).total_seconds() / 60, 1)
    (out_dir / "record.json").write_text(json.dumps(record, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return record


def _health_total(rows: list) -> dict:
    """The round's sub-agent health: each count summed over its missions."""
    total: dict = {}
    for row in rows:
        for k, v in (row or {}).items():
            if isinstance(v, int) and not isinstance(v, bool):
                total[k] = total.get(k, 0) + v
    if total.get("subagents"):
        total["met_share"] = round(total.get("met", 0) / total["subagents"], 3)
    return total


def _keep(out_root: Path) -> None:
    """Keep the round in the panel corpus (data/panel_corpus) before the panel loop cleans it. The owner chose (2026-12-12)
    to keep every panel mission so every check change can be measured against real answers. The commit is the one the API
    served the round from (data/apiwt, where the panel loop pins it). A failure is printed into the round log and does not
    fail the round: the round's own record stands without its corpus copy."""
    try:
        sys.path.insert(0, str(ROOT / "src"))
        from prophet_agent import panel_corpus
        api_tree = ROOT / "data" / "apiwt"
        sha = subprocess.run(["git", "-C", str(api_tree), "rev-parse", "HEAD"], capture_output=True, text=True,
                             timeout=30).stdout.strip() if (api_tree / ".git").exists() else ""
        kept = panel_corpus.archive_round(out_root, sha or None)
        print(f"kept {len(kept)} missions of {out_root.name} in the panel corpus")
    except Exception as exc:  # noqa: BLE001 - the round's record stands without its corpus copy; the log says why
        print(f"the panel corpus could not keep {out_root.name}: {type(exc).__name__}: {exc}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the Mission 9 open research panel over the local API.")
    parser.add_argument("keys", nargs="*", help=f"mission keys (default: all but {', '.join(SKIPPED_BY_DEFAULT)}): {', '.join(PANEL)}")
    parser.add_argument("--parallel", type=int, default=3, help="missions run at the same time (default 3)")
    parser.add_argument("--out-root", type=Path, default=None,
                        help="folder for this run's records (default data/research_panel/<timestamp>); the panel loop reads only the default")
    parser.add_argument("--no-keep", action="store_true", help="do not copy the missions into the panel corpus (repeat runs)")
    args = parser.parse_args(argv[1:])
    keys = args.keys or [k for k in PANEL if k not in SKIPPED_BY_DEFAULT]
    unknown = [k for k in keys if k not in PANEL]
    if unknown:
        parser.error(f"unknown keys: {', '.join(unknown)}")
    out_root = args.out_root or ROOT / "data" / "research_panel" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_root.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        records = list(pool.map(lambda k: run_one(k, out_root), keys))
    met = [r["key"] for r in records if r.get("final_status") in ("met", "completed")]
    summary = {"run": out_root.name, "missions": len(records), "met_or_completed": met,
               "by_status": dict(collections.Counter(r.get("final_status") or "error" for r in records)),
               "records": [{k: r.get(k) for k in ("key", "final_status", "reason_codes", "sandbox_cells", "blocked_pages",
                                                   "tool_errors", "unverified_figures", "minutes", "error", "subagent_health")}
                           for r in records],
               "subagent_health": _health_total([r.get("subagent_health") for r in records])}
    (out_root / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not args.no_keep:
        _keep(out_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
