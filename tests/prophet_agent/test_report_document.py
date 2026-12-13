"""The mission report (report.docx, report.pdf): content from the ledger, layout rules checked in the files."""
import json
import zipfile

import pytest

from prophet_agent.artifacts import document
from prophet_agent.artifacts.report_content import build_model, markdown_blocks, split_headline

ANSWER = """The cash rate is forecast at **4.81% by end-2026**, with a 10–90% range of **1.56% to 7.53%** in 2031.

**What the data showed**
- Monthly series from the RBA F1.1 table, 436 observations.
- Last observation: **4.83% on 2026-11-30**.

| Driver | Tested? | Result |
|---|---|---|
| Trimmed-mean inflation | yes | no evidence |
| 10-yr bond yield | yes | no evidence |

## Outside context
> Market pricing implies little change at the next meeting.
"""


def _history(tmp_path):
    run = tmp_path / "sbx" / "aaaa1111" / "data"
    run.mkdir(parents=True)
    hist = [4.0 + 0.01 * k for k in range(120)]
    dates = [f"{2017 + k // 12}-{k % 12 + 1:02d}-28" for k in range(120)]
    fut = [f"{2027 + k // 12}-{k % 12 + 1:02d}-28" for k in range(24)]
    pt = [5.2 + 0.01 * k for k in range(24)]
    (run / "input.json").write_text(json.dumps({
        "history": hist, "dates": dates, "future_dates": fut, "point": pt, "q10": [p - 0.4 - 0.03 * k for k, p in enumerate(pt)],
        "q90": [p + 0.4 + 0.03 * k for k, p in enumerate(pt)], "q30": [p - 0.15 for p in pt], "q70": [p + 0.15 for p in pt],
        "unit": "per cent", "title": "Forecast", "note": "TimesFM 3 median with calibrated band."}))
    rows = [{"step": k + 1, "date": fut[k], "point": pt[k], "q10": pt[k] - 0.4, "q90": pt[k] + 0.4} for k in range(24)]
    return [
        {"kind": "tool", "tool": "download_open_data", "args": {"source": "rba_cash_rate"},
         "result": {"name": "rba_cash_rate.csv", "source": "rba_cash_rate", "row_count": 436, "columns": ["date", "FIRMMCRT"],
                    "source_url": "https://www.rba.gov.au/statistics/tables/csv/f1-data.csv"}},
        {"kind": "tool", "tool": "backtest_series", "args": {},
         "result": {"models": {"naive": {"mase": 33.6, "wape": 0.44, "volume_bias_pct": 1.0, "wins_vs_best_baseline": 0},
                               "timesfm": {"mase": 34.0, "wape": 0.45, "volume_bias_pct": -2.0, "wins_vs_best_baseline": 3}},
                    "best_baseline": "naive", "verdict": "no_clear_difference", "origins": 7, "horizon": 24,
                    "timesfm_vs_best_baseline_pct": -1.3, "timesfm_range_coverage_80": 0.645, "wins_out_of": 7,
                    "reading": "Lower MASE is better. Range coverage should sit near 0.8."}},
        {"kind": "tool", "tool": "forecast_report", "args": {"title": "Forecast"},
         "result": {"run_id": "aaaa1111", "table": {"rows": rows}, "window": {"first": fut[0], "last": fut[-1], "steps": 24},
                    "forecast": {"last_observed": {"value": 4.83, "date": "2026-11-30"}},
                    "range_vs_centre_pct": {"last_step": {"above_pct": 15.0, "below_pct": -15.0}}}},
        {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.rba.gov.au/monetary-policy/"}, "result": {"text": "x"}},
    ]


def test_markdown_answer_becomes_structured_blocks():
    head, rest = split_headline(ANSWER)
    assert head.startswith("The cash rate is forecast")
    kinds = [b["type"] for b in markdown_blocks(rest)]
    assert kinds == ["heading", "bullets", "table", "heading", "callout"], kinds
    table = next(b for b in markdown_blocks(rest) if b["type"] == "table")
    assert table["columns"] == ["Driver", "Tested?", "Result"] and len(table["rows"]) == 2


def test_headings_never_skip_a_level_and_are_numbered():
    m = document.number_blocks({"blocks": [{"type": "heading", "level": 1, "text": "A"},
                                           {"type": "heading", "level": 3, "text": "B"},
                                           {"type": "table", "columns": ["x"], "rows": []},
                                           {"type": "heading", "level": 1, "text": "C"}]})
    assert [b.get("number") for b in m["blocks"]] == ["1", "1.1", 1, "2"]
    assert [e["text"] for e in m["toc"]] == ["A", "B", "C"]


def test_columns_fit_the_page_and_never_split_a_word():
    cols = ["Step", "Date", "Centre", "Low (P10)", "High (P90)", "Weighted centre", "Weighted P10", "Weighted P90"]
    rows = [["1", "2026-12-31", "4.87", "4.62", "5.06", "4.81", "4.16", "5.19"]] * 5
    w = document._auto_widths(cols, rows)
    assert abs(sum(w) - document.TEXT_PT) < 0.5
    assert w[1] >= len("2026-12-31") * document.CHAR_PT + document.CELL_PAD_PT - 0.01


def test_prose_is_cut_at_words(tmp_path):
    from prophet_agent.artifacts.report_content import _cut, _title_of
    assert _cut("alpha beta gamma delta", 12) == "alpha beta…"
    assert _title_of("Find Australia's official interest rate (the RBA cash rate) and forecast it over 5 years.", {}) \
        == "Australia's official interest rate"


def test_model_carries_every_section_from_the_ledger(tmp_path):
    hist = _history(tmp_path)
    model, images = build_model("Find Australia's official interest rate and forecast it over the next 2 years.",
                                {"answer": ANSWER, "status": "met"}, hist, today="2026-12-06", mission_id="m" * 32,
                                sandbox_root=tmp_path / "sbx")
    h1 = [b["text"] for b in model["blocks"] if b["type"] == "heading" and b["level"] == 1]
    assert h1[:2] == ["Executive summary", "The forecast"]
    assert "Accuracy on the series' own past" in h1 and "Data and sources" in h1 and "Analysis and findings" in h1
    fig = next(b for b in model["blocks"] if b["type"] == "figure")
    assert fig["chart"]["unit"] == "per cent" and len(fig["chart"]["q50"]) == 24
    srcs = next(b for b in model["blocks"] if b["type"] == "table" and b.get("caption") == "Addresses read or cited")
    assert any("rba.gov.au/monetary-policy" in r[3] and r[1] == "rba.gov.au" for r in srcs["rows"])
    assert model["meta"]["title"].endswith("outlook to 2028")


def test_the_sandbox_builds_both_files_to_the_layout_rules(tmp_path):
    from prophet_agent.artifacts.build import build_report_document
    hist = _history(tmp_path)
    model, images = build_model("Find Australia's official interest rate and forecast it over the next 2 years.",
                                {"answer": ANSWER, "status": "met"}, hist, today="2026-12-06", mission_id="m" * 32,
                                sandbox_root=tmp_path / "sbx")
    built = build_report_document(model, images)
    assert built.ok, built.stderr[-2000:]
    names = {o.path for o in built.outputs}
    assert {"out/report.docx", "out/report.pdf", "out/report_model.json"} <= names
    work = built.workdir
    xml = zipfile.ZipFile(f"{work}/out/report.docx").read("word/document.xml").decode()
    settings = zipfile.ZipFile(f"{work}/out/report.docx").read("word/settings.xml").decode()
    assert 'w:val="both"' in zipfile.ZipFile(f"{work}/out/report.docx").read("word/styles.xml").decode()   # justified
    assert "w:autoHyphenation" in settings and "w:updateFields" in settings
    assert "w:tblHeader" in xml and "w:cantSplit" in xml and "TOC \\o" in xml and "NUMPAGES" in \
        zipfile.ZipFile(f"{work}/out/report.docx").read("word/footer1.xml").decode() + xml
    assert 'descr="' in xml                                                          # figure alt text
    import pdfplumber
    with pdfplumber.open(f"{work}/out/report.pdf") as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        n = len(pdf.pages)
    assert n >= 5
    assert "Contents" in text and "Executive summary" in text and "Table 1. Forecast path by step" in text
    assert f"Page 2 of {n}" in text and "Figure 1." in text
    with pdfplumber.open(f"{work}/out/report.pdf") as pdf:
        assert pdf.metadata.get("Title")
        outline = list(pdf.doc.get_outlines())
    assert len(outline) >= 6                                  # bookmarks for every heading


def test_the_goal_loop_writes_the_report_once_after_the_answer(tmp_path, monkeypatch):
    from prophet_agent.runtime import goal
    from prophet_agent.runtime.goal import GoalConfig, _report_document
    from prophet_agent.runtime.runner import Runtime
    from prophet_agent.runtime.store import Store
    calls = []

    def fake_build(model, images=None, timeout_s=180):
        calls.append(model)
        from types import SimpleNamespace
        return SimpleNamespace(ok=True, run_id="r" * 32, workdir=str(tmp_path), stderr="",
                               outputs=[SimpleNamespace(path="out/report.pdf", sha256="x", bytes=1)])

    monkeypatch.setattr("prophet_agent.tools.report_document_tool.build_report_document", fake_build)
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("g", {})
    hist = _history(tmp_path)
    seen = {}

    def program(ctx):
        ctx.step("first", lambda c: 1)
        seen["r"] = _report_document(ctx, "forecast the rate", {"answer": ANSWER, "status": "met"}, hist, GoalConfig(),
                                     {"today": "2026-12-06"})
        return {"status": "done"}

    Runtime(store).run(mid, program)
    Runtime(store).run(mid, program)                       # a replay returns the stored files, no second build
    assert len(calls) == 1 and seen["r"]["files"] == ["out/report.pdf"]
    assert _report_document(None, "g", {"answer": "x", "status": "met"}, [], GoalConfig(), None) is None   # no pack, no report
    assert _report_document(None, "g", {"answer": "x", "status": "met"}, hist, GoalConfig(depth=1), None) is None


def test_a_table_cell_taller_than_a_page_is_cut_not_a_failed_build(tmp_path):
    """Panel round 20261214-004445 (EPL, also 20261213-145042 and 20261212-212535): the report build raised reportlab's
    LayoutError, "tallest cell 1458.6 points, too large on page 15", and the mission ended without its report. A cell with
    thousands of characters (a long address or pasted text) cannot split across pages; it is cut at a length that fits."""
    from prophet_agent.artifacts.build import build_report_document
    model, images = build_model("Find Australia's official interest rate and forecast it over the next 2 years.",
                                {"answer": ANSWER, "status": "met"}, _history(tmp_path), today="2026-12-06",
                                mission_id="m" * 32, sandbox_root=tmp_path / "sbx")
    huge = "https://example.org/" + "x" * 4000
    prose = "Arsenal lead the table on points and goal difference after fifteen matches. " * 80
    model["blocks"] += [
        {"type": "heading", "level": 1, "text": "Appendix"},
        {"type": "table", "caption": "Files", "columns": ["File", "Source", "Rows", "Columns"],
         "rows": [["a.csv", huge, "380", prose], ["b.csv", "web", "20", "date, team"]]}]
    built = build_report_document(model, images)
    assert built.ok, built.stderr[-1500:]
    import pdfplumber
    with pdfplumber.open(f"{built.workdir}/out/report.pdf") as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "b.csv" in text and "Arsenal lead the table" in text and "…" in text
