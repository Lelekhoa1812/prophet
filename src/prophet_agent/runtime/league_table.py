"""The simulated final table of every team, written by code from the stored simulate_season result.

Motivation vs Logic
Motivation (audit of round 20261128-173823, EPL): the planner's view of simulate_season holds six team rows (it must fit
one observation), and the goal asked for the final table of twenty. The answer named Arsenal favourites on 86.2 points;
the simulation had Brighton at 44.9 per cent for the title and Arsenal on 78.9 points, and 19 of 20 rows differed from it by
3 to 26 points. The figure check flagged them, but the composer could not repair a table it never saw.
Logic: from the newest successful simulate_season whose full result lists the teams, a Markdown table of every team in
order of expected final points: points now, expected final points, the 10-90 range of the final total, expected position,
and each probability the rows carry as a percentage. It is appended to the answer after grounding, like the accuracy
paragraph, so its figures are the ledger's own; the composer is told it will be there.
"""
from __future__ import annotations

from typing import Any

MIN_TEAMS = 10          # a table is appended for a league season, not for a two-team question
HEADER = "Simulated final table (computed from the season simulation, every team)"
_LABELS = {"title": "Title", "top_places": "Top places", "relegation": "Relegation", "playoff": "Play-offs",
           "playoffs": "Play-offs"}


def newest_season(history: list[dict]) -> dict | None:
    """The full result of the newest successful simulate_season call that lists its teams."""
    for h in reversed(history):
        if not isinstance(h, dict) or h.get("kind") != "tool" or h.get("tool") != "simulate_season" or "error" in h:
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
        if isinstance(full, dict) and isinstance(full.get("teams"), list):
            return full
    return None


def _pct(v: Any) -> str:
    return f"{100 * float(v):.1f}%" if isinstance(v, (int, float)) else ""


def _num(v: Any, nd: int = 1) -> str:
    return f"{float(v):.{nd}f}" if isinstance(v, (int, float)) else ""


def table_markdown(history: list[dict]) -> str:
    """The appended table, or "" when there is no season simulation of at least MIN_TEAMS teams."""
    full = newest_season(history)
    if full is None:
        return ""
    rows = [r for r in full["teams"] if isinstance(r, dict) and r.get("team")]
    if len(rows) < MIN_TEAMS:
        return ""
    probs = [k for k in _LABELS if any(isinstance(r.get(k), (int, float)) for r in rows)]
    probs = list(dict.fromkeys(_LABELS[k] for k in probs))
    keys = {lab: [k for k, v in _LABELS.items() if v == lab] for lab in probs}
    rows.sort(key=lambda r: -float(r.get("expected_final") or 0))
    head = ["Pos", "Team", "Points now", "Expected final", "10-90 range", "Expected position", *probs]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for i, r in enumerate(rows, start=1):
        fin = r.get("final") if isinstance(r.get("final"), dict) else {}
        rng = f"{_num(fin.get('p10'), 0)} to {_num(fin.get('p90'), 0)}" if fin else ""
        cells = [str(i), str(r["team"]), _num(r.get("current"), 0), _num(r.get("expected_final")), rng,
                 _num(r.get("expected_position"))]
        for lab in probs:
            cells.append(next((_pct(r[k]) for k in keys[lab] if isinstance(r.get(k), (int, float))), ""))
        lines.append("| " + " | ".join(cells) + " |")
    s = full.get("settings") if isinstance(full.get("settings"), dict) else {}
    sig = s.get("signals") if isinstance(s.get("signals"), dict) else {}
    basis = ", ".join(f"{k} {v}" for k, v in sig.items() if isinstance(v, (int, float)))
    tail = (f"{s.get('n_sims')} simulated seasons from {s.get('n_played')} played and {s.get('n_remaining')} remaining "
            f"matches" if s.get("n_sims") else "")
    note = "; ".join(x for x in (tail, f"signals counted: {basis}" if basis else "") if x)
    observed = observed_markdown(full)
    return (observed + "\n\n" if observed else "") + f"{HEADER}:\n\n" + "\n".join(lines) + (f"\n\n{note}." if note else "")


OBSERVED_HEADER = "Observed table (computed from the played results, not simulated)"


def observed_markdown(full: dict) -> str:
    """The table as it stands, from the simulation's own standings of the played matches: played, won, drawn, lost, goals
    for and against, goal difference and points. Round 20261129-163137 (EPL): the goal asked for the current standings as a
    table, separate from any derived ranking, and the answer had only a simulated table and a points fragment from a news
    page; the evaluator refused it four times. "" when the standings are missing."""
    rows = [r for r in full.get("standings") or [] if isinstance(r, dict) and r.get("team")]
    if len(rows) < MIN_TEAMS:
        return ""
    head = ["Pos", "Team", "P", "W", "D", "L", "GF", "GA", "GD", "Pts"]
    keys = ("played", "won", "drawn", "lost", "goals_for", "goals_against", "goal_difference", "points")
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for i, r in enumerate(rows, start=1):
        cells = [str(r.get("position", i)), str(r["team"])]
        for k in keys:
            v = r.get(k)
            cells.append((f"{int(v):+d}" if k == "goal_difference" else str(int(v))) if isinstance(v, (int, float)) else "")
        lines.append("| " + " | ".join(cells) + " |")
    played = sum(int(r.get("played") or 0) for r in rows) // 2
    return f"{OBSERVED_HEADER}, after {played} matches:\n\n" + "\n".join(lines)


_OUTCOME_WORDS = None
_FIGURE = None


def _row_values(r: dict) -> list[float]:
    """Every figure a team's simulated row holds, probabilities as percentages."""
    fin = r.get("final") if isinstance(r.get("final"), dict) else {}
    vals = [r.get("current"), r.get("expected_final"), r.get("expected_position"), fin.get("median"), fin.get("p10"),
            fin.get("p90")]
    vals += [100 * float(r[k]) for k in _LABELS if isinstance(r.get(k), (int, float))]
    return [float(v) for v in vals if isinstance(v, (int, float))]


def _misstates(line: str, names: Any, by_team: dict) -> bool:
    """True when a line about simulated outcomes gives a named team a figure absent from its simulated row.

    Multi-team prose is checked as before. A single-team bullet is also a typed table row: round 20261206-072851 (EPL)
    gave Aston Villa, Bournemouth and Brentford invented expected-points figures in separate bullets, so the three-team
    threshold left every bad row in the answer.
    """
    import re
    global _OUTCOME_WORDS, _FIGURE
    if _OUTCOME_WORDS is None:
        _OUTCOME_WORDS = re.compile(r"\b(?:points?|probabilit\w*|chances?|title|top[- ](?:four|4|two|six|places?)|"
                                    r"relegat\w*|final|expected|positions?|median|range)\b", re.I)
        _FIGURE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
    hits = list(names.finditer(line))
    unique = {h.group(0) for h in hits}
    single_team_bullet = len(unique) == 1 and line.lstrip().startswith(("-", "*", "•"))
    if (len(unique) < 3 and not single_team_bullet) or not _OUTCOME_WORDS.search(line):
        return False
    for i, h in enumerate(hits):
        row = by_team.get(h.group(0))
        end = hits[i + 1].start() if i + 1 < len(hits) else min(len(line), h.end() + 40)
        fig = _FIGURE.search(line, h.end(), end)
        if row is None or fig is None:
            continue
        tok = fig.group(0)
        step = 0.5 * 10 ** (-(len(tok.split(".")[1]) if "." in tok else 0))
        if not any(abs(float(tok) - v) <= step + 1e-9 for v in _row_values(row)):
            return True
    return False


def strip_team_tables(answer: str, history: list[dict]) -> str:
    """The answer without the Markdown tables it typed itself that list three or more of the simulation's teams, when the
    computed table (table_markdown) will be appended.

    Round 20261129-150148 (EPL): the composer typed a ten-club table beside the appended one; its figures were invented
    (Brighton's top-places chance 62 per cent against 92.4 simulated) and answer_team_probability ended the mission
    partial. The appended table carries every team's simulated figures, so a second table typed by a model adds only
    errors. If the generated table is already present, keep its rows and still remove false single-team bullets around
    it. Unchanged when no table will be appended."""
    full = newest_season(history)
    if not answer or full is None or not table_markdown(history):
        return answer
    teams = [str(r["team"]) for r in full["teams"] if isinstance(r, dict) and r.get("team")]
    if not teams:
        return answer
    import re
    names = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in sorted(teams, key=len, reverse=True)) + r")\b")
    out: list[str] = []
    block: list[str] = []

    def flush() -> None:
        if not block:
            return
        rows = [ln for ln in block if names.search(ln)]
        if len(rows) >= 3:
            out.append("_The observed table and the simulated final table, computed from the season simulation and the "
                       "played results, are below._")
        else:
            out.extend(block)
        block.clear()

    by_team = {str(r["team"]): r for r in full["teams"] if isinstance(r, dict) and r.get("team")}
    pointed = False
    for line in answer.splitlines():
        if line.lstrip().startswith("|"):
            if HEADER in answer:
                flush()
                out.append(line)
            else:
                block.append(line)
            continue
        flush()
        # Round 20261130-101126 (EPL): the composer typed the contenders as bullet lines ("Chelsea 63.2 (54-72), Newcastle
        # 61.8 ...", "Top-four probabilities: Arsenal 98.2% ..."); from Chelsea down neither the clubs' order nor a figure
        # was the simulation's, and 19 unverified figures ended the mission partial. A line about simulated outcomes that
        # lists three or more teams and gives one of them a figure its simulated row does not hold is a typed table too.
        if _misstates(line, names, by_team):
            if not pointed:
                out.append("_Each club's simulated points, range and probabilities are in the computed table below._")
                pointed = True
            continue
        out.append(line)
    flush()
    return "\n".join(out)
