"""What traded event contracts priced, written into the answer by code from the stored prediction_markets results.

Motivation vs Logic
Motivation (Mission 11): the answers named no market view for the central-bank decision, the recession or the title race, and
where the composer did name one it typed the figures. Logic: from every successful prediction_markets call of the mission, one
block per event that has at least one liquid market (not thin): the event, its end date, its volume, its address and each
market's price as a percentage. Thin markets are left out, and an event whose exclusive outcomes do not sum to 1 is left out. For a season-winner event with a stored season simulation, each
club's simulated title probability is set beside its price, matched by club_key. The block is appended after grounding, so its
figures are the tool's own; the composer is told it will be there.
"""
from __future__ import annotations

from typing import Any

HEADER = "What event markets priced (prices of traded contracts read from a public market, not forecasts of this system)"
MAX_EVENTS = 6
MAX_ROWS = 10


def _events(history: list[dict]) -> list[tuple[str, dict]]:
    """(as_of, event) per distinct event url across the mission's successful calls, newest call first."""
    out, seen = [], set()
    for h in reversed(history):
        if not isinstance(h, dict) or h.get("kind") != "tool" or h.get("tool") != "prediction_markets" or "error" in h:
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
        if not isinstance(full, dict):
            continue
        for e in full.get("events") or []:
            if isinstance(e, dict) and e.get("url") and e["url"] not in seen and isinstance(e.get("markets"), list):
                seen.add(e["url"])
                out.append((str(full.get("as_of") or ""), e))
    return out


def _sim_title(history: list[dict]) -> dict[str, float]:
    from prophet_agent.forecast.sports import club_key
    from prophet_agent.runtime import league_table
    full = league_table.newest_season(history)
    if not full:
        return {}
    return {club_key(str(r["team"])): float(r["title"]) for r in full.get("teams") or []
            if isinstance(r, dict) and r.get("team") and isinstance(r.get("title"), (int, float))}


def table_markdown(history: list[dict]) -> str:
    """The block, or "" when no event has a liquid market."""
    events = [(a, e) for a, e in _events(history) if e.get("coherent", True)
              and any(isinstance(m, dict) and not m.get("thin") and isinstance(m.get("yes"), (int, float)) for m in e["markets"])]
    if not events:
        return ""
    sim = _sim_title(history)
    parts = []
    for as_of, e in events[:MAX_EVENTS]:
        rows = [m for m in e["markets"] if isinstance(m, dict) and isinstance(m.get("yes"), (int, float))
                and not m.get("thin")][:MAX_ROWS]         # a thin price is not shown as if it were a view
        winner = sim and any(w in str(e.get("title") or "").lower() for w in ("champion", "winner"))
        head = f"**{e.get('title')}** (ends {e.get('ends') or 'n/a'}, volume ${int(e.get('volume') or 0):,}, as of {as_of}; {e.get('url')})"
        if winner:
            from prophet_agent.forecast.sports import club_key
            lines = ["| Outcome | Market price | Simulation |", "|---|---|---|"]
            for m in rows:
                s = sim.get(club_key(str(m.get("label"))))
                lines.append(f"| {m.get('label')} | {100 * m['yes']:.1f}% | "
                             f"{'' if s is None else f'{100 * s:.1f}%'} |")
        else:
            lines = ["| Outcome | Market price |", "|---|---|"]
            lines += [f"| {m.get('label')} | {100 * m['yes']:.1f}% |" for m in rows]
        parts.append(head + "\n\n" + "\n".join(lines))
    return f"{HEADER}:\n\n" + "\n\n".join(parts)
