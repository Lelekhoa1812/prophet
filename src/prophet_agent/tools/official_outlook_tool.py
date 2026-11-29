"""official_outlook: the IMF World Economic Outlook projections for one economy (opendata/official_outlook.py).

Motivation vs Logic
Motivation: the unemployment and cash-rate missions recorded official projections ("IMF WEO", "RBA SMP", "OECD") from memory
when the pages they guessed failed; 68 of 103 driver-map benchmarks in eleven rounds were written on no page the mission
read. Logic: one keyless call returns the economy's last published years and the IMF's projections per indicator (the
unemployment rate, inflation, real GDP growth by default), with the vintage and source address to cite.
"""
from __future__ import annotations

from typing import Any

from prophet_agent.opendata import official_outlook as oo
from prophet_agent.runtime.runner import ArgumentRejected, Tool

ALLOWED = {"country", "indicators"}


def _run(args: dict, _key: str) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ArgumentRejected("the arguments must be an object")
    extra = sorted(set(args) - ALLOWED)
    if extra:
        raise ArgumentRejected(f"unknown arguments {extra}; allowed: {sorted(ALLOWED)}")
    country = args.get("country")
    if not isinstance(country, str) or not country.strip():
        raise ArgumentRejected("country is required: an ISO3 code (AUS, VNM, USA) or a name such as 'Australia'")
    indicators = args.get("indicators")
    if indicators is not None and (not isinstance(indicators, list) or not indicators or len(indicators) > 6
                                   or not all(isinstance(i, str) for i in indicators)):
        raise ArgumentRejected(f"indicators must be a list of up to 6 codes from {sorted(oo.INDICATORS)}")
    try:
        return oo.outlook(country, indicators)
    except ValueError as exc:
        raise ArgumentRejected(str(exc)) from None


def official_outlook_tool() -> Tool:
    return Tool("official_outlook", _run, idempotent=True)


OFFICIAL_OUTLOOK_SPEC = {
    "name": "official_outlook",
    "title": "Official outlook",
    "activity": "Reading the IMF's projections",
    "description": "The IMF World Economic Outlook's projections for one economy, keyless: per indicator the last five "
                   "published years and each projected year, with the vintage (for example October 2026) and the source "
                   "address. Indicators: LUR (unemployment rate), PCPIPCH (inflation, annual average), PCPIEPCH (inflation, "
                   "end of period), NGDP_RPCH (real GDP growth), GGXCNL_NGDP (fiscal balance, % of GDP), BCA_NGDPD (current "
                   "account, % of GDP). Figures are annual: compare a monthly or quarterly forecast by its calendar-year "
                   "mean. Cite it in driver_map benchmarks as 'official_outlook' with the figures as returned.",
    "args": {
        "country": "ISO3 code (AUS, VNM, USA, CHN) or a name such as 'Australia' or 'Vietnam'",
        "indicators": "optional list of codes (default ['LUR', 'PCPIPCH', 'NGDP_RPCH'])",
    },
}
