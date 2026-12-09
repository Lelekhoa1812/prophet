"""official_series: series that official bodies publish only as release pages and workbooks, assembled and saved with dates.

Motivation vs Logic
Motivation (Mission 10, M10-4): VNUNEMP missions forecast from an ILOSTAT series that ends in 2024-Q4, because the statistics
office's quarterly rate is spread over release pages and workbooks that no generic download reads. The forecast then started
21 months before the run date.
Logic: each named series has a builder in opendata (vn_unemployment_quarterly: opendata.vn_labour). The values, each with the
address it came from, are saved as a dated series in a sandbox run (prophet_lib.save_series), so the forecast, backtest and
driver tools read it as source = {run_id, file, name}. Figures are as published; nothing is interpolated here.
"""
from __future__ import annotations

import time

import json
from collections.abc import Callable
from typing import Any

from prophet_agent.opendata import market
from prophet_agent.opendata import sp500_long
from prophet_agent.opendata import vn_labour
from prophet_agent.runtime.runner import Tool
from prophet_agent.sandbox.runner import run_python

SERIES = {"vn_unemployment_quarterly": "Vietnam, unemployment rate of the working-age labour force, quarterly, per cent "
                                       "(statistics office releases)",
          "sp500_monthly_long": "S&P 500 composite price, monthly average of daily closes, from 1871 (Shiller's monthly data "
                                "spliced with FRED SP500)"}
OUT = "out/series_official.json"
SAVE_CODE = '''
import json
import pandas as pd
import prophet_lib as pl

doc = json.load(open("in/official.json", encoding="utf-8"))
s = pd.Series(doc["values"], index=pd.to_datetime(doc["dates"]))
pl.save_series({{doc["name"]: s}}, "{out}", provenance=doc.get("provenance"))
print(json.dumps({{"points": len(s), "from": str(s.index[0].date()), "to": str(s.index[-1].date())}}))
'''


def _fetch(url: str) -> bytes:
    return market._get(url, timeout_s=45.0, resolver=None)[0]


def _save(name: str, dates: list[str], values: list[float], provenance: dict | None = None) -> dict:
    doc = {"name": name, "dates": dates, "values": values, **({"provenance": provenance} if provenance else {})}
    res = run_python(SAVE_CODE.format(out=OUT), timeout_s=60, mem_mb=1024,
                     files={"in/official.json": json.dumps(doc).encode("utf-8")})
    if not res.ok:
        raise ValueError("the series could not be saved: " + (res.stderr.strip()[-300:] or "timed out"))
    return {"run_id": res.run_id, "file": OUT, "name": name}


def _run(args: dict, _key: str, get: Callable[[str], bytes] | None = None,
         save: Callable[..., dict] | None = None) -> dict[str, Any]:
    extra = sorted(set(args) - {"series"})
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: ['series']")
    name = args.get("series")
    if name not in SERIES:
        raise ValueError(f"series must be one of {sorted(SERIES)}")
    fetch = get or _fetch

    def recorded(url: str) -> bytes:
        # Round 20261128-201606 (VNUNEMP): the series saved here carried no provenance, so every series the lead derived from
        # it was refused by backtest_series four times ("a source needs id"). Each page read gets a fetch record, and the
        # saved file names the releases its values came from.
        body = fetch(url)
        try:
            from prophet_agent.opendata.fetch import record_download
            record_download(url, url, body, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        except Exception:      # noqa: BLE001 - a record that cannot be written never fails the read
            pass
        return body
    if name == "sp500_monthly_long":
        return _sp500(name, recorded, save)
    built = vn_labour.quarterly_unemployment(recorded)
    rows = built["series"]
    urls = list(dict.fromkeys(str(r["source"]) for r in reversed(rows) if str(r.get("source", "")).startswith("http")))[:6]
    prov = ({"origin": "retrieved", "source_name": built["source_label"],
             "sources": [{"id": f"S{i}", "url": u} for i, u in enumerate(urls, start=1)]} if urls else None)
    saver = save or _save
    try:
        source = saver(name, [r["date"] for r in rows], [r["value"] for r in rows], prov)
    except TypeError:          # a test double that takes no provenance
        source = saver(name, [r["date"] for r in rows], [r["value"] for r in rows])
    return {"series": name, "label": SERIES[name], "source": source, "grain": "quarterly", "first": built["first"],
            "last": built["last"], "points": built["points"], "gaps": built["gaps"], "values": rows,
            "releases": built["releases"], "failures": built["failures"], "measure": built["measure"],
            "provenance": built["source_label"], "figure_label": "real staging data, as published"}


def _sp500(name: str, fetch: Callable[[str], bytes], save: Callable[..., dict] | None) -> dict[str, Any]:
    built = sp500_long.build(fetch)
    # Audit 2026-12-09 (SPX 895620b4): the month in progress (the mean of 5 closes) was saved, forecast and quoted as "last
    # value 7,346.21 on 2026-12-01", a full observation. The saved series ends at the last complete month; the partial
    # month is reported beside it.
    partial = [r for r in built["series"] if r.get("partial")]
    rows = [r for r in built["series"] if not r.get("partial")]
    prov = {"origin": "retrieved", "source_name": built["source_label"],
            "sources": [{"id": f"S{i}", "url": u} for i, u in enumerate(built["sources"], start=1)]}
    saver = save or _save
    try:
        source = saver(name, [r["date"] for r in rows], [r["value"] for r in rows], prov)
    except TypeError:          # a test double that takes no provenance
        source = saver(name, [r["date"] for r in rows], [r["value"] for r in rows])
    tail = [{"period": r["date"][:7], "value": r["value"], "source": r["source"], **({"partial": r["partial"]}
             if r.get("partial") else {})} for r in rows]
    extra = ({"partial_month": {"period": partial[-1]["date"][:7], "value": partial[-1]["value"],
                                "note": f"{partial[-1]['partial']}; not in the saved series, which ends at the last "
                                        "complete month; not a monthly observation"}} if partial else {})
    return {"series": name, "label": SERIES[name], "source": source, "grain": "monthly", "first": rows[0]["date"],
            "last": rows[-1]["date"], "points": len(rows), "gaps": [], "values": tail, **extra, "splice": built["splice"],
            "failures": built["failures"], "measure": built["measure"], "provenance": built["source_label"],
            "valuation": built.get("valuation"), "figure_label": "real staging data, as published"}


def _valuation_line(v: dict) -> str:
    """The valuation reading in one line, with its month and source, for the valuation family and the answer."""
    parts = [f"CAPE {v.get('cape')} in {v.get('month')} ({v.get('cape_percentile')}th percentile of months since "
             f"{v.get('since')}, median {v.get('cape_median')})"]
    if v.get("tr_cape") is not None:
        parts.append(f"total-return CAPE {v['tr_cape']}")
    if v.get("excess_cape_yield_pct") is not None:
        parts.append(f"excess CAPE yield {v['excess_cape_yield_pct']} %")
    if v.get("gs10_pct") is not None:
        parts.append(f"10-year yield {v['gs10_pct']} %")
    line = "; ".join(parts) + f" (Shiller, {v.get('source')})"
    if v.get("notes"):
        line += "; notes: " + "; ".join(v["notes"][:3])
    if v.get("stale"):
        line += f"; STALE: {v['stale']}"
    return line


def _data_end(vals: list) -> str | None:
    """The newest period and value, stated once. Round 20261129-185831 (VNUNEMP): the view listed the last eight quarters,
    2024-Q4 to 2026-Q3, and the answer gave 2.2178 (2026-Q3's value) as 2025-Q3, said the history ended 2025-09, and was
    refused for the data end; the series itself ran to 2026-Q3."""
    if not vals or not isinstance(vals[-1], dict):
        return None
    r = vals[-1]
    return f"{r.get('period')}: {r.get('value')} (the newest release; the data end to state in the answer)"


def observe(result: dict) -> dict:
    vals = result.get("values", [])
    if (end := _data_end(vals)) is not None:
        return {"data_end": end, **_observe(result, vals)}
    return _observe(result, vals)


def _observe(result: dict, vals: list) -> dict:
    if result.get("series") == "sp500_monthly_long":
        return {"series": result.get("label"), "source": result.get("source"), "grain": "monthly",
                "span": f"{result.get('first')} to {result.get('last')} ({result.get('points')} months)",
                "latest": [f"{r['period']}: {r['value']}" + (f" ({r['partial']})" if r.get("partial") else "")
                           for r in vals[-6:]],
                **({"partial_month": result["partial_month"]} if isinstance(result.get("partial_month"), dict) else {}),
                "splice": result.get("splice"), "measure": result.get("measure"), "provenance": result.get("provenance"),
                "figure_label": result.get("figure_label"), "failures": result.get("failures", [])[:3],
                **({"valuation": _valuation_line(result["valuation"])} if isinstance(result.get("valuation"), dict) else {}),
                "next": ("use this source for backtest_series, calibrate_intervals and forecast_report (monthly, 24 steps "
                         "for two years from the last complete month): its 1,800-odd months give the backtest and the "
                         "interval calibration enough past windows, which FRED's ten years of SP500 do not")}
    tail = [f"{r['period']}: {r['value']}" for r in vals[-8:]]          # oldest first
    return {"series": result.get("label"), "source": result.get("source"), "grain": result.get("grain"),
            "span": f"{result.get('first')} to {result.get('last')} ({result.get('points')} quarters)",
            "gaps": result.get("gaps"), "latest": tail, "measure": result.get("measure"),
            "provenance": result.get("provenance"), "figure_label": result.get("figure_label"),
            "release_addresses": sorted({r["source"] for r in vals[-4:]}), "failures": result.get("failures", [])[:3],
            "next": ("this is the published grain (quarterly) up to the latest release: backtest and forecast source = this "
                     "source in quarters; a monthly path, when asked for, is derived from the quarterly forecast and must be "
                     "labelled as derived, never as published")}


def official_series_tool(get: Callable[[str], bytes] | None = None, save: Callable[..., dict] | None = None) -> Tool:
    return Tool("official_series", lambda args, key: _run(args, key, get, save), idempotent=True,
                doc="official_series: an official series published only as release pages and workbooks, saved with dates",
                title="Official series", activity="Assembling an official series from its releases", observe=observe)


OFFICIAL_SERIES_SPEC = {
    "name": "official_series",
    "title": "Official series",
    "activity": "Assembling an official series from its releases",
    "description": "Assemble an official series that is published only as release pages and workbooks, with every value's "
                   "release address, and save it with its dates as a series file (source = {run_id, file, name}). "
                   "vn_unemployment_quarterly: Vietnam's working-age unemployment rate from the statistics office's quarterly "
                   "labour releases, from 2020-Q1 to the latest quarter. sp500_monthly_long: the S&P 500 monthly from "
                   "1871, Shiller's monthly composite price until FRED's SP500 begins, then FRED's daily closes averaged by "
                   "month (the current month is the mean so far).",
    "args": {"series": f"one of {sorted(SERIES)}"},
}
