"""Search the open-data catalogues for a series whose source and codes are not known.

Motivation vs Logic
Motivation: in the VN Unemployment notebook (2026-11-27) the planner guessed series codes it had never seen (two FRED ids, an
OECD dataflow for a non-member), was refused or answered 404 each time, and spent 28 steps before stopping. Codes are looked
up, not guessed: a principal analyst opens the catalogue first.
Logic: DBnomics indexes the catalogues of 80+ providers (IMF, ILO, OECD, Eurostat, World Bank, central banks, national
statistics offices) behind one keyless search. With a query alone, the datasets matching it are listed; with a dataset as
well, the series inside it matching the query are listed, each with the exact download_open_data call that fetches it. An
ILO dataset also names the ILOSTAT dataflow, since ILOSTAT itself is fresher than the mirror. Every request goes through
fetch.download (host and size rules), and nothing found here is a figure: it is where figures can be fetched from.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote, urlencode

from prophet_agent.opendata import abs_catalogue, fetch

API = "https://api.db.nomics.world/v22"
DATASET_REF = re.compile(r"([A-Za-z0-9_-]{1,40})/([A-Za-z0-9_.:@+-]{1,160})")
MAX_QUERY = 200
MAX_LIMIT = 25
_CACHE: dict[str, dict] = {}


def _get(url: str) -> dict:
    if url in _CACHE:
        return _CACHE[url]
    fetched = fetch.download(url, max_bytes=4 * 1024 * 1024, timeout_s=30)
    data = json.loads(fetched["bytes"].decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("the catalogue answered with something other than a JSON object")
    _CACHE[url] = data
    return data


def _datasets(query: str, limit: int) -> list[dict]:
    data = _get(f"{API}/search?{urlencode({'q': query, 'limit': limit}, quote_via=quote)}")
    found = []
    for doc in ((data.get("results") or {}).get("docs") or [])[:limit]:
        provider, code = doc.get("provider_code"), doc.get("code")
        if not provider or not code:
            continue
        item = {"provider": provider, "dataset": code, "name": str(doc.get("name", ""))[:160],
                "series_count": doc.get("nb_series"),
                "next": {"tool": "search_open_data", "args": {"query": query, "dataset": f"{provider}/{code}"}}}
        if provider == "ILO":
            item["direct"] = {"source": "ilostat_sdmx", "dataflow": f"DF_{code}",
                              "note": "ILOSTAT itself is fresher than the mirror; its key is country.frequency.measure.sex.age"}
        found.append(item)
    return found


def _frequency(doc: dict) -> str | None:
    freq = doc.get("@frequency")
    if freq:
        return str(freq)
    dims = doc.get("dimensions") or {}
    for name in ("FREQ", "freq", "frequency"):
        if dims.get(name):
            return str(dims[name])
    return None


AGE_TOTAL = "AGE_YTHADULT_YGE15"
FREQ_WORDS = {"monthly": "M", "month": "M", "quarterly": "Q", "quarter": "Q", "annual": "A", "yearly": "A", "year": "A"}


def ilostat_call(dataset: str, series: str) -> dict | None:
    """The ilostat_sdmx download for an ILO series in DBnomics' code order (ref_area.source.classif1.sex.frequency), or None.
    Round 20 (VNUNEMP, 2026-11-27): the mirror's copy stopped at 2023 while ILOSTAT had 2024; the planner took the mirror."""
    parts = series.split(".")
    pieces = dataset.split("_")
    if len(parts) != 5 or len(pieces) < 3 or parts[4] not in ("A", "Q", "M"):
        return None
    ref, _source, classif, sex, freq = parts
    if classif.startswith("AGE_") and classif.endswith("_TOTAL"):
        # ILOSTAT's SDMX service names the all-ages total only as 15+ (a band total answers 404); the mirror's band
        # totals equal it (Viet Nam 2023-Q1 to Q3: 1.545, 1.579, 1.674 in both, checked 2026-11-27).
        classif = AGE_TOTAL
    measure = "_".join(pieces[:2] + pieces[-1:])
    return {"tool": "download_open_data", "args": {"source": "ilostat_sdmx", "params": {
        "dataflow": f"DF_{dataset}", "key": f"{ref}.{freq}.{measure}.{sex}.{classif}"}}}


def _rank(doc: dict, query: str) -> tuple:
    """Totals before breakdowns, the frequency the query names first: the series an analyst wants is rarely the first the
    mirror lists (round 20: ten searches before the 15+ total turned up)."""
    code = str(doc.get("series_code", ""))
    want = {f for w, f in FREQ_WORDS.items() if re.search(rf"\b{w}\b", query.lower())}
    freq = code.rsplit(".", 1)[-1] if "." in code else ""
    parts = code.split(".")
    sex_total = int("SEX_T" in parts)
    age_total = int(any(p == AGE_TOTAL or (p.startswith("AGE_") and p.endswith("_TOTAL")) for p in parts))
    return (0 if not want or freq in want else 1, -(sex_total + age_total), -int(AGE_TOTAL in parts))


def _series(provider: str, dataset: str, query: str, limit: int) -> list[dict]:
    url = f"{API}/series/{provider}/{dataset}?{urlencode({'q': _place(query), 'limit': 100, 'observations': 0}, quote_via=quote)}"
    data = _get(url)
    found = []
    docs = [d for d in ((data.get("series") or {}).get("docs") or []) if isinstance(d, dict)]
    for doc in sorted(docs, key=lambda d: _rank(d, query))[:limit]:
        code = doc.get("series_code")
        if not code:
            continue
        found.append({"series": code, "name": str(doc.get("series_name", ""))[:200], "frequency": _frequency(doc),
                      "mirror_indexed_at": doc.get("indexed_at"),
                      "download": {"tool": "download_open_data",
                                   "args": {"source": "dbnomics",
                                            "params": {"provider": provider, "dataset": dataset, "series": code}}}})
        if provider == "ILO" and (direct := ilostat_call(dataset, code)):
            found[-1]["direct_download"] = direct
            found[-1]["note"] = "prefer direct_download: ILOSTAT itself is newer than the mirror"
    return found


MEASURE_WORDS = re.compile(r"\b(unemployment|employment|rate|monthly|quarterly|annual|yearly|seasonally|adjusted|total|sex|"
                           r"labour|labor|force|data|series|percent|age)\b", re.IGNORECASE)


def _place(query: str) -> str:
    """Inside one dataset the series are named by place and breakdown, so the measure's words only narrow the match away
    (round 20: 'Viet Nam monthly unemployment rate seasonally adjusted' matched nothing that 'Viet Nam' matched)."""
    rest = " ".join(MEASURE_WORDS.sub(" ", query).split())
    return rest or query


# Sources that answer a measure directly, ahead of the mirror's catalogue. Live GOLD (round 20261128-063203) found only an
# INSEE series that stopped in 2017, guessed FRED codes that no longer exist and forecast 2017-2018; the World Bank's monthly
# workbook had gold to October 2026 and was never called.
DIRECT: tuple[tuple[re.Pattern[str], dict], ...] = (
    (re.compile(r"\b(gold|silver|platinum|copper|aluminium|aluminum|nickel|zinc|iron ore|crude|brent|wti|oil price|"
                r"natural gas|coal|wheat|maize|corn|soybean|coffee|cocoa|sugar|commodit)", re.I),
     {"source": "world_bank_pink_sheet", "frequency": "M",
      "what": "World Bank Pink Sheet: monthly prices of about 70 commodities in nominal US dollars, 1960 to last month",
      "call": {"tool": "download_open_data", "args": {"source": "world_bank_pink_sheet", "params": {"column": "Gold"}}},
      "read": "params.column names one commodity (for example 'Gold', 'Silver', 'Crude oil, Brent'); the file is then two "
              "columns, date (YYYY-MM) and that price. Without it the file holds about 70 commodities side by side"}),
    # Round 20261129-111603 (AURATE): the only direct hint was the market benchmark, which returns today's target and the
    # implied path, not a history; the planner then took the RBA decision table (A2), 100 irregular dates, as its series.
    (re.compile(r"\b(cash rate|rba|australia(?:'s|n)? (?:official |policy )?interest rate)", re.I),
     {"source": "rba_cash_rate", "frequency": "M",
      "what": "RBA F1.1: the cash rate target, monthly average, August 1990 to last month (series FIRMMCRT), with the "
              "current month added from F1 daily once a decision this month has set it: the history to forecast",
      "call": {"tool": "download_open_data", "args": {"source": "rba_cash_rate", "params": {"table": "f1.1",
                                                                                          "series": "FIRMMCRT"}}}}),
    (re.compile(r"\b(cash rate|rba|bank bill|australia\w* interest rate)", re.I),
     {"source": "market_benchmark", "frequency": "D",
      "what": "RBA F1: the cash rate target by day, its decisions, and the path the bank bill curve implies",
      "call": {"tool": "market_benchmark", "args": {"kind": "au_cash_rate"}}}),
    # Console run 2026-12-10 (FreeRouter): "Australian unemployment rate" ranked CSO EB014 first, an Irish census table of
    # Australian nationals living in Ireland that ends in 2016; the planner downloaded it as the Australian series.
    (re.compile(r"\b(?:australia\w*|aus)\b.*\b(?:unemploy\w*|jobless\w*|labour force|labor force)|"
                r"\b(?:unemploy\w*|jobless\w*)\b.*\baustralia\w*", re.I),
     {"source": "abs_sdmx", "frequency": "M",
      "what": "ABS Labour Force: Australia's monthly unemployment rate, per cent, seasonally adjusted, February 1978 to the "
              "latest release",
      "call": {"tool": "download_open_data", "args": {"source": "abs_sdmx", "params": {"flow": "ABS,LF,1.0.0",
                                                                                         "key": "M13.3.1599.20.AUS.M"}}}}),
    (re.compile(r"\b(top[- ]?(?:5|10|ten|five) weight|index concentration|concentration of the s&p|s&p 500 (?:top|largest|weights?|constituents|holdings)|"
                r"magnificent seven weight|mega[- ]cap weight)", re.I),
     {"source": "spy_holdings", "frequency": "D",
      "what": "the SPDR S&P 500 ETF's daily holdings: every constituent's weight in per cent, largest first",
      "call": {"tool": "download_open_data", "args": {"source": "spy_holdings"}},
      "read": "the first 10 rows' Weight added is the top-10 weight, the first 5 the top-5; the file has no date, so cite the "
              "download's fetch date"}),
    (re.compile(r"\b(vix|volatility index|gvz|implied volatility)", re.I),
     {"source": "market_benchmark", "frequency": "D",
      "what": "options-implied volatility (VIX for the S&P 500, GVZ for gold) and the implied range around a level",
      "call": {"tool": "market_benchmark", "args": {"kind": "vix", "level": "<last close>"}}}),
)


def direct_sources(query: str) -> list[dict]:
    out = []
    for rx, hint in DIRECT:
        m = rx.search(query or "")
        if not m:
            continue
        hint = json.loads(json.dumps(hint))
        params = hint["call"]["args"].get("params")
        if isinstance(params, dict) and "column" in params:
            column = _COMMODITY_COLUMN.get(m.group(1).lower())
            if column:
                params["column"] = column
            else:                             # "commodity" names no one column
                params.pop("column")
        out.append(hint)
    return out


# The Pink Sheet's own column names for the words the direct pattern matches.
_COMMODITY_COLUMN = {"gold": "Gold", "silver": "Silver", "platinum": "Platinum", "copper": "Copper", "aluminium": "Aluminum",
                     "aluminum": "Aluminum", "nickel": "Nickel", "zinc": "Zinc", "iron ore": "Iron ore", "crude": "Crude oil, average",
                     "brent": "Crude oil, Brent", "wti": "Crude oil, WTI", "oil price": "Crude oil, average",
                     "natural gas": "Natural gas, US", "coal": "Coal, Australian", "wheat": "Wheat, US HRW", "maize": "Maize",
                     "corn": "Maize", "soybean": "Soybeans", "coffee": "Coffee, Arabica", "cocoa": "Cocoa", "sugar": "Sugar, world"}


def _of_provider(provider: str, query: str, limit: int) -> list[dict]:
    """One provider's datasets for the query. When its catalogue matches none of the words, the datasets it publishes are listed,
    those sharing the most words first, so the next call can pick one; an unknown provider falls back to the open search.

    Motivation (mission HOUSING, 2026-12-22): naming the RBA as the provider was refused six times, while another message
    told the agent to search with provider WB."""
    found = [d for d in _datasets(f"{provider} {query}"[:MAX_QUERY], MAX_LIMIT) if d["provider"].upper() == provider][:limit]
    if found:
        return found
    try:
        docs = ((_get(f"{API}/datasets/{quote(provider, safe='')}?limit=500").get("datasets") or {}).get("docs") or [])
    except Exception:                                    # noqa: BLE001 - not a provider of the mirror: search them all
        return _datasets(query, limit)
    words = set(re.findall(r"[a-z0-9]{2,}", query.lower()))
    docs.sort(key=lambda d: -len(words & set(re.findall(r"[a-z0-9]{2,}", f"{d.get('code')} {d.get('name')}".lower()))))
    return [{"provider": provider, "dataset": d.get("code"), "name": str(d.get("name", ""))[:160], "series_count": d.get("nb_series"),
             "next": {"tool": "search_open_data", "args": {"query": query, "dataset": f"{provider}/{d.get('code')}"}}}
            for d in docs[:limit] if d.get("code")]


PUBLISHERS = ("ABS",)          # publishers whose own catalogue is searched, not the mirror's copy of it


def search(query: Any, dataset: Any = None, limit: Any = 10, provider: Any = None) -> dict:
    """Datasets matching the query, or, with dataset as PROVIDER/DATASET, the series inside it that match the query."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be text naming the measure and the place, for example 'Viet Nam unemployment rate'")
    query = query.strip()[:MAX_QUERY]
    if isinstance(limit, bool) or not isinstance(limit, int):
        limit = 10
    limit = max(1, min(MAX_LIMIT, limit))
    provider = provider.strip().upper() if isinstance(provider, str) and provider.strip() else None
    if dataset is None and provider in PUBLISHERS:
        found = abs_catalogue.datasets(query, limit)
        return {"query": query, "provider": "ABS", "datasets": found,
                "note": ("pick a dataset and call search_open_data again with dataset set to it: the series inside are listed "
                         "with their latest period" if found else "no ABS dataset uses these words; try the measure alone")}
    if dataset is None:
        direct = direct_sources(query)
        try:
            found = _datasets(query, limit) if provider is None else _of_provider(provider, query, limit)
        except Exception:
            if not direct:
                raise
            found = []
        out: dict = {"query": query, "datasets": found}
        if direct:
            out["direct"] = direct
        if direct:
            out["note"] = ("direct holds a source that answers this measure itself: call it first. "
                           + ("Otherwise pick a dataset and call search_open_data again with dataset set to its provider/dataset"
                              if found else "The mirror's catalogue matched nothing."))
        elif not found:
            out["note"] = ("no dataset matched; for Australia set provider to ABS to search the statistics bureau's own catalogue; "
                           "otherwise use fewer words (the measure and the country's UN name, such as 'Viet Nam' "
                           "or 'Korea, Republic of'), or the measure alone")
        else:
            out["note"] = "pick a dataset and call search_open_data again with dataset set to its provider/dataset"
        if provider is not None and found and found[0]["provider"].upper() != provider:
            out["note"] = f"{provider} is not a provider code of this catalogue, so every provider was searched. " + out["note"]
        return out
    match = DATASET_REF.fullmatch(dataset) if isinstance(dataset, str) else None
    if not match:
        raise ValueError("dataset must be PROVIDER/DATASET as listed by a search, for example ILO/UNE_DEAP_SEX_AGE_RT")
    provider, code = match.groups()
    if provider.upper() == "ABS" and (own := abs_catalogue.series(code, query, limit)) is not None:
        return {"query": query, "dataset": f"ABS/{code}", "series": own,
                "note": "each series carries its latest period and the exact download call; the words are the ABS's own labels"}
    found = _series(provider, code, query, limit)
    out = {"query": query, "dataset": f"{provider}/{code}", "series": found}
    out["note"] = ("each series carries the exact download call; the frequency is in the code or the name (A annual, Q "
                   "quarterly, M monthly)" if found else
                   "no series matched; use the country's name alone as the query, or check the dataset")
    return out
