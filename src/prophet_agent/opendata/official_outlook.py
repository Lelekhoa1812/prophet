"""Official projections a macro forecast is compared with: the IMF World Economic Outlook, read from its keyless DataMapper API.

Motivation vs Logic
Motivation (audit of eleven panel rounds, 2026-11-30): of 103 benchmarks recorded in driver maps, 68 had figures written on
no page the mission had read. The unemployment and cash-rate missions wrote "RBA SMP", "IMF WEO" and "OECD" paths from
memory (AUUNEMP: "IMF World Economic Outlook October 2026: Australia unemployment 4.2% 2026, 4.4% 2027"), because the
pages they guessed returned 404. An official projection that is read, dated and cited is the benchmark a desk starts from.
Logic: the DataMapper API serves one indicator for every economy as JSON ({"values": {INDICATOR: {ISO3: {year: value}}}});
its indicators list names the vintage ("World Economic Outlook (October 2026)"). One request per indicator; the economy is
picked out locally. The result keeps the last five published years and every projected year (years from the vintage's
year on are projections), with the vintage and the source address, so a driver_map benchmark can cite it and the finish
checks can find its figures. Requests go through market._get (netguard, size and time caps) with the HTTP library's own
client string: the API refuses a browser string from a script.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

import httpx

from prophet_agent.opendata import market

BASE = "https://www.imf.org/external/datamapper/api/v1"
HEADERS = {"User-Agent": f"python-httpx/{httpx.__version__}", "Accept": "application/json"}
INDICATORS = {
    "LUR": "unemployment rate, per cent of the labour force (annual average)",
    "PCPIPCH": "consumer price inflation, annual average, per cent",
    "PCPIEPCH": "consumer price inflation, end of period, per cent",
    "NGDP_RPCH": "real GDP growth, per cent",
    "GGXCNL_NGDP": "general government net lending (+) or borrowing (-), per cent of GDP",
    "BCA_NGDPD": "current account balance, per cent of GDP",
}
COUNTRIES = {"australia": "AUS", "vietnam": "VNM", "viet nam": "VNM", "united states": "USA", "china": "CHN",
             "japan": "JPN", "united kingdom": "GBR", "euro area": "EURO", "new zealand": "NZL", "india": "IND",
             "indonesia": "IDN", "korea": "KOR", "singapore": "SGP", "thailand": "THA", "malaysia": "MYS",
             "philippines": "PHL", "canada": "CAN", "germany": "DEU", "france": "FRA", "world": "WEOWORLD"}
HISTORY_YEARS = 5


def country_code(name: str) -> str:
    """ISO3 code for a country name or code ("Australia", "aus", "VNM")."""
    text = (name or "").strip()
    if re.fullmatch(r"[A-Za-z]{3}", text) and text.lower() not in COUNTRIES:
        return text.upper()
    code = COUNTRIES.get(text.lower())
    if not code:
        raise ValueError(f"unknown country {name!r}: give an ISO3 code (AUS, VNM, USA) or one of "
                         + ", ".join(sorted(COUNTRIES)))
    return code


def vintage(body: bytes) -> dict[str, str]:
    """Indicator code -> the source line of the indicators list ("World Economic Outlook (October 2026)")."""
    data = json.loads(body)
    return {k: str(v.get("source") or "") for k, v in (data.get("indicators") or {}).items() if isinstance(v, dict)}


def _vintage_year(source: str) -> int | None:
    m = re.search(r"\((?:[A-Za-z]+ )?(\d{4})\)", source or "")
    return int(m.group(1)) if m else None


def parse(body: bytes, indicator: str, code: str, source: str = "") -> dict[str, Any]:
    """The economy's published years and projections for one indicator from a DataMapper answer."""
    data = json.loads(body)
    series = ((data.get("values") or {}).get(indicator) or {}).get(code)
    if not isinstance(series, dict) or not series:
        raise ValueError(f"the IMF answer has no {indicator} values for {code}")
    years = sorted((int(y), float(v)) for y, v in series.items() if re.fullmatch(r"\d{4}", str(y)) and v is not None)
    first_projection = _vintage_year(source)
    if first_projection is None:
        raise ValueError(f"the indicators list gives no vintage year for {indicator}: {source!r}")
    published = [(y, v) for y, v in years if y < first_projection][-HISTORY_YEARS:]
    projected = [(y, v) for y, v in years if y >= first_projection]
    return {"indicator": indicator, "what": INDICATORS.get(indicator, indicator), "country": code,
            "published": [{"year": y, "value": v} for y, v in published],
            "projection": [{"year": y, "value": v} for y, v in projected],
            "first_projected_year": first_projection}


def outlook(country: str, indicators: list[str] | None = None,
            get: Callable[[str], bytes] | None = None) -> dict[str, Any]:
    """The WEO projections for one economy. ``get`` returns a URL's body (tests pass a stub)."""
    code = country_code(country)
    wanted = [i.strip().upper() for i in (indicators or ["LUR", "PCPIPCH", "NGDP_RPCH"])]
    unknown = [i for i in wanted if i not in INDICATORS]
    if unknown:
        raise ValueError(f"unknown indicators {unknown}; known: {sorted(INDICATORS)}")
    fetch = get or (lambda u: market._get(u, timeout_s=60.0, resolver=None, headers=HEADERS)[0])
    try:
        sources = vintage(fetch(f"{BASE}/indicators"))
        rows = [parse(fetch(f"{BASE}/{i}"), i, code, sources.get(i, "")) for i in wanted]
    except market.MarketError as exc:
        raise ValueError(f"the IMF DataMapper did not answer: {exc}") from None
    vintages = sorted({sources.get(i, "") for i in wanted} - {""})
    return {"kind": "imf_weo", "label": "official projection", "country": code, "vintage": "; ".join(vintages),
            "source_url": f"{BASE}/{wanted[0]}", "source_urls": [f"{BASE}/{i}" for i in wanted], "indicators": rows,
            "note": ("annual figures: compare a monthly or quarterly forecast by its calendar-year mean; years from "
                     "first_projected_year on are the IMF's projections, earlier years are published outcomes")}
