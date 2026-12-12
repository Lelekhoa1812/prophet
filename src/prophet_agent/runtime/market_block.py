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

import re
from typing import Any

HEADER = "What event markets priced (prices of traded contracts read from a public market, not forecasts of this system)"
MAX_EVENTS = 6
MAX_ROWS = 10
GAP_POINTS = 4.0            # a title price and a simulated chance this many points apart are named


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


def all_events(history: list[dict]) -> list[tuple[str, dict]]:
    """(as_of, event) for every event of every successful prediction_markets call in the mission, the sub-agents' own calls
    included, one row per call and event (no de-duplication by address, so two snapshots of one event both count).

    Round 20261207-100906 (SPX, mission cf4f8621): the driver table printed "Polymarket 66.5% (by Dec 2027)", the price a
    sub-agent's prediction_markets call stored for the Russia x Ukraine ceasefire contract. The price check read only the
    lead's own calls, whose prices did not include it, and blocked the answer as an invented market price. A price any call of
    the mission printed is a stored price, as grounding already reads a sub-agent's evidence."""
    out: list[tuple[str, dict]] = []

    def walk(items: list) -> None:
        for h in reversed(items):
            if not isinstance(h, dict):
                continue
            if h.get("kind") == "subagent":
                walk(h.get("evidence") or [])
                continue
            if h.get("kind") != "tool" or h.get("tool") != "prediction_markets" or "error" in h:
                continue
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            if not isinstance(full, dict):
                continue
            out.extend((str(full.get("as_of") or ""), e) for e in full.get("events") or []
                       if isinstance(e, dict) and isinstance(e.get("markets"), list))

    walk(history)
    return out


def _sim_title(history: list[dict]) -> dict[str, float]:
    from prophet_agent.forecast.sports import club_key
    from prophet_agent.runtime import league_table
    full = league_table.newest_season(history)
    if not full:
        return {}
    return {club_key(str(r["team"])): float(r["title"]) for r in full.get("teams") or []
            if isinstance(r, dict) and r.get("team") and isinstance(r.get("title"), (int, float))}


_BRACKET = re.compile(r"([\d,]+(?:\.\d+)?)\s*to\s*([\d,]+(?:\.\d+)?)")


def implied_quantiles(markets: list[dict], levels: tuple[float, ...] = (0.1, 0.5, 0.9)) -> dict[float, float] | None:
    """Quantiles of the distribution a set of exclusive bracket prices implies ("7,400 to 7,599.99" priced 30.5%), the mass
    spread evenly inside each bracket and the prices of the liquid brackets scaled to sum to 1. None when fewer than five
    brackets are liquid, or they hold under 80% of the mass (a distribution read from scraps is not one)."""
    bins = []
    for m in markets:
        if not isinstance(m, dict) or m.get("thin") or not isinstance(m.get("yes"), (int, float)):
            continue
        g = _BRACKET.search(str(m.get("label") or ""))
        if g:
            lo, hi = float(g.group(1).replace(",", "")), float(g.group(2).replace(",", ""))
            if hi > lo:
                bins.append((lo, hi, float(m["yes"])))
    total = sum(b[2] for b in bins)
    if len(bins) < 5 or total < 0.8:
        return None
    bins.sort()
    out, cum = {}, 0.0
    for lv in levels:
        cum = 0.0
        for lo, hi, w in bins:
            share = w / total
            if cum + share >= lv:
                out[lv] = lo + (hi - lo) * (lv - cum) / share if share > 0 else lo
                break
            cum += share
    return out if len(out) == len(levels) else None


def bracket_quantiles(history: list[dict]) -> list[dict]:
    """{title, url, month, q10, q50, q90} for each coherent bracket event of the mission whose prices imply a distribution, newest
    call first. The one reading of a bracket market's quantiles: the answer's market sentence is written from it, and the
    market-range check and the figure check accept what it returns.

    Rounds 20261212-174739 and 20261212-183947 (SPX): the sentence this module appends gave the year-end bracket market's
    median and 10-90% range (7,176; 6,661 to 7,544). The market-range check knew only the options benchmark's implied ranges,
    and the figure check only stored numbers, so both failed the verified answer on a sentence code wrote. Neither saw it then
    because the block is appended after the checks; the panel corpus showed it."""
    out = []
    for _as_of, e in _events(history):
        if not e.get("coherent", True) or not e.get("ends"):
            continue
        q = implied_quantiles(e["markets"])
        if q:
            out.append({"title": e.get("title"), "url": e.get("url"), "month": str(e["ends"])[:7],
                        "q10": q[0.1], "q50": q[0.5], "q90": q[0.9]})
    return out


def index_comparison(history: list[dict]) -> str:
    """One sentence setting a year-end index market's implied range beside the delivered forecast's range for the same month,
    or "" when there is no liquid bracket event or no delivered row for its month.

    Motivation (Mission 11, 2026-12-01): the S&P 500 answer put its first month beside the options' range but had no market
    reading of where the index closes the year. A bracket market on the year-end close holds the crowd's median and spread. The
    series is a monthly average and the contract a closing price, so the sentence says so."""
    from prophet_agent.runtime import prediction_quality
    rows = prediction_quality.delivered_rows(history)
    if not rows:
        return ""
    for b in bracket_quantiles(history):
        if "s&p" not in str(b["title"] or "").lower():
            continue
        month = b["month"]
        row = next((r for r in rows if r["date"][:7] == month), None)
        if row is None:
            continue
        return (f"For {month}, the bracket market on {b['title']} implies a median of {b['q50']:,.0f} and a 10-90% range of "
                f"{b['q10']:,.0f} to {b['q90']:,.0f} ({b['url']}); the forecast's {month} centre is {row['point']:,.0f} with a "
                f"10-90% range of {row['q10']:,.0f} to {row['q90']:,.0f}. The series is a monthly average and the contract a "
                "closing price, so the two differ a little by construction.")
    return ""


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
            gaps = []
            for m in rows:
                s = sim.get(club_key(str(m.get("label"))))
                lines.append(f"| {m.get('label')} | {100 * m['yes']:.1f}% | "
                             f"{'' if s is None else f'{100 * s:.1f}%'} |")
                if s is not None and abs(100 * (s - m["yes"])) >= GAP_POINTS:
                    gaps.append((abs(s - m["yes"]), m.get("label"), s, m["yes"]))
            if gaps:
                # Round 20261130-232113 (EPL): the simulation had Manchester City at 14.0% and Liverpool at 7.9%; the market had
                # 5.0% and 13.2%. The answer led with the simulation alone. The gaps are stated, from the two stored sets.
                gaps.sort(reverse=True)
                lines.append("")
                lines.append("The simulation and the market differ most on: " + "; ".join(
                    f"{lab} (simulation {100 * a:.1f}%, market {100 * b:.1f}%)" for _, lab, a, b in gaps[:3])
                    + ". The market's price carries information the simulation does not use (team news, the squad's depth), "
                      "and the simulation carries the fixture list and its own ratings; neither is the settled view.")
        else:
            lines = ["| Outcome | Market price |", "|---|---|"]
            lines += [f"| {m.get('label')} | {100 * m['yes']:.1f}% |" for m in rows]
        parts.append(head + "\n\n" + "\n".join(lines))
    line = index_comparison(history)
    return f"{HEADER}:\n\n" + "\n\n".join(parts) + (f"\n\n{line}" if line else "")
