"""Search the Australian Bureau of Statistics' own catalogue: its datasets, then the series inside one.

Motivation vs Logic
Motivation: a mission asked for Sydney house prices (2026-12-22) searched the DBnomics mirror fourteen times. The mirror has no
Sydney series, so the lead fell back to a national index that stopped in 2021, while the ABS publishes the Sydney median each
quarter. Its catalogue was never searched, because nothing in Prophet could.
Logic: one request lists every ABS dataset with its description (about 1,200), kept for a week. A query is matched on the words
of the name and the description, a rarer word counting for more, and a dataset the ABS has ceased is marked and listed last.
Inside a dataset, the latest observation of every series is read with its labels, so each series is shown in words, with its
latest period and the exact download_open_data call. The model decides which publisher to search and which series fits.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import time
from collections import Counter

from prophet_agent.opendata import fetch

BASE = "https://data.api.abs.gov.au/rest"
FLOWS_URL = f"{BASE}/dataflow/ABS?format=json-structure-2.0.0"
KEEP_S = 7 * 24 * 3600
FLOWS_BYTES = 16 * 1024 * 1024
SERIES_BYTES = 64 * 1024 * 1024     # building approvals (112,000 series) was 37 MB on 2026-12-22
_FLOWS: list[dict] | None = None
_SERIES: dict[str, list[dict]] = {}


def _cache_file():
    from prophet_agent.research.search import cache_root
    return cache_root() / "abs_catalogue.json"


def flows() -> list[dict]:
    """Every ABS dataset: id, version, name, description, and whether the ABS has ceased it."""
    global _FLOWS
    if _FLOWS is not None:
        return _FLOWS
    path = _cache_file()
    try:
        if time.time() - path.stat().st_mtime < KEEP_S:
            _FLOWS = json.loads(path.read_text(encoding="utf-8"))
            return _FLOWS
    except (OSError, ValueError):
        pass
    data = json.loads(fetch.download(FLOWS_URL, max_bytes=FLOWS_BYTES, timeout_s=60)["bytes"].decode("utf-8"))
    found = []
    for flow in (data.get("data") or {}).get("dataflows") or []:
        text = " ".join(str(flow.get("description") or "").split())
        found.append({"id": flow["id"], "version": flow["version"], "name": str(flow.get("name") or flow["id"]),
                      "description": text[:400], "ceased": text.upper().startswith("CEASED")})
    _FLOWS = found
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(found), encoding="utf-8")
    except OSError:
        pass
    return found


def _words(text: str) -> list[str]:
    """Lower-case words, a plural read as its singular, so 'house prices' meets 'house price'."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z0-9]+", text.lower())]


def _ranked(query: str, items: list, text) -> list:
    """The items sharing words with the query, best first. A word's weight falls with the number of items that use it."""
    bags = [set(_words(text(item))) for item in items]
    seen = Counter(word for bag in bags for word in bag)
    wanted = set(_words(query))
    scored = []
    for k, bag in enumerate(bags):
        score = sum(math.log(1 + len(items) / seen[word]) for word in wanted & bag)
        if score:
            scored.append((-score / math.sqrt(1 + 0.02 * len(bag)), k))
    return [items[k] for _score, k in sorted(scored)]


def datasets(query: str, limit: int) -> list[dict]:
    ranked = _ranked(query, flows(), lambda f: f"{f['name']} {f['name']} {f['description']}")
    ranked.sort(key=lambda f: f["ceased"])          # stable: the order by relevance holds inside each half
    return [{"provider": "ABS", "dataset": f["id"], "name": f["name"][:160], "about": f["description"][:240],
             **({"ceased": True} if f["ceased"] else {}),
             "next": {"tool": "search_open_data", "args": {"query": query, "dataset": f"ABS/{f['id']}"}}}
            for f in ranked[:limit]]


def flow(code: str) -> dict | None:
    return next((f for f in flows() if f["id"].upper() == code.upper()), None)


def _read_series(found: dict) -> list[dict]:
    ref = f"ABS,{found['id']},{found['version']}"
    if ref in _SERIES:
        return _SERIES[ref]
    url = f"{BASE}/data/{ref}/all?lastNObservations=1&format=csvfilewithlabels"
    body = fetch.download(url, max_bytes=SERIES_BYTES, timeout_s=60)["bytes"].decode("utf-8-sig")
    reader = csv.reader(io.StringIO(body))
    header = next(reader)
    period = header.index("TIME_PERIOD")
    value = header.index("OBS_VALUE")
    unit = header.index("Unit of Measure") if "Unit of Measure" in header else None
    first = header.index("ACTION") + 1              # the dimensions follow, each as a code column and a label column
    codes = range(first, period, 2)
    rows = []
    for row in reader:
        if len(row) < len(header):
            continue
        rows.append({"key": ".".join(row[i] for i in codes), "name": " - ".join(row[i + 1] for i in codes),
                     "latest_period": row[period], "latest_value": row[value],
                     **({"unit": row[unit]} if unit is not None and row[unit] else {})})
    _SERIES[ref] = rows
    return rows


def series(code: str, query: str, limit: int) -> list[dict] | None:
    """The series of one ABS dataset that match the query, or None when the ABS lists no such dataset."""
    found = flow(code)
    if found is None:
        return None
    rows = _read_series(found)
    ranked = _ranked(query, rows, lambda r: r["name"]) or rows
    newest = max((r["latest_period"] for r in ranked), default="")
    ranked.sort(key=lambda r: r["latest_period"][:4] < newest[:4])      # a series the ABS stopped years ago goes last
    return [{"series": r["key"], "name": r["name"][:240], "latest_period": r["latest_period"],
             "latest_value": r["latest_value"], **({"unit": r["unit"]} if "unit" in r else {}),
             "download": {"tool": "download_open_data", "args": {"source": "abs_sdmx", "params": {
                 "flow": f"ABS,{found['id']},{found['version']}", "key": r["key"]}}}} for r in ranked[:limit]]
