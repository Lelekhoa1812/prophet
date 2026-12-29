"""The mission report's content: a document model written by code from a finished mission's stored results.

Motivation vs Logic
Motivation: the old report.docx and report.pdf held a title, a one-line note and one chart, written inside the forecast
tool before the agent had answered. A report people decide with needs the answer and everything behind it: the key
judgements first, the forecast with its range, the scenarios, how well the method did on the series' own past, what was
tested and dropped, where every figure came from, and what the reader should not lean on.
Logic: every section is built from the ledger (the composed answer, the forecast pack, the scenario run, the backtest, the
driver scan, the benchmarks and the sources the tools read), never from a fresh model call, so the document states only
what the mission stored. Missing results leave their section out; nothing is filled in. The model goes to
``document.render`` inside the sandbox.

Benchmarks for the outline (docs/prophet/REPORT_DOCUMENT_MISSION.md): central bank outlook chapters (key judgements before
the numbers, conditioning assumptions, a dated cut-off, central case kept apart from risks and scenarios, a forecast
table), IMF WEO (risk balance, scenario boxes, statistical appendix) and sell-side notes (page-one summary, key risks).
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable

MAX_TABLE_ROWS = 24      # forecast rows shown in the body; the workbook holds every step
MAX_SOURCES = 60
MAX_LOG_ROWS = 80


# -- Markdown answer to blocks --------------------------------------------------------------------------------------------

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
_ORDERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_BOLD_LINE = re.compile(r"^\*\*([^*]{2,120})\*\*:?\s*$")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def observed_when(lo: dict) -> str:
    """When the last value was observed, in words: a day, or the period it belongs to when that period is not over."""
    day = lo.get("date", "–")
    return f"in the period ending {day} (not over yet)" if lo.get("period_unfinished") else f"on {day}"


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def markdown_blocks(text: str, base_level: int = 2) -> list[dict]:
    """The answer's Markdown as document blocks. Headings are shifted under ``base_level``; a line that is only bold
    text is a sub-heading; pipe tables become tables (with the separator row dropped); quotes become a note callout."""
    blocks: list[dict] = []
    para: list[str] = []
    lines = str(text or "").replace("\r\n", "\n").split("\n")

    def flush():
        if para:
            blocks.append({"type": "para", "text": " ".join(s.strip() for s in para)})
            para.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush()
            i += 1
            continue
        if s.startswith("```"):
            flush()
            j = i + 1
            code = []
            while j < len(lines) and not lines[j].strip().startswith("```"):
                code.append(lines[j])
                j += 1
            if code:
                blocks.append({"type": "para", "style": "small", "text": "`" + " ".join(c.strip() for c in code)[:1500] + "`"})
            i = j + 1
            continue
        m = _HEADING.match(s)
        if m:
            flush()
            lvl = min(3, base_level + max(0, len(m.group(1)) - 2) if len(m.group(1)) > 1 else base_level)
            blocks.append({"type": "heading", "level": lvl, "text": m.group(2).strip().strip("*")})
            i += 1
            continue
        m = _BOLD_LINE.match(s)
        if m:
            flush()
            blocks.append({"type": "heading", "level": min(3, base_level + 1), "text": m.group(1).strip()})
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and _SEP.match(lines[i + 1].strip()):
            flush()
            head = _cells(s)
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append(_cells(lines[j]))
                j += 1
            blocks.append({"type": "table", "columns": head, "rows": rows})
            i = j
            continue
        if s.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append({"type": "callout", "kind": "note", "text": " ".join(q for q in quote if q)})
            continue
        mb, mo = _BULLET.match(line), _ORDERED.match(line)
        if mb or mo:
            flush()
            ordered = bool(mo) and not mb
            items = []
            while i < len(lines):
                cur = lines[i]
                b2, o2 = _BULLET.match(cur), _ORDERED.match(cur)
                if b2 or o2:
                    items.append((b2 or o2).group(1).strip())
                elif cur.strip() and items and cur.startswith(("  ", "\t")):
                    items[-1] += " " + cur.strip()
                else:
                    break
                i += 1
            blocks.append({"type": "bullets", "ordered": ordered, "items": items})
            continue
        para.append(s)
        i += 1
    flush()
    return blocks


def _paragraphs(text: str) -> list[str]:
    """Blank-line paragraphs, except that a fenced code block is one paragraph whatever blank lines it holds. Audit 2026-12-20:
    a blank line inside a code block split it, and a long line of code after that blank line was read as the answer's headline."""
    out: list[str] = []
    cur: list[str] = []
    fenced = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
        if not fenced and not line.strip():
            if cur:
                out.append("\n".join(cur))
                cur = []
            continue
        cur.append(line)
    if cur:
        out.append("\n".join(cur))
    return out


def split_headline(answer: str) -> tuple[str, str]:
    """The answer's headline (its first paragraph of real prose: not a heading, table, list or an italic note about a
    table) and the rest, with the headline taken out."""
    text = str(answer or "").strip()
    parts = _paragraphs(text)
    for k, part in enumerate(parts):
        s = part.strip()
        if not s or s.startswith(("#", "|", "- ", "* ", "+ ", ">", "```")) or re.match(r"^\d+[.)]\s", s):
            continue
        if re.fullmatch(r"[_*][^_*].*[_*]", s) or _BOLD_LINE.match(s) or len(s) < 60 or s.rstrip().endswith(":"):
            continue                                   # an italic note, a bold label or a fragment is not a headline
        return s, "\n\n".join(parts[:k] + parts[k + 1:])
    return "", text


# -- reading the ledger ---------------------------------------------------------------------------------------------------

def _walk(history: Iterable[Any]) -> Iterable[dict]:
    """Every tool step, the sub-agents' included."""
    for h in history or []:
        if not isinstance(h, dict):
            continue
        if h.get("kind") == "tool":
            yield h
        if h.get("kind") == "subagent" and isinstance(h.get("evidence"), list):
            yield from (e for e in _walk(h["evidence"]) if not e.get("seeded"))


def _last(history: list[dict], tool: str) -> dict | None:
    hits = [h for h in history if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == tool
            and isinstance(h.get("result"), dict) and "error" not in h]
    return hits[-1] if hits else None


def fmt(v: Any, digits: int | None = None) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        a = abs(v)
        if digits is None:
            digits = 0 if a >= 1000 else 1 if a >= 100 else 2 if a >= 1 else 3
        if v != 0 and float(f"{v:.{digits}f}") == 0:
            # A non-zero value must not print as zero (0.0004 is not 0.000): two significant figures instead.
            digits = 1 - math.floor(math.log10(a))
            if digits > 12:
                return f"{v:.1e}"
        return f"{v:,.{digits}f}"
    return str(v)


def _pct(v: Any) -> str:
    return "–" if not isinstance(v, (int, float)) else f"{100 * v:.0f}%"


def sources(history: list[dict]) -> list[dict]:
    """Every outside address the tools read or published from, once, with what it was used for."""
    seen: dict[str, dict] = {}

    def add(url: Any, label: str, tool: str) -> None:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")) or len(seen) >= MAX_SOURCES:
            return
        u = url.strip().rstrip(".,)")
        if u not in seen:
            seen[u] = {"url": u, "label": _cut(label, 140), "tool": tool}

    def scan(obj: Any, tool: str, label: str, depth: int = 0) -> None:
        if depth > 5:
            return
        if isinstance(obj, dict):
            lab = str(obj.get("title") or obj.get("label") or obj.get("name") or obj.get("vintage") or label)
            for key in ("source_url", "url", "evidence_url"):
                add(obj.get(key), lab, tool)
            for key in ("source_urls", "urls"):
                for u in obj.get(key) or []:
                    add(u, lab, tool)
            for v in obj.values():
                if isinstance(v, (dict, list)):
                    scan(v, tool, lab, depth + 1)
        elif isinstance(obj, list):
            for v in obj[:200]:
                scan(v, tool, label, depth + 1)

    for h in _walk(history):
        tool = str(h.get("tool") or "")
        if tool in ("web_fetch",) and isinstance(h.get("args"), dict):
            add(h["args"].get("url"), "page read", tool)
        scan(h.get("result"), tool, tool.replace("_", " "))
    return list(seen.values())


def evidence_log(history: list[dict]) -> list[list[str]]:
    rows = []
    for k, h in enumerate(history or [], start=1):
        if not isinstance(h, dict):
            continue
        kind = h.get("kind")
        if kind == "tool":
            ok = "error" not in h and not h.get("rejected")
            what = _args_summary(h.get("tool"), h.get("args"))
            rows.append([str(k), str(h.get("tool")), what, "ok" if ok else "failed" if "error" in h else "refused"])
        elif kind == "subagent":
            rows.append([str(k), f"sub-agent {h.get('agent_id', '')}", _cut(str(h.get("task") or ""), 110), str(h.get("status"))])
        if len(rows) >= MAX_LOG_ROWS:
            break
    return rows


def _args_summary(tool: Any, args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    for key in ("query", "url", "source", "series", "kind", "country", "name", "goal", "task"):
        v = args.get(key)
        if isinstance(v, str) and v.strip():
            return _cut(v.strip(), 110)
        if isinstance(v, dict):
            inner = v.get("name") or v.get("series") or v.get("file")
            if inner:
                return _cut(str(inner), 110)
    if tool == "sandbox_python":
        code = str(args.get("code") or "").strip().splitlines()
        return _cut(code[0].lstrip("# ") if code else "", 110)
    return _cut(", ".join(sorted(args)), 110)


# -- sections -------------------------------------------------------------------------------------------------------------

def _forecast_rows(table: dict | None, scen: dict | None) -> tuple[list[str], list[list[str]], str]:
    rows = (table or {}).get("rows") or []
    if not rows:
        return [], [], ""
    scen_by = {r.get("date"): r for r in (scen or {}).get("table") or [] if isinstance(r, dict)}
    n = len(rows)
    if n <= MAX_TABLE_ROWS:
        pick = list(range(n))
    else:
        step = math.ceil(n / (MAX_TABLE_ROWS - 1))
        pick = sorted(set(list(range(0, n, step)) + [n - 1]))
    cols = ["Step", "Date", "Centre", "Low (P10)", "High (P90)"]
    if scen_by:
        cols += ["Weighted centre", "Weighted P10", "Weighted P90"]
    out = []
    for i in pick:
        r = rows[i]
        line = [str(r.get("step", i + 1)), str(r.get("date") or "–"), fmt(r.get("point")), fmt(r.get("q10")), fmt(r.get("q90"))]
        if scen_by:
            s = scen_by.get(r.get("date")) or {}
            line += [fmt(s.get("median")), fmt(s.get("q10")), fmt(s.get("q90"))]
        out.append(line)
    note = "" if n <= MAX_TABLE_ROWS else f"{len(pick)} of {n} steps shown, evenly spaced, with the last step; forecast.xlsx holds every step."
    return cols, out, note


def _image(run_id: str | None, name: str, images: dict, sandbox_root: Any) -> str | None:
    """Registers a chart a tool wrote, to be copied into the report's run. Returns the path the renderer reads."""
    if not run_id:
        return None
    from pathlib import Path
    src = Path(sandbox_root) / str(run_id) / "out" / name
    if not src.is_file():
        return None
    key = f"img/{run_id[:8]}_{name}"
    images[key] = src
    return key


def _series_stamp(hist_label: str, what: str) -> str:
    """The source line of a table or figure computed from this run's series: the series' own label, never a bare 'measured'."""
    if "synthetic" in hist_label.lower():
        return f"Source: synthetic replay ({hist_label}), computed by this run ({what})."
    if hist_label == "source not recorded":
        return f"Source: measured, computed by this run ({what}) from a series whose source is not recorded."
    return f"Source: measured, computed by this run ({what}) from {hist_label}."


def build_model(goal: str, result: dict, history: list[dict], *, today: str, mission_id: str, sandbox_root: Any,
                title: str | None = None) -> tuple[dict, dict]:
    """(document model, {sandbox path: source file}) for one finished mission."""
    images: dict = {}
    answer = str(result.get("answer") or "")
    status = str(result.get("status") or "")
    pack = _last(history, "forecast_report")
    scen = _last(history, "scenario_forecast")
    bt = _last(history, "backtest_series")
    scan = _last(history, "driver_scan")
    mkt = _last(history, "market_benchmark")
    outlook = _last(history, "official_outlook")
    cal = _last(history, "event_calendar")
    pm = _last(history, "prediction_markets")
    rec = _last(history, "recession_probability")
    downloads = [h for h in _walk(history) if h.get("tool") in ("download_open_data", "download_web_data")
                 and isinstance(h.get("result"), dict) and "error" not in h]
    pr = (pack or {}).get("result") or {}
    fc = pr.get("forecast") or {}
    window = pr.get("window") or {}
    sr = (scen or {}).get("result") or {}
    trust = result.get("trust") or {}

    head_title = (title or _title_of(goal, pr))
    if not title and window.get("last") and "outlook" not in head_title.lower():
        head_title = f"{head_title}: outlook to {str(window['last'])[:4]}"
    subtitle_bits = []
    if window.get("first") and window.get("last"):
        subtitle_bits.append(f"Forecast {window['first']} to {window['last']} ({window.get('steps')} steps)")
    subtitle_bits.append(f"Prepared {today}")
    status_text = {"met": "Answer verified against the stored analysis",
                   "partial": "Partial: parts of the question are open (see Limitations)"}.get(status, status or "unknown")
    meta = {"title": head_title, "subtitle": " · ".join(subtitle_bits), "kicker": "Prophet forecast report",
            "header_title": head_title, "as_of_label": f"Data to {_last_obs_date(fc, downloads) or today}",
            "footer": f"Prophet · mission {mission_id[:8]}", "reference": f"mission {mission_id}"}

    facts = [["Question", _cut(goal.strip(), 600)]]
    if downloads:
        d0 = downloads[0]["result"]
        facts.append(["Data", f"{d0.get('name') or d0.get('source')}: {d0.get('row_count', '–')} rows"
                      + (f", source {d0.get('source')}" if d0.get("source") else "")])
    lo = fc.get("last_observed")
    if isinstance(lo, dict) and lo.get("value") is not None:
        facts.append(["Last observation", f"{fmt(lo.get('value'))} {observed_when(lo)}"])
    if window:
        facts.append(["Forecast window", f"{window.get('first')} to {window.get('last')}, {window.get('steps')} steps"])
    facts.append(["Status", status_text])
    pack_in = _pack_input(pr.get("run_id"), sandbox_root)
    hist_label = str(pack_in.get("history_label") or "source not recorded")
    if "synthetic" in hist_label.lower():
        basis = (f"Series source: {hist_label}. Figures computed from that series are synthetic replay, "
                 "not observed results.")
    elif hist_label == "source not recorded":
        basis = ("Series source: source not recorded. Source claim: a figure a named publisher states, "
                 "with its address.")
    else:
        basis = (f"Series source: {hist_label}. Measured: computed by this run from that series. "
                 "Source claim: a figure a named publisher states, with its address.")
    facts.append(["Basis of figures", basis])
    facts.append(["Prepared by", f"Prophet forecasting agent, {today}"])
    cover = {"facts": facts, "notice": "Forecasts are uncertain. The range is the main guide: read the centre line with "
             "its 10 to 90 band, the scenarios and the accuracy check in section 4 before acting on a single number."}

    blocks: list[dict] = []
    headline, rest = split_headline(answer)
    season = _last(history, "simulate_season")
    sres = (season or {}).get("result") or {}
    table = _league_rows(sres, sandbox_root) if sres else []

    # 1 Executive summary --------------------------------------------------------------------------------------------
    blocks.append({"type": "heading", "level": 1, "text": "Executive summary"})
    if table:
        blocks.append({"type": "para", "style": "lead", "text": _season_headline(sres, table)})
        if headline:
            blocks.append({"type": "para", "text": headline})
    elif headline:
        blocks.append({"type": "para", "style": "lead", "text": headline})
    kpis = _season_kpis(sres, table) if table else _kpis(fc, pr, sr, trust, bt)
    if kpis:
        blocks.append({"type": "kpis", "items": kpis})
    judgements = (_season_judgements(sres, table) if table else []) + _judgements(pr, sr, trust, bt, scan, mkt)
    if judgements:
        blocks.append({"type": "callout", "kind": "key", "title": "Key judgements", "items": judgements})
    trust_line = _trust_line(trust, bt, pr)
    if trust_line:
        blocks.append({"type": "callout", "kind": "warn" if "no more accurate" in trust_line or "worse" in trust_line
                       else "good", "title": "How far to trust the centre line", "text": trust_line})

    # 2 Forecast -----------------------------------------------------------------------------------------------------
    pack_in = _pack_input(pr.get("run_id"), sandbox_root)
    scen_out = _run_json(sr.get("run_id"), "out/scenario_forecast.json", sandbox_root)
    fan = _fan_spec(pack_in)
    scen_fan = _scen_spec(pack_in, scen_out)
    chart = (None if scen_fan else _image(sr.get("run_id"), "scenario_forecast.png", images, sandbox_root)) if sr else None
    base_chart = (None if fan else _image(pr.get("run_id"), "forecast.png", images, sandbox_root)) if pr else None
    if fan:
        base_chart = "chart"
    cols, rows, note = _forecast_rows(pr.get("table"), sr)
    if base_chart or rows:
        blocks.append({"type": "heading", "level": 1, "text": "The forecast", "new_page": True})
        blocks.append({"type": "para", "text": _forecast_intro(fc, pr, window)})
        if base_chart:
            caption = ("History and forecast: centre line with the "
                       "10 to 90 range (outer band) and the 30 to 70 range (inner band) where given.")
            if pack_in.get("history_note"):
                caption = caption + " " + str(pack_in["history_note"])
            source = "Source: " + str(pack_in.get("history_label") or "measured, this run (forecast_report)")
            blocks.append({"type": "figure", **({"chart": fan} if fan else {"path": base_chart}),
                           "caption": caption,
                           "alt": "Line chart of the series history followed by the forecast centre line and shaded ranges.",
                           "source": source + ". Data as cited in section 6."})
        if rows:
            blocks.append({"type": "table", "caption": "Forecast path by step", "columns": cols, "rows": rows,
                           "source": _series_stamp(hist_label, "forecast_report") + " " + note})

    league = [(_image(sres.get("run_id"), name, images, sandbox_root), cap) for name, cap in (
        ("league_forecast.png", "Expected final standing of each club: median (dot), 10 to 90 range (bar) and today (tick), "
                                "with the chance of each outcome."),
        ("league_paths.png", "Points path of the contenders: played (solid), simulated median (dashed), 10 to 90 range."))]
    league = [(path, cap) for path, cap in league if path]
    if league:
        blocks.append({"type": "heading", "level": 1, "text": "The season simulation", "new_page": True})
        blocks.append({"type": "para", "text": "The remaining fixtures were simulated many times from each club's measured "
                       "strength; each club's final total is shown as a range, not a single number."})
        for path, cap in league:
            blocks.append({"type": "figure", "path": path, "caption": cap, "alt": cap,
                           "source": "Source: measured, this run (simulate_season)."})
    if table:
        cols = ["Pos", "Club", "Today", "Median", "10 to 90"] + [c for c in ("Title", "Top places", "Relegation")
                                                                if any(r.get(c) not in (None, "") for r in table)]
        rows = [[str(r["pos"]), r["team"], fmt(r["today"], 0), fmt(r["median"], 0), f"{fmt(r['p10'], 0)} – {fmt(r['p90'], 0)}"]
                + [_pct(r.get(c)) for c in cols[5:]] for r in table]
        blocks.append({"type": "table", "caption": f"Simulated final table ({sres.get('metric', 'points')})",
                       "columns": cols, "rows": rows,
                       "source": "Source: measured, simulate_season; league_forecast.csv holds the same rows."})
        bt_s = sres.get("backtest") if isinstance(sres.get("backtest"), dict) else {}
        if bt_s.get("models"):
            mrows = [[name.replace("_", " "), fmt(m.get("rps"), 3), fmt(m.get("brier"), 3)]
                     for name, m in sorted(bt_s["models"].items(), key=lambda kv: kv[1].get("rps", 9)) if isinstance(m, dict)]
            blocks.append({"type": "table", "caption": f"Match model check on {bt_s.get('n_test', '–')} held-out matches "
                           "(lower is better)", "columns": ["Model", "RPS", "Brier"], "rows": mrows,
                           "source": "Source: measured, simulate_season backtest."})

    # 3 Scenarios ----------------------------------------------------------------------------------------------------
    if sr.get("scenarios"):
        blocks.append({"type": "heading", "level": 1, "text": "Scenarios and risks"})
        blocks.append({"type": "para", "text": _scenario_intro(sr)})
        srows = [[s.get("name", ""), _pct(s.get("probability")), str(s.get("probability_source") or "–"),
                  (f"held: stated {fmt(s.get('stated_last_shift'))}, centre not moved" if s.get("gated")
                   else fmt(s.get("last_shift"))), _cut(str(s.get("evidence") or s.get("why") or ""), 220)]
                 for s in sr["scenarios"] if isinstance(s, dict)]
        if isinstance(sr.get("base_case_probability"), (int, float)):
            srows.insert(0, ["Base case (no shift)", _pct(sr["base_case_probability"]), "remainder", "0", "The unadjusted forecast."])
        blocks.append({"type": "table", "caption": "Scenarios, weights and evidence",
                       "columns": ["Scenario", "Weight", "Weight source", "Shift at end", "Evidence"], "rows": srows, "source": "Source: scenario_forecast, this run. A judgement "
                       "weight is the agent's, from the evidence named; a model weight comes from the tool cited."})
        if chart or scen_fan:
            blocks.append({"type": "figure", **({"chart": scen_fan} if scen_fan else {"path": chart}),
                           "caption": "Scenario-weighted forecast against the "
                           "unadjusted one.", "alt": "Chart comparing the scenario-weighted forecast with the base forecast.",
                           "source": _series_stamp(hist_label, "scenario_forecast")})
        end, base = sr.get("end") or {}, sr.get("base_end") or {}
        if end and base:
            blocks.append({"type": "table", "caption": "End of horizon: unadjusted and scenario-weighted",
                           "columns": ["Forecast", "Date", "Centre", "Low (P10)", "High (P90)"],
                           "rows": [["Unadjusted", str(end.get("date", "–")), fmt(base.get("point")), fmt(base.get("q10")),
                                     fmt(base.get("q90"))],
                                    ["Scenario-weighted", str(end.get("date", "–")), fmt(end.get("median")),
                                     fmt(end.get("q10")), fmt(end.get("q90"))]],
                           "source": _series_stamp(hist_label, "scenario_forecast end of horizon")})

    # 4 Accuracy -----------------------------------------------------------------------------------------------------
    br = (bt or {}).get("result") or {}
    if br.get("models"):
        blocks.append({"type": "heading", "level": 1, "text": "Accuracy on the series' own past"})
        blocks.append({"type": "para", "text": _accuracy_intro(br)})
        mrows = []
        for name, m in sorted(br["models"].items(), key=lambda kv: (kv[1].get("mase") if isinstance(kv[1], dict)
                                                                     and isinstance(kv[1].get("mase"), (int, float)) else 1e9)):
            if not isinstance(m, dict):
                continue
            mrows.append([name.replace("_", " "), fmt(m.get("mase")), fmt(m.get("wape"), 3),
                          fmt(m.get("volume_bias_pct"), 1), str(m.get("wins_vs_best_baseline", "–"))])
        blocks.append({"type": "table", "caption": "Backtest by method (lower MASE is better)",
                       "columns": ["Method", "MASE", "WAPE", "Bias %", f"Wins of {br.get('wins_out_of', br.get('origins', '–'))}"],
                       "rows": mrows, "source": _series_stamp(hist_label, "backtest_series over rolling origins")})
        iv = br.get("timesfm_vs_best_baseline_interval") or {}
        facts_rows = [["Origins scored", str(br.get("origins", "–"))], ["Horizon", str(br.get("horizon", "–"))],
                      ["Best simple rule", str(br.get("best_baseline", "–"))],
                      ["TimesFM against that rule", f"{fmt(br.get('timesfm_vs_best_baseline_pct'), 1)}% "
                       + (f"(90% interval {fmt(iv['interval_pct'][0], 1)}% to {fmt(iv['interval_pct'][1], 1)}%)"
                          if isinstance(iv.get("interval_pct"), list) and len(iv["interval_pct"]) == 2 else "")],
                      ["Verdict", str(br.get("verdict", "–")).replace("_", " ")],
                      ["10 to 90 range coverage", _pct(br.get("timesfm_range_coverage_80")) + " (target 80%)"]]
        blocks.append({"type": "table", "caption": "Accuracy facts", "columns": ["Measure", "Value"], "rows": facts_rows, "align": ["l", "l"], "source": _series_stamp(hist_label, "backtest_series")})
        if br.get("origins_note"):
            blocks.append({"type": "callout", "kind": "note", "text": str(br["origins_note"])})

    # 5 Analysis (the agent's composed answer) ----------------------------------------------------------------------
    body = markdown_blocks(rest, base_level=2)
    if body:
        blocks.append({"type": "heading", "level": 1, "text": "Analysis and findings", "new_page": True})
        blocks.append({"type": "para", "text": "This section is the agent's verified answer, as checked against the "
                       "stored analysis; tables in it are numbered with the rest of the report."})
        blocks += body

    # 6 Drivers and benchmarks --------------------------------------------------------------------------------------
    drv = _driver_rows(scan)
    bench = _benchmark_blocks(mkt, outlook, pm, rec, cal)
    from prophet_agent.artifacts.fundamentals import impact_map_blocks
    from prophet_agent.runtime.impact_map import impact_map_for
    impact = impact_map_for(history, goal)
    if drv or bench or not impact.get("empty"):
        blocks.append({"type": "heading", "level": 1, "text": "Drivers, benchmarks and calendar"})
        if drv:
            blocks.append({"type": "heading", "level": 2, "text": "Drivers tested"})
            blocks.append({"type": "para", "text": "Each candidate driver was added to the forecaster as a covariate and "
                           "scored against the forecaster alone on the same rolling origins. A driver is kept only with "
                           "evidence of gain after correcting for the number tested."})
            blocks.append({"type": "table", "caption": "Driver scan results",
                           "columns": ["Family", "Series", "Decision", "Direction", "Evidence"], "rows": drv, "source": "Source: measured, driver_scan."})
        blocks += bench
        if not impact.get("empty"):
            blocks += impact_map_blocks(impact)

    # 7 Data and sources --------------------------------------------------------------------------------------------
    srcs = sources(history)
    if downloads or srcs:
        blocks.append({"type": "heading", "level": 1, "text": "Data and sources", "new_page": True})
        if downloads:
            drows = [[str(r.get("name") or "–"), str(r.get("source") or "–"), fmt(r.get("row_count")),
                      ", ".join(str(c) for c in (r.get("columns") or [])[:6])]
                     for r in (d["result"] for d in downloads)]
            blocks.append({"type": "table", "caption": "Datasets downloaded by this run",
                           "columns": ["File", "Source", "Rows", "Columns"], "rows": drows[:30], "source": "Source: download tools, this run."})
        if srcs:
            blocks.append({"type": "table", "caption": "Addresses read or cited",
                           "columns": ["#", "Publisher", "What was read", "Address"],
                           "rows": [[f"S{k}", _publisher(s["url"]), _read_as(s), f"[{_short_url(s['url'])}]({s['url']})"]
                                    for k, s in enumerate(srcs, start=1)], "align": ["l", "l", "l"],
                           "source": "Every address a tool fetched or a publisher's figure came from, in the order first read."})

    # 8 Method, assumptions and limitations -------------------------------------------------------------------------
    blocks.append({"type": "heading", "level": 1, "text": "Method, assumptions and limitations"})
    blocks += _method_blocks(pr, br, history)
    lim = _limits(result)
    blocks.append({"type": "heading", "level": 2, "text": "Limitations"})
    blocks.append({"type": "bullets", "items": lim})

    # Appendix: evidence log ----------------------------------------------------------------------------------------
    log = evidence_log(history)
    if log:
        blocks.append({"type": "heading", "level": 1, "text": "Appendix: evidence log", "numbered": False, "new_page": True})
        blocks.append({"type": "para", "text": "Every step the lead agent took, in order. Sub-agents appear as one row; "
                       "their own steps are in the mission's activity record."})
        blocks.append({"type": "table", "caption": "Steps of this mission", "columns": ["Step", "Tool", "What", "Outcome"],
                       "rows": log, "align": ["r", "l", "l", "l"],
                       "source": f"Source: the mission ledger, mission {mission_id}."})
    return {"meta": meta, "cover": cover, "blocks": blocks}, images


# -- helpers for the sections --------------------------------------------------------------------------------------------

def _league_rows(sres: dict, sandbox_root: Any) -> list[dict]:
    """Every club's simulated row from the simulation's own table file."""
    import csv
    from pathlib import Path
    f = Path(sandbox_root) / str(sres.get("run_id") or "_") / "out" / "league_forecast.csv"
    if not f.is_file():
        return []
    out = []
    try:
        with f.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                num = lambda k: float(r[k]) if r.get(k) not in (None, "") else None
                out.append({"pos": int(float(r.get("position_by_expected") or 0)), "team": r.get("team", ""),
                            "today": num("today"), "median": num("median"), "p10": num("p10"), "p90": num("p90"),
                            **{k: num(k) for k in ("Title", "Top places", "Relegation") if k in r}})
    except (OSError, ValueError, KeyError):
        return []
    return out[:40]


def _season_headline(sres: dict, table: list[dict]) -> str:
    top = max(table, key=lambda r: r.get("Title") or 0)
    second = sorted(table, key=lambda r: -(r.get("Title") or 0))[1] if len(table) > 1 else None
    bits = [f"The simulation makes **{top['team']}** favourite, with a **{_pct(top.get('Title'))}** chance of the title "
            f"and a median of {fmt(top['median'], 0)} {sres.get('metric', 'points')} (8 in 10 between {fmt(top['p10'], 0)} "
            f"and {fmt(top['p90'], 0)})."]
    if second and second.get("Title"):
        bits.append(f"{second['team']} is next at {_pct(second['Title'])}.")
    rel = sorted((r for r in table if r.get("Relegation") is not None), key=lambda r: -(r["Relegation"] or 0))[:3]
    if rel and rel[0]["Relegation"]:
        bits.append("Most likely to go down: " + ", ".join(f"{r['team']} ({_pct(r['Relegation'])})" for r in rel) + ".")
    return " ".join(bits)


def _season_kpis(sres: dict, table: list[dict]) -> list[dict]:
    top = max(table, key=lambda r: r.get("Title") or 0)
    items = [{"label": "Favourite", "value": top["team"], "sub": f"title chance {_pct(top.get('Title'))}"},
             {"label": "Favourite's points", "value": fmt(top["median"], 0), "sub": f"8 in 10: {fmt(top['p10'], 0)} – {fmt(top['p90'], 0)}"}]
    rel = [r for r in table if r.get("Relegation")]
    if rel:
        r0 = max(rel, key=lambda r: r["Relegation"])
        items.append({"label": "Most likely relegated", "value": r0["team"], "sub": f"chance {_pct(r0['Relegation'])}"})
    items.append({"label": "Clubs simulated", "value": str(len(table)), "sub": f"measure: {sres.get('metric', 'points')}"})
    return items[:4]


def _season_judgements(sres: dict, table: list[dict]) -> list[str]:
    out = []
    contenders = [r for r in sorted(table, key=lambda r: -(r.get("Title") or 0)) if (r.get("Title") or 0) >= 0.02][:4]
    if contenders:
        out.append("Title chances: " + ", ".join(f"**{r['team']}** {_pct(r['Title'])}" for r in contenders) + ".")
    gaps = (sres.get("market_outright") or {}).get("gaps") or []
    big = sorted((g for g in gaps if isinstance(g, dict) and isinstance(g.get("gap"), (int, float))), key=lambda g: -abs(g["gap"]))[:2]
    for g in big:
        out.append(f"The model and the betting market disagree on {g.get('team')} ({str(g.get('chance', '')).replace('_', ' ')}): "
                   f"model {_pct(g.get('model'))}, market {_pct(g.get('market'))}.")
    bt_s = sres.get("backtest") if isinstance(sres.get("backtest"), dict) else {}
    better = [c[0] for c in bt_s.get("comparisons") or [] if isinstance(c, list) and len(c) == 2 and c[1] == "model_better"]
    if bt_s.get("comparisons"):
        out.append(f"On {bt_s.get('n_test', 'held-out')} past matches the match model beat "
                   + (", ".join(b.split(" vs ")[1].split(" (")[0].replace("_", " ") for b in better[:3]) if better
                      else "no simple benchmark clearly") + " on ranked probability score.")
    return out


def _run_json(run_id: Any, rel: str, sandbox_root: Any) -> dict:
    if not run_id:
        return {}
    import json
    from pathlib import Path
    f = Path(sandbox_root) / str(run_id) / rel
    try:
        d = json.loads(f.read_text(encoding="utf-8")) if f.is_file() and f.stat().st_size < 20_000_000 else {}
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _pack_input(run_id: Any, sandbox_root: Any) -> dict:
    """The forecast pack's own input (history, dates, quantiles, unit, method note), kept in its run folder."""
    return _run_json(run_id, "data/input.json", sandbox_root)


def _window_of(pack: dict) -> int:
    h = len(pack.get("point") or [])
    return min(len(pack.get("history") or []), max(3 * h, 60))


def _fan_spec(pack: dict) -> dict | None:
    if not pack.get("history") or not pack.get("point"):
        return None
    n = len(pack["history"])
    keep = _window_of(pack)
    spec = {"history": pack["history"][-keep:], "q50": pack["point"], "q10": pack.get("q10"), "q90": pack.get("q90"),
            "q30": pack.get("q30"), "q70": pack.get("q70"), "unit": pack.get("unit") or "",
            "history_label": pack.get("history_label") or "source not recorded"}
    if pack.get("history_note"):
        spec["history_note"] = pack["history_note"]
    if pack.get("dates") and pack.get("future_dates") and len(pack["dates"]) == n:
        spec.update(dates=pack["dates"][-keep:], future_dates=pack["future_dates"])
    if keep < n:
        spec["shown_note"] = f"Showing the last {keep} of {n} observations."
    return spec


def _scen_spec(pack: dict, scen: dict) -> dict | None:
    if not scen.get("point") or not pack.get("history") or len(scen["point"]) != len(pack.get("point") or []):
        return None
    base = _fan_spec(pack) or {}
    spec = {**base, "q50": scen["point"], "q10": scen.get("q10"), "q90": scen.get("q90"), "q30": None, "q70": None,
            "centre_label": "Scenario-weighted centre", "overlays": [{"name": "Unadjusted centre", "values": pack["point"]}]}
    return spec


def _title_of(goal: str, pr: dict) -> str:
    """A short title: the pack's own title when it names something, else the goal's first clause, cut at a word."""
    t = str(pr.get("title") or "").strip()
    if t and t.lower() not in ("forecast", "dated", "report", "forecast report"):
        return _cut(t, 90)
    g = re.split(r"(?<=[.?!])\s", goal.strip(), maxsplit=1)[0]
    g = re.sub(r"^(please\s+)?(find|research|forecast|estimate|predict|tell me)\s+", "", g, flags=re.I).strip().rstrip(".")
    g = re.split(r",\s|\s(?:and|then)\s(?:forecast|search|cite|check|compare|say|research)\b", g, maxsplit=1)[0]
    g = re.sub(r"\s*\([^)]*\)", "", g).strip()
    g = re.sub(r"\s+from\s+(?:public|official|open|reliable)\s+\w+$", "", g, flags=re.I).strip()
    return _cut(g[:1].upper() + g[1:], 90) if g else "Forecast report"


def _cut(text: str, n: int) -> str:
    text = " ".join(text.split())
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _last_obs_date(fc: dict, downloads: list[dict]) -> str | None:
    lo = fc.get("last_observed")
    if isinstance(lo, dict) and lo.get("date"):
        return str(lo["date"])
    return None


def _publisher(url: str) -> str:
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    host = re.sub(r"^(www\d?|m|en)\.", "", host)
    return host[:40]


_TOOL_WORDS = {"web research": "search result", "web fetch": "page", "page read": "page", "download open data": "dataset",
               "download web data": "dataset", "official outlook": "official projection", "market benchmark": "market data",
               "driver scan": "driver series", "prediction markets": "market odds"}


def _read_as(src: dict) -> str:
    label = str(src.get("label") or "").strip()
    generic = label.lower() in _TOOL_WORDS or label.lower() == str(src.get("tool", "")).replace("_", " ")
    if label and not generic:
        return _cut(label, 90)
    return _TOOL_WORDS.get(str(src.get("tool", "")).replace("_", " "), str(src.get("tool", "")).replace("_", " "))


def _short_url(url: str) -> str:
    u = re.sub(r"^https?://(www\.)?", "", url)
    return u if len(u) <= 70 else u[:67] + "..."


def _end(pr: dict) -> dict:
    rows = (pr.get("table") or {}).get("rows") or []
    return rows[-1] if rows else {}


def _kpis(fc: dict, pr: dict, sr: dict, trust: dict, bt: dict | None) -> list[dict]:
    items = []
    lo = fc.get("last_observed")
    if isinstance(lo, dict) and lo.get("value") is not None:
        items.append({"label": "Last observed", "value": fmt(lo["value"]),
                      "sub": observed_when(lo) if lo.get("period_unfinished") else str(lo.get("date") or "")})
    rows = (pr.get("table") or {}).get("rows") or []
    if rows:
        items.append({"label": "Next step", "value": fmt(rows[0].get("point")),
                      "sub": f"{rows[0].get('date', '')}, range {fmt(rows[0].get('q10'))} to {fmt(rows[0].get('q90'))}"})
    end = sr.get("end") or {}
    if end:
        items.append({"label": "End of horizon", "value": fmt(end.get("median")),
                      "sub": f"{end.get('date', '')}, scenario-weighted"})
        items.append({"label": "10 to 90 range at end", "value": f"{fmt(end.get('q10'))} – {fmt(end.get('q90'))}",
                      "sub": "scenario-weighted"})
    elif rows:
        e = rows[-1]
        items.append({"label": "End of horizon", "value": fmt(e.get("point")), "sub": str(e.get("date") or "")})
        items.append({"label": "10 to 90 range at end", "value": f"{fmt(e.get('q10'))} – {fmt(e.get('q90'))}", "sub": "unadjusted"})
    return items[:4]


def _judgements(pr: dict, sr: dict, trust: dict, bt: dict | None, scan: dict | None, mkt: dict | None) -> list[str]:
    out = []
    end, rows = sr.get("end") or {}, (pr.get("table") or {}).get("rows") or []
    if end:
        out.append(f"By {end.get('date')} the scenario-weighted centre is **{fmt(end.get('median'))}**, with an 8 in 10 "
                   f"range of {fmt(end.get('q10'))} to {fmt(end.get('q90'))}.")
    elif rows:
        e = rows[-1]
        out.append(f"By {e.get('date')} the centre is **{fmt(e.get('point'))}**, with an 8 in 10 range of "
                   f"{fmt(e.get('q10'))} to {fmt(e.get('q90'))}.")
    rv = pr.get("range_vs_centre_pct") or {}
    last = rv.get("last_step") or {}
    if isinstance(last.get("above_pct"), (int, float)) and isinstance(last.get("below_pct"), (int, float)):
        out.append(f"The range widens to {fmt(last['below_pct'], 0)}% below and +{fmt(last['above_pct'], 0)}% above the "
                   "centre at the last step: uncertainty grows with the horizon.")
    if sr.get("scenarios"):
        top = max((s for s in sr["scenarios"] if isinstance(s, dict)), key=lambda s: s.get("probability") or 0, default=None)
        if top:
            out.append(f"The heaviest scenario is **{top.get('name')}** ({_pct(top.get('probability'))}, "
                       f"{top.get('probability_source') or 'judgement'}).")
    sr2 = (scan or {}).get("result") or {}
    fam = sr2.get("family") or {}
    if isinstance(fam.get("tested"), int):
        out.append(f"{fam['tested']} candidate drivers were tested and {fam.get('adopted', 0)} adopted; "
                   + ("none improved the forecast on held-out origins." if not fam.get("adopted") else
                      "the adopted ones are listed in section 6."))
    mr = (mkt or {}).get("result") or {}
    if isinstance(mr.get("implied_forwards"), list) and mr["implied_forwards"]:
        f0 = mr["implied_forwards"][-1]
        out.append(f"Market pricing ({mr.get('as_of', '')}) implies {fmt(f0.get('rate'))} for months {f0.get('months')} "
                   "ahead, a conditioning check on the near-term path.")
    return out[:6]


def _trust_line(trust: dict, bt: dict | None, pr: dict) -> str:
    br = (bt or {}).get("result") or {}
    verdict = trust.get("verdict") or br.get("verdict")
    gain = trust.get("gain_pct", br.get("timesfm_vs_best_baseline_pct"))
    base = trust.get("best_baseline") or br.get("best_baseline")
    cov = trust.get("backtest_coverage", br.get("timesfm_range_coverage_80"))
    if verdict is None and gain is None:
        return ""
    parts = []
    if verdict == "no_clear_difference" or (isinstance(gain, (int, float)) and abs(gain) < 15):
        parts.append(f"On this series' own past the forecaster is no more accurate than the simple rule ({base}): "
                     f"a difference of {fmt(gain, 1)}%, inside the noise of {br.get('origins', trust.get('origins', '–'))} "
                     "scored windows. Read the centre line as one plausible path and lean on the range.")
    elif isinstance(gain, (int, float)) and gain >= 15:
        parts.append(f"On this series' own past the forecaster beat the best simple rule ({base}) by {fmt(gain, 1)}%.")
    else:
        parts.append(f"On this series' own past the forecaster was worse than the simple rule ({base}) by {fmt(gain, 1)}%.")
    if isinstance(cov, (int, float)):
        parts.append(f"The 10 to 90 range held the outcome {_pct(cov)} of the time against a target of 80%"
                     + ("; it was too narrow." if cov < 0.72 else "; it was too wide." if cov > 0.88 else "."))
    return " ".join(parts)


def _forecast_intro(fc: dict, pr: dict, window: dict) -> str:
    cen = (fc.get("centre") or {}) if isinstance(fc.get("centre"), dict) else {}
    method = cen.get("method") or cen.get("name") or pr.get("combination", {}).get("method") if isinstance(pr.get("combination"), dict) else None
    lo = fc.get("last_observed") if isinstance(fc.get("last_observed"), dict) else {}
    bits = []
    if lo:
        bits.append(f"The series last stood at {fmt(lo.get('value'))} {observed_when(lo)}.")
    if window:
        bits.append(f"The forecast runs {window.get('steps')} steps, from {window.get('first')} to {window.get('last')}.")
    bits.append("The centre line is the median path; the shaded band holds 8 in 10 outcomes if the future behaves like the "
                "tested past. Figure 1 shows the recent history beside the forecast and Table 1 lists the path.")
    if method and isinstance(method, str):
        bits.append(f"Centre: {_cut(method, 300)}.")
    return " ".join(bits)


def _scenario_intro(sr: dict) -> str:
    n = len([s for s in sr.get("scenarios") or [] if isinstance(s, dict)])
    return (f"{n} scenario{'s' if n != 1 else ''} shift the unadjusted forecast by stated amounts, each with a weight and "
            "the evidence behind it. The weighted mixture is the delivered range; the base case carries the remaining "
            "weight. The central case and the scenarios are kept apart so a reader can see what moves the range.")


def _accuracy_intro(br: dict) -> str:
    return ("Each method was fitted on the data up to a past date and scored on what happened next, over rolling origins. "
            "MASE scales the error by the series' own typical step, so 1.0 means an error as large as a typical change; "
            "the 10 to 90 range should hold about 80% of outcomes. " + _sentences(br.get("reading"), 700))


def _sentences(text: Any, limit: int) -> str:
    """Whole sentences of ``text`` up to ``limit`` characters; never a cut word."""
    out = ""
    for sent in re.split(r"(?<=[.!?])\s+", str(text or "").strip()):
        if not sent or len(out) + len(sent) + 1 > limit:
            break
        out = (out + " " + sent).strip()
    return out


def _driver_rows(scan: dict | None) -> list[list[str]]:
    sr = (scan or {}).get("result") or {}
    rows = []
    for d in sr.get("scored") or []:
        if not isinstance(d, dict):
            continue
        url = d.get("url") or ""
        rows.append([str(d.get("family") or "–").replace("_", " "), str(d.get("id") or "–"), str(d.get("decision") or "–"),
                     str(d.get("direction") or "–"), f"[{_short_url(url)}]({url})" if url else "–"])
    for d in sr.get("not_scored") or []:
        rows.append(["–", str(d).split(":")[0], "not scored", "–", str(d).split(":", 1)[-1].strip()[:120]])
    return rows[:40]


def _benchmark_blocks(mkt, outlook, pm, rec, cal) -> list[dict]:
    out: list[dict] = []
    mr = (mkt or {}).get("result") or {}
    if mr.get("implied_forwards"):
        out.append({"type": "heading", "level": 2, "text": "Market pricing"})
        rows = [[str(f.get("months")), fmt(f.get("rate")), fmt(f.get("vs_target_bp"), 0)] for f in mr["implied_forwards"]
                if isinstance(f, dict)]
        out.append({"type": "table", "caption": f"Market-implied path ({mr.get('as_of', '')})",
                    "columns": ["Months ahead", "Implied rate", "Against target (bp)"], "rows": rows,
                    "source": f"Source claim: {mr.get('label', 'market')} from [{_short_url(mr.get('source_url', ''))}]"
                              f"({mr.get('source_url', '')}). {_cut(str(mr.get('method') or ''), 300)}"})
        if mr.get("recent_decisions"):
            rows = [[str(r.get("date")), fmt(r.get("from")), fmt(r.get("to"))] for r in mr["recent_decisions"][-8:]
                    if isinstance(r, dict)]
            out.append({"type": "table", "caption": "Recent policy decisions", "columns": ["Date", "From", "To"],
                        "rows": rows, "source": "Source claim: as published in the cited table."})
    orr = (outlook or {}).get("result") or {}
    if orr.get("indicators"):
        out.append({"type": "heading", "level": 2, "text": "Official projections"})
        years = sorted({p.get("year") for ind in orr["indicators"] for p in ind.get("projection") or [] if isinstance(p, dict)})[:7]
        rows = []
        for ind in orr["indicators"]:
            vals = {p.get("year"): p.get("value") for p in ind.get("projection") or [] if isinstance(p, dict)}
            rows.append([str(ind.get("indicator"))] + [fmt(vals.get(y), 1) for y in years])
        out.append({"type": "table", "caption": f"{orr.get('vintage', 'Official outlook')}, {orr.get('country', '')}",
                    "columns": ["Indicator"] + [str(y) for y in years], "rows": rows,
                    "source": f"Source claim: {orr.get('label', 'official projection')}. {_cut(str(orr.get('note') or ''), 240)}"})
    pr = (pm or {}).get("result") or {}
    if pr.get("events"):
        out.append({"type": "heading", "level": 2, "text": "Prediction markets"})
        rows = [[_cut(str(e.get("title")), 80), str(e.get("ends", "–")), "; ".join(str(m) for m in (e.get("markets") or [])[:3]),
                 fmt(e.get("volume"), 0)] for e in pr["events"][:8] if isinstance(e, dict)]
        out.append({"type": "table", "caption": f"Market odds ({pr.get('as_of', '')})",
                    "columns": ["Event", "Ends", "Leading outcomes", "Volume"], "rows": rows, "source": "Source claim: prediction market prices as read; thin markets marked."})
    rr = (rec or {}).get("result") or {}
    if rr.get("event"):
        out.append({"type": "callout", "kind": "note", "title": "Recession probability",
                    "text": f"Event: {rr.get('event')}. " + _cut("; ".join(f"{k}: {v}" for k, v in rr.items()
                                                                           if k in ("NFCI", "T10Y3M")), 600)})
    cr = (cal or {}).get("result") or {}
    if cr.get("ahead"):
        out.append({"type": "heading", "level": 2, "text": "Scheduled events ahead"})
        out.append({"type": "bullets", "items": [str(a) for a in cr["ahead"][:12]]})
    return out


def _method_blocks(pr: dict, br: dict, history: list[dict]) -> list[dict]:
    out: list[dict] = []
    items = []
    comb = pr.get("combination") if isinstance(pr.get("combination"), dict) else {}
    band = comb.get("band") if isinstance(comb.get("band"), dict) else {}
    cal = band.get("calibration") if isinstance(band.get("calibration"), dict) else {}
    fc = pr.get("forecast") or {}
    cfg = fc.get("config") if isinstance(fc.get("config"), dict) else {}
    if cfg:
        items.append("Forecaster settings: " + ", ".join(f"{k} {v}" for k, v in list(cfg.items())[:8]) + ".")
    if comb.get("method"):
        items.append(f"Combination: {_cut(str(comb['method']), 400)}.")
    if cal:
        items.append(f"Band calibration on past windows: {_pct(cal.get('below_p10'))} of outcomes fell below the 10th "
                     f"percentile and {_pct(cal.get('above_p90'))} above the 90th (10% each when calibrated); "
                     f"{_pct(cal.get('above_median'))} fell above the median.")
    if br.get("combination", {}).get("method") if isinstance(br.get("combination"), dict) else False:
        items.append(f"Backtest weights: {br['combination']['method']}.")
    if br.get("mase_scale"):
        items.append(f"Error scale: {br['mase_scale']}.")
    subs = [h for h in history if isinstance(h, dict) and h.get("kind") == "subagent"]
    if subs:
        items.append(f"{len(subs)} sub-agent{'s' if len(subs) != 1 else ''} researched parts of the question; their "
                     "reports were checked against their own tool results before use.")
    items.append("Every figure in the answer was matched to a stored tool output; figures no tool printed were removed "
                 "or listed under Limitations.")
    out.append({"type": "heading", "level": 2, "text": "How the forecast was made"})
    out.append({"type": "bullets", "items": items})
    out.append({"type": "heading", "level": 2, "text": "Assumptions"})
    out.append({"type": "bullets", "items": [
        "The future behaves like the tested past unless a scenario says otherwise: the range is conditional on that.",
        "Published figures are taken as published on the date read; later revisions are not reflected.",
        "Scenario weights marked judgement are the agent's reading of the cited evidence, not measured probabilities."]})
    return out


def _limits(result: dict) -> list[str]:
    out = []
    if result.get("status") != "met":
        out.append(f"The mission ended {result.get('status')}: {_cut(str(result.get('reason') or 'see the answer'), 300)}")
    if result.get("unverified"):
        out.append("Figures no tool output supports: " + ", ".join(str(x) for x in result["unverified"][:20]) + ".")
    removed = result.get("outside_removed")
    if removed:
        out.append(f"{len(removed)} outside statement{'s' if len(removed) != 1 else ''} whose figures no page held "
                   "were removed from the answer before this report was written.")
    if result.get("pending_tools"):
        out.append("Selected tools that did not run: " + ", ".join(result["pending_tools"]) + ".")
    out.append("A forecast is a statement about likelihoods, not a promise; outcomes outside the 10 to 90 range are "
               "expected about one time in five.")
    return out
