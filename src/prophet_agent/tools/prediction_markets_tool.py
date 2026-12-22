"""prediction_markets: what traded event contracts price for a topic, read keyless from a public market's search endpoint.

Motivation vs Logic
Motivation (Mission 11, owner rule "probabilities from a model or a market where one exists"): the panel's scenario probabilities
were judgement for the central-bank decision, the recession and the title race, because futures and bookmaker pages sit behind
bot checks. Traded event contracts are public: a contract that pays 1 if the event happens has a price that reads as a
probability when it is liquid (a December rate decision, "US recession by end of 2026", a season's winner, a year-end index
bracket). Logic: one search call, active events only; each market of an event with its Yes price (the mid of the last bid and
ask when both exist, else the last price), traded volume and a thin flag (volume under min_volume or a bid-ask gap over 0.05).
A thin price is shown and is not a probability to use. The event's page address is returned so a scenario may cite it as the
evidence of a market-sourced probability. The tool reads; it never trades.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any
from urllib.parse import urlencode

from prophet_agent.opendata import market
from prophet_agent.runtime.runner import ArgumentRejected, Tool

SEARCH = "https://gamma-api.polymarket.com/public-search"
EVENT_PAGE = "https://polymarket.com/event/{slug}"
ALLOWED = {"query", "max_events", "min_volume", "ends_before", "title_has", "venue"}
MAX_EVENTS = 8
MAX_MARKETS = 14
THIN_GAP = 0.05          # a bid-ask gap wider than this is a price nobody stands behind
COHERENT = 0.12          # prices of exclusive outcomes should sum to 1 within this


def _events_wanted(args: dict, default: int) -> int:
    """How many events to list. An allowance, so a count outside the limits is read as the nearest one allowed."""
    n = args.get("max_events", default)
    if not isinstance(n, int) or isinstance(n, bool):
        raise ArgumentRejected(f"max_events must be a whole number from 1 to {MAX_EVENTS}")
    return max(1, min(MAX_EVENTS, n))


def _fetch(url: str) -> bytes:
    return market._get(url, timeout_s=market.DEFAULT_TIMEOUT_S, resolver=None, headers={"User-Agent": "Mozilla/5.0",
                                                                                       "Accept": "application/json"})[0]


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def _listed(v: Any) -> list:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return []
    return v if isinstance(v, list) else []


def _market_row(m: dict, min_volume: float) -> dict | None:
    if m.get("closed") or m.get("active") is False:
        return None
    outcomes = [str(o).lower() for o in _listed(m.get("outcomes"))]
    prices = [_num(p) for p in _listed(m.get("outcomePrices"))]
    if "yes" not in outcomes or len(prices) != len(outcomes):
        return None
    last = prices[outcomes.index("yes")]
    bid, ask = _num(m.get("bestBid")), _num(m.get("bestAsk"))
    mid = round((bid + ask) / 2, 4) if bid is not None and ask is not None and ask >= bid else last
    if mid is None:
        return None
    vol = _num(m.get("volumeNum") if m.get("volumeNum") is not None else m.get("volume")) or 0.0
    gap = round(ask - bid, 4) if bid is not None and ask is not None else None
    return {"label": str(m.get("groupItemTitle") or m.get("question") or "")[:110], "question": str(m.get("question") or "")[:160],
            "yes": mid, "bid": bid, "ask": ask, "volume": round(vol), "ends": str(m.get("endDate") or "")[:10],
            "thin": bool(vol < min_volume or (gap is not None and gap > THIN_GAP))}


# A second public venue (Mission 11, 2026-12-01). Kalshi's market list answers keyless and holds what Polymarket's search did not:
# the Fed funds rate after each coming meeting (cumulative "Above x%" contracts, volume in the hundreds of thousands), the NBER
# recession of this and next year, and the S&P 500's close at year end in 100-point brackets. A topic names a series.
KALSHI = "https://api.elections.kalshi.com/trade-api/v2/events"
KALSHI_PAGE = "https://kalshi.com/markets/{series}"
KALSHI_TOPICS = {"fed funds rate": "KXFED", "recession": "KXRECSSNBER", "s&p 500 year end": "KXINXY"}
KALSHI_MIN_CONTRACTS = 1000   # a contract pays $1, so volume in contracts is a dollar scale; a bracket under it is thin


def _kalshi_row(m: dict, min_volume: float) -> dict | None:
    if str(m.get("status") or "active") not in ("active", "open"):
        return None
    bid, ask, last = _num(m.get("yes_bid_dollars")), _num(m.get("yes_ask_dollars")), _num(m.get("last_price_dollars"))
    if bid is not None and ask is not None and ask >= bid and (ask > 0 or bid > 0):
        mid = round((bid + ask) / 2, 4)
    elif last:
        mid = last
    else:
        return None
    vol = _num(m.get("volume_fp")) or 0.0
    gap = round(ask - bid, 4) if bid is not None and ask is not None else None
    label = str(m.get("yes_sub_title") or m.get("subtitle") or m.get("title") or "")[:110]
    return {"label": label, "question": str(m.get("title") or "")[:160], "yes": mid, "bid": bid, "ask": ask,
            "volume": round(vol), "ends": str(m.get("expected_expiration_time") or m.get("close_time") or "")[:10],
            "thin": bool(vol < min_volume or (gap is not None and gap > THIN_GAP))}


def _run_kalshi(args: dict, get, now: date) -> dict[str, Any]:
    topic = str(args.get("query") or "").strip().lower()
    if topic not in KALSHI_TOPICS:
        raise ArgumentRejected(f"for venue kalshi the query is one of {sorted(KALSHI_TOPICS)}")
    n = _events_wanted(args, 3)
    min_volume = args.get("min_volume", KALSHI_MIN_CONTRACTS)
    if not isinstance(min_volume, (int, float)) or isinstance(min_volume, bool) or min_volume < 0:
        raise ArgumentRejected("min_volume must be a number of contracts, 0 or more")
    series = KALSHI_TOPICS[topic]
    body = (get or _fetch)(KALSHI + "?" + urlencode({"series_ticker": series, "status": "open", "with_nested_markets": "true",
                                                    "limit": 12}))
    try:
        doc = json.loads(body)
    except ValueError:
        raise ArgumentRejected("the market list answered something that is not data") from None
    events = []
    for e in (doc.get("events") if isinstance(doc, dict) else None) or []:
        if not isinstance(e, dict):
            continue
        rows = [r for r in (_kalshi_row(m, float(min_volume)) for m in e.get("markets") or [] if isinstance(m, dict)) if r]
        if not rows:
            continue
        end = min((r["ends"] for r in rows if r["ends"]), default="")
        try:
            if end and date.fromisoformat(end) < now:
                continue
        except ValueError:
            end = ""
        exclusive = bool(e.get("mutually_exclusive"))
        total = round(sum(r["yes"] for r in rows), 3) if len(rows) > 1 else None
        if not exclusive and len(rows) > 1:
            # "Above 4.25%" contracts are cumulative: the ones at 0 or 1 say nothing, the ones between show the spread.
            rows = [r for r in rows if 0.03 <= r["yes"] <= 0.97]
            if not rows:
                continue
        rows.sort(key=lambda r: -r["yes"])
        if len(rows) == 1 and total is None:
            rows[0]["label"] = str(e.get("title") or rows[0]["label"])[:110]    # "Starts" or "Yes" says nothing alone
        events.append({"title": str(e.get("title") or "")[:140], "url": KALSHI_PAGE.format(series=series.lower()) + "#" + str(e.get("event_ticker") or ""), "ends": end,
                       "volume": round(sum(r["volume"] for r in rows)), "markets": rows[:MAX_MARKETS], "outcomes_sum": total,
                       "exclusive": exclusive,
                       "coherent": (not exclusive) or total is None or abs(total - 1) <= COHERENT})
    events.sort(key=lambda e: e["ends"] or "9999")
    return {"query": args.get("query"), "venue": "kalshi", "as_of": now.isoformat(), "events": events[:n], "found": len(events),
            "how_to_use": ("a market's `yes` is the price of a contract that pays 1 if the label happens: read it as a probability "
                           "only when `thin` is false. 'Above x%' contracts are cumulative (the chance the rate is above x after "
                           "the meeting). For a scenario probability_source 'market', cite the event `url` as the evidence. An "
                           "event of brackets that exclude each other whose prices do not sum to 1 within 0.12 is not relied on."),
            "note": "prices of traded event contracts, not forecasts by this system; a thin or old market is shown, not relied on"}


def _run(args: dict, _key: str, get=None, today: date | None = None) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ArgumentRejected("the arguments must be an object")
    extra = sorted(set(args) - ALLOWED)
    if extra:
        raise ArgumentRejected(f"unknown arguments {extra}; allowed: {sorted(ALLOWED)}")
    venue = str(args.get("venue") or "polymarket").lower()
    if venue not in ("polymarket", "kalshi"):
        raise ArgumentRejected("venue is polymarket (default) or kalshi")
    if venue == "kalshi":
        return _run_kalshi(args, get, today or date.today())
    query = str(args.get("query") or "").strip()
    if not 3 <= len(query) <= 90:
        raise ArgumentRejected("query is the topic in a few words (for example 'Reserve Bank of Australia decision')")
    n = _events_wanted(args, 5)
    min_volume = args.get("min_volume", 20000)
    if not isinstance(min_volume, (int, float)) or isinstance(min_volume, bool) or min_volume < 0:
        raise ArgumentRejected("min_volume must be a number of dollars, 0 or more")
    words = args.get("title_has") or []
    if not isinstance(words, list) or not all(isinstance(w, str) and w.strip() for w in words) or len(words) > 8:
        raise ArgumentRejected("title_has is a list of up to 8 words, one of which the event's title must hold")
    words = [w.strip().lower() for w in words]
    before = None
    if args.get("ends_before"):
        try:
            before = date.fromisoformat(str(args["ends_before"]))
        except ValueError:
            raise ArgumentRejected("ends_before must be an ISO date") from None
    now = today or date.today()
    body = (get or _fetch)(SEARCH + "?" + urlencode({"q": query, "limit_per_type": 12, "events_status": "active"}))
    try:
        doc = json.loads(body)
    except ValueError:
        raise ArgumentRejected("the market search answered something that is not data") from None
    events = []
    for e in (doc.get("events") if isinstance(doc, dict) else None) or []:
        if not isinstance(e, dict) or e.get("closed") or e.get("active") is False or not e.get("slug"):
            continue
        end = str(e.get("endDate") or "")[:10]
        try:
            end_d = date.fromisoformat(end) if end else None
        except ValueError:
            end_d = None
        if end_d is not None and (end_d < now or (before is not None and end_d > before)):
            continue
        if words and not any(w in str(e.get("title") or "").lower() for w in words):
            continue
        rows = [r for r in (_market_row(m, float(min_volume)) for m in e.get("markets") or [] if isinstance(m, dict)) if r]
        if not rows:
            continue
        rows.sort(key=lambda r: -r["yes"])
        total = round(sum(r["yes"] for r in rows), 3) if len(rows) > 1 else None
        exclusive = bool(e.get("negRisk"))
        events.append({"title": str(e.get("title") or "")[:140], "url": EVENT_PAGE.format(slug=e["slug"]), "ends": end,
                       "volume": round(_num(e.get("volume")) or 0), "markets": rows[:MAX_MARKETS], "outcomes_sum": total,
                       "exclusive": exclusive,
                       "coherent": (not exclusive) or total is None or abs(total - 1) <= COHERENT})
    events.sort(key=lambda e: -e["volume"])
    return {"query": query, "as_of": now.isoformat(), "events": events[:n], "found": len(events),
            "how_to_use": ("a market's `yes` is the price of a contract that pays 1 if the label happens: read it as a probability "
                           "only when `thin` is false; for a scenario probability_source 'market', cite the event `url` as "
                           "the evidence. An event with outcomes that exclude each other (`exclusive`) whose prices do not "
                           "sum to 1 within 0.12 (`coherent` false) is not relied on."),
            "note": "prices of traded event contracts, not forecasts by this system; a thin or old market is shown, not relied on"}


def observe(result: dict) -> dict:
    out = {"query": result["query"], "as_of": result["as_of"], "found": result["found"], "how_to_use": result["how_to_use"]}
    out["events"] = [{"title": e["title"], "url": e["url"], "ends": e["ends"], "volume": e["volume"],
                      "outcomes_sum": e["outcomes_sum"],
                      "markets": [f"{m['label']}: {100 * m['yes']:.1f}%{' (thin)' if m['thin'] else ''}" for m in e["markets"][:10]]}
                     for e in result["events"]]
    return out


def prediction_markets_tool(get=None) -> Tool:
    return Tool("prediction_markets", lambda a, k: _run(a, k, get), idempotent=True, title="Prediction markets",
                activity="Reading what event markets price", observe=observe)


PREDICTION_MARKETS_SPEC = {
    "name": "prediction_markets",
    "title": "Prediction markets",
    "activity": "Reading what event markets price",
    "description": "Prices of traded event contracts for a topic (a central-bank decision at a coming meeting, a recession by a "
                   "date, a season's winner, a year-end index or gold bracket), read keyless from a public market, with each "
                   "market's Yes price, volume and a thin flag. A liquid price is a market-sourced probability for a scenario "
                   "or a benchmark for a model's probability; cite the returned event url as the evidence and set "
                   "probability_source 'market'. A thin price is not relied on.",
    "args": {"query": "the topic in a few words, for example 'Reserve Bank of Australia decision', 'US recession', "
                      "'English Premier League winner', 'S&P 500 close end of 2026', 'gold price'",
             "max_events": "optional, 1 to 8 (default 5)",
             "title_has": "optional list of words; only events whose title holds one of them",
             "min_volume": "optional dollars below which a market is thin (default 20000)",
             "ends_before": "optional ISO date: only events ending by then",
             "venue": "optional: polymarket (default) or kalshi; for kalshi the query is 'fed funds rate', 'recession' or "
                      "'S&P 500 year end' (the rate after each coming Fed meeting, the NBER recession, the year-end close)"},
}
