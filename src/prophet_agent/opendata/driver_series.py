"""Named driver series for each forecast domain, fetched keyless from FRED and aligned to a target series without look-ahead.

Motivation vs Logic
Motivation (round 20261128-110827, owner decision 2026-11-28): AUUNEMP tried to finish 17 times and SPX 3 times; neither
scored an outside driver against its target, although the blocking checks named the step every time. The owner chose that
the harness runs the core driver test itself and the model interprets it. That needs data the harness can fetch without a
model choosing it: named series per domain and place.
Logic: CANDIDATES lists, per domain (driver_families.DOMAINS) and place, up to twelve series ids with the driver family
each measures. Each was fetched on 2026-11-28 and holds data to within two months of that date (the OECD business and
consumer confidence series for Australia stop in 2023 and 2024, so they are left out). ``aligned`` turns a driver's dated
values into one value per target period: the mean of the driver's observations inside that period, then shifted one period
later, so the value at period t is what was known by the end of period t-1 (publication lags of a month or less cannot leak
the period being forecast). Periods before the driver starts are None; a gap inside the driver carries the last value.
"""
from __future__ import annotations

import bisect
from datetime import date
from typing import Any

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}"
RBA_CSV = "https://www.rba.gov.au/statistics/tables/csv/{table}-data.csv"
# Round 20261130-101126 (AURATE): the cash rate's scan held no inflation and no activity series, the two inputs the RBA
# sets the rate on, and the answer listed both families as "not scored (sources unreachable)". FRED's Australian CPI stops in
# 2025-Q1, so inflation is RBA G1's trimmed mean (year-ended, quarterly) and activity H1's real GDP growth (year-ended,
# quarterly), both fetched keyless from the RBA. Both are stamped at the quarter's end and published about four to nine
# weeks later, so they are shifted QUARTERLY_LAG_DAYS before alignment: a quarter's figure is read from the end of the
# month after it was published, never the month it describes.
QUARTERLY_LAG_DAYS = 92


# OECD monthly series reach FRED six to eight weeks after their month; the scan's one-period shift covers four.
OECD_LAG_DAYS = 45


def _d(family: str, sid: str, label: str) -> dict[str, Any]:
    row: dict[str, Any] = {"family": family, "id": sid, "label": label, "url": FRED_CSV.format(id=sid)}
    if "OECD" in label:
        row["lag_days"] = OECD_LAG_DAYS
    return row


def _rba(family: str, table: str, sid: str, label: str) -> dict[str, Any]:
    return {"family": family, "id": sid, "label": label, "url": RBA_CSV.format(table=table), "format": "rba",
            "lag_days": QUARTERLY_LAG_DAYS}


_AU_INFLATION = _rba("inflation", "g1", "GCPIOCPMTMYP", "Australia trimmed-mean inflation, year-ended (quarterly, RBA G1)")
_AU_GDP = _rba("activity", "h1", "GGDPCVGDPY", "Australia real GDP growth, year-ended (quarterly, RBA H1)")


_US_RATES = _d("monetary_policy", "FEDFUNDS", "US federal funds rate (monthly)")
_US_UNEMP = _d("global_spillover", "UNRATE", "US unemployment rate (monthly)")
_BRENT = _d("commodities_energy", "DCOILBRENTEU", "Brent crude oil price (daily)")
_USD = _d("us_dollar", "DTWEXBGS", "US dollar broad trade-weighted index (daily)")
_US10Y = _d("financial_conditions", "DGS10", "US 10-year Treasury yield (daily)")
_VIX = _d("volatility", "VIXCLS", "CBOE VIX, S&P 500 30-day implied volatility (daily)")
# Mission 11 (2026-11-30): the registered catalogue grows past five series per target so a scan covers the families a desk
# reads (policy, inflation, activity, labour, credit, external, global spillover, risk, flows). Every series below was fetched
# keyless on 2026-11-30 (research_notes/Mission 11 fundamentals depth/signal_catalogue.md, registry rows R01 to R103) and holds
# data to within three months of that date. Series that did not fetch are not listed: no keyless monthly gold price, no
# Vietnamese quarterly labour series, no China industrial output or ISM (404).
_AU_CLI = _d("activity", "AUSLOLITOAASTSAM", "Australia OECD composite leading indicator (monthly)")
# A FRED quarterly series is stamped at its quarter's start and published a quarter or more after its end: read it from six
# months after the stamp, never from the stamp itself (the scan aligns by date).
FRED_QUARTERLY_LAG_DAYS = 183
_AU_HOUSE = {**_d("financial_conditions", "QAUR628BIS", "Australia real residential property prices, BIS (quarterly)"),
             "lag_days": FRED_QUARTERLY_LAG_DAYS}
_CN_CLI = _d("global_spillover", "CHNLOLITOAASTSAM", "China OECD composite leading indicator (monthly)")
_CN_RATE = _d("global_spillover", "IR3TIB01CNM156N", "China 3-month interbank rate (monthly, OECD)")
_EPU_US = _d("geopolitics", "USEPUINDXM", "US economic policy uncertainty index (monthly)")
_GVZ = _d("risk_appetite", "GVZCLS", "CBOE gold volatility index (daily)")
_BAA = _d("financial_conditions", "BAA10Y", "Moody's Baa corporate yield less 10-year Treasury (daily)")
_US_CPI = _d("inflation", "CPIAUCSL", "US consumer price index (monthly)")
_US_IP = _d("activity", "INDPRO", "US industrial production (monthly)")
_US_SENT = _d("flows_positioning", "UMCSENT", "University of Michigan consumer sentiment (monthly)")
_US_CFNAI = _d("activity", "CFNAI", "Chicago Fed national activity index (monthly)")
_US_CLAIMS = _d("labour_market", "ICSA", "US initial jobless claims (weekly)")
_M2 = _d("investment_flows", "M2SL", "US M2 money stock (monthly)")

CANDIDATES: dict[str, dict[str, list[dict[str, str]]]] = {
    "labour_market": {
        "Australia": [_AU_GDP, _d("monetary_policy", "IRSTCI01AUM156N", "Australia interbank overnight rate (monthly, OECD)"),
                      _d("financial_conditions", "IRLTLT01AUM156N", "Australia 10-year government bond yield (monthly, OECD)"),
                      _US_UNEMP, {**_BRENT, "family": "external_trade"}, _AU_INFLATION, _AU_CLI, _AU_HOUSE, _CN_CLI, _EPU_US,
                      {**_USD, "family": "financial_conditions"}, {**_VIX, "family": "geopolitics"}],
        "*": [_US_UNEMP, _US_RATES, {**_BRENT, "family": "external_trade"}, {**_USD, "family": "financial_conditions"}, _CN_CLI, _CN_RATE, _EPU_US,
              {**_VIX, "family": "geopolitics"}, _US10Y, _US_IP],
    },
    "policy_rate": {
        "Australia": [_AU_INFLATION, _AU_GDP,
                      _d("labour_market", "LRUNTTTTAUM156S", "Australia unemployment rate (monthly, OECD harmonised)"),
                      _d("financial_conditions", "IRLTLT01AUM156N", "Australia 10-year government bond yield (monthly, OECD)"),
                      {**_US_RATES, "family": "global_spillover"}, _AU_CLI, _AU_HOUSE, _CN_CLI,
                      {**_BRENT, "family": "external_trade"}, {**_USD, "family": "financial_conditions"}, _EPU_US,
                      {**_VIX, "family": "geopolitics"}],
        "*": [{**_US_RATES, "family": "global_spillover"}, _US10Y, _BRENT, _US_CPI, _US_UNEMP, _US_IP,
              {**_USD, "family": "financial_conditions"}, _EPU_US],
    },
    "precious_metal": {
        "*": [_d("real_rates", "DFII10", "US 10-year real yield, TIPS (daily)"), _USD,
              _d("inflation", "T10YIE", "US 10-year breakeven inflation (daily)"),
              {**_VIX, "family": "risk_appetite"}, {**_BRENT, "family": "inflation"}, _GVZ, _EPU_US, _M2, {**_BAA, "family": "risk_appetite"},
              {**_US_RATES, "family": "monetary_policy"}, _d("monetary_policy", "T10Y2Y", "US 10-year less 2-year yield (daily)"),
              _US_CPI,
              # Mission 11 batch 2 (fetched keyless 2026-11-30): liquidity, the term premium, forward inflation and public debt,
              # the families the gold list lacked (fiscal_policy had none).
              _d("monetary_policy", "WALCL", "Federal Reserve total assets (weekly)"),
              _d("real_rates", "THREEFYTP10", "US 10-year Treasury term premium, ACM (daily)"),
              _d("inflation", "T5YIFR", "US 5-year, 5-year forward inflation expectation (daily)"),
              {**_d("fiscal_policy", "GFDEGDQ188S", "US federal debt as a share of GDP (quarterly)"),
               "lag_days": FRED_QUARTERLY_LAG_DAYS}],
    },
    "equity_index": {
        "*": [{**_US10Y, "family": "monetary_policy"}, _d("financial_conditions", "T10Y2Y", "US 10-year less 2-year yield (daily)"),
              _VIX, {**_USD, "family": "flows_positioning"}, {**_BRENT, "family": "inflation"}, _BAA, _US_CPI,
              {**_US_UNEMP, "family": "activity"}, _US_IP, _US_SENT, _US_CFNAI, {**_EPU_US, "family": "geopolitics"}],
    },
    "currency": {
        "*": [{**_USD, "family": "global_spillover"}, _US10Y, _BRENT, {**_VIX, "family": "sentiment"}],
    },
    "commodity": {
        "*": [{**_USD, "family": "financial_conditions"}, {**_US10Y, "family": "monetary_policy"},
              {**_BRENT, "family": "global_spillover"}, {**_VIX, "family": "sentiment"}],
    },
}

# Audit 2026-12-20: inflation, growth, bond yield, housing and crypto goals are held to the driver gates, so the harness scan
# needs series for them. Every id below is one an earlier mission fetched keyless (the lists above); none is new and unverified.
_AU_10Y = _d("financial_conditions", "IRLTLT01AUM156N", "Australia 10-year government bond yield (monthly, OECD)")
_AU_RATE = _d("monetary_policy", "IRSTCI01AUM156N", "Australia interbank overnight rate (monthly, OECD)")
_AU_UNEMP = _d("labour_market", "LRUNTTTTAUM156S", "Australia unemployment rate (monthly, OECD harmonised)")
_T10Y2Y = _d("financial_conditions", "T10Y2Y", "US 10-year less 2-year yield (daily)")
_T10YIE = _d("inflation", "T10YIE", "US 10-year breakeven inflation (daily)")
_TERMP = _d("term_premium", "THREEFYTP10", "US 10-year Treasury term premium, ACM (daily)")
_WALCL = _d("liquidity", "WALCL", "Federal Reserve total assets (weekly)")
_REAL10 = _d("liquidity", "DFII10", "US 10-year real yield, TIPS (daily)")

CANDIDATES.update({
    "inflation": {
        "Australia": [{**_AU_INFLATION, "family": "expectations"}, _AU_UNEMP, _AU_RATE, {**_AU_GDP, "family": "activity"},
                      {**_BRENT, "family": "commodities_energy"}, {**_USD, "family": "external_trade"},
                      {**_US_RATES, "family": "global_spillover"}, {**_US_SENT, "family": "sentiment"}, _AU_10Y],
        "*": [{**_US_CPI, "family": "expectations"}, {**_T10YIE, "family": "expectations"}, {**_US_UNEMP, "family": "labour_market"},
              {**_US_RATES, "family": "monetary_policy"}, {**_BRENT, "family": "commodities_energy"},
              {**_USD, "family": "external_trade"}, {**_US_IP, "family": "activity"}, {**_US_SENT, "family": "sentiment"},
              {**_M2, "family": "financial_conditions"}],
    },
    "growth": {
        "Australia": [_AU_UNEMP, _AU_RATE, {**_AU_INFLATION, "family": "inflation"}, {**_AU_CLI, "family": "activity"},
                      {**_BRENT, "family": "commodities_energy"}, {**_CN_CLI, "family": "global_spillover"}, _AU_10Y,
                      {**_EPU_US, "family": "geopolitics"}, {**_US_SENT, "family": "sentiment"}],
        "*": [{**_US_IP, "family": "activity"}, {**_US_CFNAI, "family": "activity"}, {**_US_UNEMP, "family": "labour_market"},
              {**_US_RATES, "family": "monetary_policy"}, _T10Y2Y, {**_US_CPI, "family": "inflation"},
              {**_BRENT, "family": "commodities_energy"}, {**_EPU_US, "family": "geopolitics"},
              {**_US_SENT, "family": "sentiment"}, {**_CN_CLI, "family": "global_spillover"}],
    },
    "bond_yield": {
        "Australia": [_AU_RATE, {**_AU_INFLATION, "family": "inflation"}, {**_AU_GDP, "family": "activity"},
                      {**_US_RATES, "family": "global_spillover"}, {**_US10Y, "family": "global_spillover"},
                      {**_USD, "family": "financial_conditions"}, {**_EPU_US, "family": "geopolitics"},
                      {**_VIX, "family": "sentiment"}],
        "*": [{**_US_RATES, "family": "monetary_policy"}, {**_US_CPI, "family": "inflation"}, _T10YIE, _TERMP,
              {**_US_IP, "family": "activity"}, _T10Y2Y, {**_VIX, "family": "sentiment"}, {**_EPU_US, "family": "geopolitics"},
              {**_USD, "family": "global_spillover"}],
    },
    "housing": {
        "Australia": [{**_AU_HOUSE, "family": "affordability_credit"}, _AU_RATE, _AU_UNEMP,
                      {**_AU_INFLATION, "family": "inflation"}, {**_AU_10Y, "family": "financial_conditions"},
                      {**_US_SENT, "family": "sentiment"}, {**_CN_CLI, "family": "external_trade"}],
        "*": [{**_US_RATES, "family": "monetary_policy"}, {**_US10Y, "family": "affordability_credit"},
              {**_US_UNEMP, "family": "labour_market"}, {**_US_CPI, "family": "inflation"}, _T10Y2Y,
              {**_US_SENT, "family": "sentiment"}, {**_US_IP, "family": "supply_pipeline"}, {**_EPU_US, "family": "geopolitics"}],
    },
    "crypto": {
        "*": [_WALCL, _REAL10, {**_USD, "family": "liquidity"}, {**_M2, "family": "liquidity"},
              {**_US_RATES, "family": "monetary_policy"}, {**_VIX, "family": "risk_appetite"},
              {**_BAA, "family": "financial_conditions"}, {**_EPU_US, "family": "geopolitics"}],
    },
})
CANDIDATES["single_stock"] = {
    "*": [{**_US10Y, "family": "monetary_policy"}, {**_US_RATES, "family": "monetary_policy"}, _T10Y2Y,
          {**_BAA, "family": "financial_conditions"}, {**_VIX, "family": "sentiment"}, {**_USD, "family": "geopolitics"},
          {**_US_SENT, "family": "sentiment"}, {**_US_IP, "family": "industry_cycle"}, {**_EPU_US, "family": "geopolitics"},
          {**_US_CPI, "family": "company_earnings"}],
}
LAG_PERIODS = 1


def shifted(rows: list[tuple[str, float]], days: int) -> list[tuple[str, float]]:
    """Rows restamped ``days`` later: the date a figure could first be read, for series published well after their period."""
    if not days:
        return rows
    from datetime import timedelta
    return [((date.fromisoformat(str(d)[:10]) + timedelta(days=days)).isoformat(), v) for d, v in rows]


def candidates(domain: str, place: str | None) -> list[dict[str, str]]:
    """The driver series for a domain and place (the place's own list, else the domain's general one), or []."""
    by_place = CANDIDATES.get(domain) or {}
    return [dict(c) for c in (by_place.get(place or "") or by_place.get("*") or [])]


def aligned(target_dates: list[str], rows: list[tuple[str, float]], lag: int = LAG_PERIODS) -> list[float | None]:
    """One value per target period: the mean of the driver inside [date_i, date_i+1) (the last period runs one median step),
    shifted ``lag`` periods later. None where the driver has no value yet."""
    days = [date.fromisoformat(str(d)[:10]) for d in target_dates]
    if len(days) < 2:
        raise ValueError("the target needs at least two dates to align a driver")
    steps = sorted((b - a).days for a, b in zip(days, days[1:]))
    step = steps[len(steps) // 2] or 1
    edges = [d.toordinal() for d in days] + [days[-1].toordinal() + step]
    pts = sorted((date.fromisoformat(str(d)[:10]).toordinal(), float(v)) for d, v in rows)
    xs = [p[0] for p in pts]
    means: list[float | None] = []
    for lo, hi in zip(edges, edges[1:]):
        a, b = bisect.bisect_left(xs, lo), bisect.bisect_left(xs, hi)
        vals = [pts[k][1] for k in range(a, b)]
        means.append(sum(vals) / len(vals) if vals else None)
    first = next((k for k, v in enumerate(means) if v is not None), None)
    if first is not None:                        # a gap inside the driver carries its last value, never one from later
        last = None
        for k in range(first, len(means)):
            if means[k] is None:
                means[k] = last
            last = means[k]
    return [None] * lag + means[:len(means) - lag] if lag else means


def _pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 8 or len(b) != n:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    sa = sum((x - ma) ** 2 for x in a) ** 0.5
    sb = sum((y - mb) ** 2 for y in b) ** 0.5
    if sa == 0 or sb == 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def change_corr(target: list[float], driver: list[float]) -> float | None:
    """Pearson correlation of period-on-period changes of the target and the (already lagged) driver, or None."""
    r = _pearson([b - a for a, b in zip(target, target[1:])], [b - a for a, b in zip(driver, driver[1:])])
    return None if r is None else round(r, 3)


def change_corr_test(target: list[float], driver: list[float], n_perm: int = 4999, seed: int = 0) -> dict | None:
    """The change correlation with a two-sided p-value from circular shifts of the driver's changes (seeded), or None.

    For a series too short for the control lab (Vietnam's 27 quarters, round 20261129-232627): what can be measured is
    whether the lagged driver's changes move with the target's, and how often a shifted copy does as well. Shifting keeps the
    driver's own autocorrelation (an iid shuffle destroyed it and understated the p-value, Mission 11 audit). It is a
    lead-lag association on few points, not a forecast gain."""
    from prophet_agent.forecast.discovery import circular_shift_test
    dt = [b - a for a, b in zip(target, target[1:])]
    dd = [b - a for a, b in zip(driver, driver[1:])]
    return circular_shift_test(dt, dd, n_perm=n_perm, seed=seed)


def describe(c: dict[str, Any]) -> str:
    return f"{c['label']} [{c['id']}]"
