"""Report document engine: one document model, two renderers (DOCX with python-docx, PDF with ReportLab platypus).

Motivation vs Logic
Motivation: a report is read by people who decide with it. It must look like a professional publication: a cover, a
contents page, numbered sections, justified and hyphenated body text, styled tables with repeating headers, numbered
figures and tables with captions and sources, callouts, running headers and "page X of Y" footers, and the same content in
Word and PDF.
Logic: the content arrives as a JSON document model (``meta``, ``cover``, ``blocks``) written by code from the mission's
stored results, never as code. This module renders it. It imports nothing from Prophet, so its source runs unchanged inside
the analysis sandbox (``build.build_report_document`` prepends it to a short driver). Inline text uses a small markup:
``**bold**``, ``*italic*``, ``code`` in backticks and ``[label](https://...)`` links.

Design rules (docs/prophet/REPORT_DOCUMENT_MISSION.md has the reasons and sources):
- A4, margins 22 mm top, 20 mm bottom, 28 mm left and right; body 11 pt serif on 15 pt leading, justified with
  hyphenation, 6 pt after each paragraph; headings in a sans face, numbered 1, 1.1, kept with the next block.
- Tables: caption above ("Table N."), header row shaded and repeated on each page, rows never split, numbers right-aligned,
  light banding, a source line below. Figures: centred at text width, caption and source below ("Figure N."), alt text.
- Running header (short title, date) and footer (reference, page X of Y) on every page but the cover.
"""
from __future__ import annotations

import json
import re
from typing import Any

# -- design tokens -------------------------------------------------------------------------------------------------------
INK = "1F2933"          # body text
NAVY = "1F3A5F"         # headings, table header, key accents
TEAL = "2C7A7B"         # secondary accent
AMBER = "B7791F"        # warnings
GREY = "5F6B7A"         # captions, notes
RULE = "C9D1DC"         # table rules
BAND = "F2F5F8"         # table banding
TINT = {"key": "EAF0F7", "note": "F2F5F8", "warn": "FBF3E6", "good": "E8F4F1"}
EDGE = {"key": NAVY, "note": GREY, "warn": AMBER, "good": TEAL}
BODY_PT, LEAD_PT, SMALL_PT, TABLE_PT = 11.0, 15.0, 8.5, 8.5
MARGIN_MM = 28          # 154 mm of text: about 85 characters a line at 11 pt (45 to 90 is the readable range)
H_PT = {1: 16.0, 2: 12.5, 3: 11.0}

_NUM = re.compile(r"^[\s(]*[-+−–]?[$€£A]?\s?[\d.,]+\s?(%|pp|bp|x|k|m|bn)?[)\s]*$|^[-+−–]?\d[\d,]*(\.\d+)?\s*(to|–|-)\s*[-+−–]?\d[\d,]*(\.\d+)?%?$")
_INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|(?<![\w/])_[^_\s][^_]*_(?![\w/])|`[^`]+`|"
                     r"\[[^\]]+\]\((?:https?://|mailto:)[^)\s]+\))")


def panel_source(label):
    """The source line of a panel figure: the series' own label, never a bare 'measured'. Runs in the sandbox and on the host."""
    label = label or "source not recorded"
    if "synthetic" in label.lower():
        return "Source: synthetic replay (" + label + "), computed by this run."
    if label == "source not recorded":
        return "Source: measured, computed by this run from a series whose source is not recorded."
    return "Source: measured, computed by this run from " + label + "."


def is_number(text: str) -> bool:
    t = str(text).strip()
    return bool(t) and len(t) <= 32 and bool(_NUM.match(t))


def runs(text: str) -> list[dict]:
    """Inline markup to runs: [{"t": text, "b": bool, "i": bool, "code": bool, "url": str|None}]."""
    out: list[dict] = []
    for part in _INLINE.split(str(text or "")):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append({"t": part[2:-2], "b": True})
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            out.append({"t": part[1:-1], "code": True})
        elif part.startswith("[") and "](" in part and part.endswith(")"):
            label, url = part[1:].split("](", 1)
            out.append({"t": label, "url": url[:-1]})
        elif part[:1] in "*_" and part[-1:] == part[:1] and len(part) > 2:
            out.append({"t": part[1:-1], "i": True})
        else:
            out.append({"t": part})
    return out


def plain(text: str) -> str:
    return "".join(r["t"] for r in runs(text))


def number_blocks(model: dict) -> dict:
    """Section numbers (1, 1.1, 1.1.1), table and figure numbers, and the contents list, written into the blocks once so
    both renderers show the same numbers."""
    h = [0, 0, 0]
    t = f = 0
    toc: list[dict] = []
    prev = 0
    for b in model.get("blocks", []):
        kind = b.get("type")
        if kind == "heading":
            # A heading never skips a level (an answer's bold line under a section would read "5.0.1" and break the PDF
            # outline), so it sits at most one level below the heading before it.
            lvl = max(1, min(3, int(b.get("level", 1)), prev + 1))
            prev = lvl
            b["level"] = lvl
            if b.get("numbered", True):
                h[lvl - 1] += 1
                for k in range(lvl, 3):
                    h[k] = 0
                b["number"] = ".".join(str(x) for x in h[:lvl])
            else:
                b["number"] = ""
            if lvl <= 2:
                toc.append({"level": lvl, "number": b["number"], "text": plain(b.get("text", ""))})
        elif kind == "table":
            t += 1
            b["number"] = t
        elif kind == "figure":
            f += 1
            b["number"] = f
    model["toc"] = toc
    return model


# ========================================================================================================================
# DOCX
# ========================================================================================================================

def render_docx(model: dict, out_path: str) -> None:
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.enum.style import WD_STYLE_TYPE
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    model = number_blocks(model)
    meta = model.get("meta", {})
    doc = Document()
    rgb = lambda hexs: RGBColor.from_string(hexs)

    # -- page ----------------------------------------------------------------------------------------------------------
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.top_margin, sec.bottom_margin = Mm(22), Mm(20)
    sec.left_margin = sec.right_margin = Mm(MARGIN_MM)
    sec.header_distance, sec.footer_distance = Mm(10), Mm(9)
    sec.different_first_page_header_footer = True
    text_w = Mm(210 - 2 * MARGIN_MM)

    # -- settings: hyphenation and field refresh (the contents page fills its page numbers when Word opens the file) ----
    settings = doc.settings.element
    for tag in ("w:autoHyphenation", "w:updateFields"):
        el = OxmlElement(tag)
        el.set(qn("w:val"), "true")
        settings.append(el)

    # -- styles --------------------------------------------------------------------------------------------------------
    st = doc.styles

    def font(style, name, size, bold=False, colour=INK, italic=False):
        style.font.name = name
        style.font.size = Pt(size)
        style.font.bold = bold
        style.font.italic = italic
        style.font.color.rgb = rgb(colour)
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.append(fonts)
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            fonts.set(qn(a), name)

    normal = st["Normal"]
    font(normal, "Cambria", BODY_PT)
    pf = normal.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.space_before, pf.space_after = Pt(0), Pt(6)
    pf.line_spacing = Pt(LEAD_PT)
    pf.widow_control = True
    for lvl, colour in ((1, NAVY), (2, NAVY), (3, INK)):
        hs = st[f"Heading {lvl}"]
        font(hs, "Calibri", H_PT[lvl], bold=True, colour=colour)
        p = hs.paragraph_format
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.space_before = Pt({1: 18, 2: 12, 3: 9}[lvl])
        p.space_after = Pt({1: 8, 2: 5, 3: 3}[lvl])
        p.keep_with_next = True
        p.keep_together = True
        p.line_spacing = 1.0

    def para_style(name, base="Normal", **kw):
        try:
            s = st[name]
        except KeyError:
            s = st.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        s.base_style = st[base]
        font(s, kw.get("face", "Calibri"), kw.get("size", 9), bold=kw.get("bold", False), colour=kw.get("colour", INK),
             italic=kw.get("italic", False))
        p = s.paragraph_format
        p.alignment = kw.get("align", WD_ALIGN_PARAGRAPH.LEFT)
        p.space_before, p.space_after = Pt(kw.get("before", 0)), Pt(kw.get("after", 0))
        p.line_spacing = 1.0 if kw.get("tight", True) else Pt(LEAD_PT)
        p.keep_with_next = kw.get("keep", False)
        return s

    para_style("Caption Prophet", size=9, bold=True, colour=NAVY, before=8, after=4, keep=True)
    para_style("Source Prophet", size=7.5, italic=True, colour=GREY, before=2, after=10)
    para_style("Cell Prophet", size=TABLE_PT, colour=INK, before=1, after=1)
    para_style("Cell Head Prophet", size=TABLE_PT, bold=True, colour="FFFFFF", before=1, after=1)
    para_style("Lead Prophet", face="Cambria", size=12, colour=INK, before=0, after=10, tight=False,
               align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    para_style("Small Prophet", size=8.5, colour=GREY, before=0, after=4)
    para_style("TOC Prophet 1", size=10.5, bold=True, colour=INK, before=6, after=2)
    para_style("TOC Prophet 2", size=10, colour=INK, before=1, after=1)

    # -- helpers -------------------------------------------------------------------------------------------------------
    def shade(cell, fill):
        tcpr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        tcpr.append(shd)

    def cell_margins(cell, top=50, bottom=50, left=90, right=90):
        tcpr = cell._tc.get_or_add_tcPr()
        mar = OxmlElement("w:tcMar")
        for side, v in (("top", top), ("bottom", bottom), ("start", left), ("end", right)):
            e = OxmlElement(f"w:{side}")
            e.set(qn("w:w"), str(v))
            e.set(qn("w:type"), "dxa")
            mar.append(e)
        tcpr.append(mar)

    def borders(table, colour=RULE, size=4, inside_v=False, left_edge=None):
        tblpr = table._tbl.tblPr
        b = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            e = OxmlElement(f"w:{side}")
            none = (side == "insideV" and not inside_v) or side in ("left", "right")
            e.set(qn("w:val"), "nil" if none else "single")
            if not none:
                e.set(qn("w:sz"), str(size))
                e.set(qn("w:color"), colour)
            b.append(e)
        tblpr.append(b)

    def cell_edge(cell, side, colour, size):
        tcpr = cell._tc.get_or_add_tcPr()
        b = tcpr.find(qn("w:tcBorders"))
        if b is None:
            b = OxmlElement("w:tcBorders")
            tcpr.append(b)
        e = OxmlElement(f"w:{side}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), str(size))
        e.set(qn("w:color"), colour)
        b.append(e)

    def fixed_widths(table, widths):
        table.autofit = False
        tblpr = table._tbl.tblPr
        lay = OxmlElement("w:tblLayout")
        lay.set(qn("w:type"), "fixed")
        tblpr.append(lay)
        tw = OxmlElement("w:tblW")
        tw.set(qn("w:w"), str(int(sum(widths))))
        tw.set(qn("w:type"), "dxa")
        tblpr.append(tw)
        grid = table._tbl.tblGrid
        for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
            gc.set(qn("w:w"), str(int(w)))
        for row in table.rows:
            for c, w in zip(row.cells, widths):
                tcw = c._tc.get_or_add_tcPr().get_or_add_tcW()
                tcw.set(qn("w:w"), str(int(w)))
                tcw.set(qn("w:type"), "dxa")

    def row_flags(row, header=False):
        trpr = row._tr.get_or_add_trPr()
        cs = OxmlElement("w:cantSplit")
        trpr.append(cs)
        if header:
            th = OxmlElement("w:tblHeader")
            trpr.append(th)

    def add_link(paragraph, url, text, bold=False, italic=False, size=None):
        part = paragraph.part
        r_id = part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                              is_external=True)
        h = OxmlElement("w:hyperlink")
        h.set(qn("r:id"), r_id)
        r = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        c = OxmlElement("w:color")
        c.set(qn("w:val"), TEAL)
        rpr.append(c)
        u = OxmlElement("w:u")
        u.set(qn("w:val"), "single")
        rpr.append(u)
        if bold:
            rpr.append(OxmlElement("w:b"))
        if italic:
            rpr.append(OxmlElement("w:i"))
        if size:
            sz = OxmlElement("w:sz")
            sz.set(qn("w:val"), str(int(size * 2)))
            rpr.append(sz)
        r.append(rpr)
        t = OxmlElement("w:t")
        t.text = text
        t.set(qn("xml:space"), "preserve")
        r.append(t)
        h.append(r)
        paragraph._p.append(h)

    def write(paragraph, text, size=None, colour=None, bold=None):
        for r in runs(text):
            if r.get("url"):
                add_link(paragraph, r["url"], r["t"], size=size)
                continue
            run = paragraph.add_run(r["t"])
            if r.get("b") or bold:
                run.bold = True
            if r.get("i"):
                run.italic = True
            if r.get("code"):
                run.font.name = "Consolas"
                run.font.size = Pt((size or BODY_PT) - 1)
            elif size:
                run.font.size = Pt(size)
            if colour:
                run.font.color.rgb = rgb(colour)
        return paragraph

    def field(paragraph, instr, placeholder=""):
        for kind, text in (("begin", None), ("instr", instr), ("separate", None), ("text", placeholder), ("end", None)):
            r = paragraph.add_run()
            if kind == "instr":
                it = OxmlElement("w:instrText")
                it.set(qn("xml:space"), "preserve")
                it.text = f" {text} "
                r._r.append(it)
            elif kind == "text":
                r.text = text
            else:
                fc = OxmlElement("w:fldChar")
                fc.set(qn("w:fldCharType"), kind)
                r._r.append(fc)

    def bottom_rule(paragraph, colour=NAVY, size=6, space=4):
        ppr = paragraph._p.get_or_add_pPr()
        bdr = OxmlElement("w:pBdr")
        b = OxmlElement("w:bottom")
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), str(size))
        b.set(qn("w:space"), str(space))
        b.set(qn("w:color"), colour)
        bdr.append(b)
        ppr.append(bdr)

    def tab_right(paragraph, pos):
        ppr = paragraph._p.get_or_add_pPr()
        tabs = OxmlElement("w:tabs")
        t = OxmlElement("w:tab")
        t.set(qn("w:val"), "right")
        t.set(qn("w:pos"), str(int(pos)))
        tabs.append(t)
        ppr.append(tabs)

    tw_dxa = int(text_w.twips) if hasattr(text_w, "twips") else int(text_w / 635)

    # -- header and footer (not on the cover) --------------------------------------------------------------------------
    hp = sec.header.paragraphs[0]
    hp.style = st["Small Prophet"]
    tab_right(hp, tw_dxa)
    write(hp, meta.get("header_title") or meta.get("title", ""), size=8, colour=GREY)
    hp.add_run("\t")
    write(hp, meta.get("as_of_label", ""), size=8, colour=GREY)
    bottom_rule(hp, colour=RULE, size=4, space=3)
    fp = sec.footer.paragraphs[0]
    fp.style = st["Small Prophet"]
    tab_right(fp, tw_dxa)
    write(fp, meta.get("footer", ""), size=8, colour=GREY)
    fp.add_run("\tPage ").font.size = Pt(8)
    field(fp, "PAGE", "1")
    fp.add_run(" of ").font.size = Pt(8)
    field(fp, "NUMPAGES", "1")

    # -- cover ---------------------------------------------------------------------------------------------------------
    cover = model.get("cover", {})
    band = doc.add_table(rows=1, cols=1)
    band.alignment = WD_TABLE_ALIGNMENT.CENTER
    fixed_widths(band, [tw_dxa])
    c = band.rows[0].cells[0]
    shade(c, NAVY)
    cell_margins(c, 260, 260, 260, 260)
    p = c.paragraphs[0]
    p.style = st["Small Prophet"]
    write(p, (meta.get("kicker") or "Forecast report").upper(), size=9, colour="C9D6E8", bold=True)
    p = c.add_paragraph()
    p.style = st["Small Prophet"]
    p.paragraph_format.space_before = Pt(10)
    write(p, meta.get("title", ""), size=24, colour="FFFFFF", bold=True)
    if meta.get("subtitle"):
        p = c.add_paragraph()
        p.style = st["Small Prophet"]
        p.paragraph_format.space_before = Pt(8)
        write(p, meta["subtitle"], size=12, colour="E3EAF3")
    doc.add_paragraph().paragraph_format.space_after = Pt(14)
    facts = cover.get("facts") or []
    if facts:
        ft = doc.add_table(rows=0, cols=2)
        ft.alignment = WD_TABLE_ALIGNMENT.CENTER
        for label, value in facts:
            row = ft.add_row()
            row_flags(row)
            a, b = row.cells
            pa = a.paragraphs[0]
            pa.style = st["Cell Prophet"]
            write(pa, label, size=9, colour=GREY, bold=True)
            pb = b.paragraphs[0]
            pb.style = st["Cell Prophet"]
            write(pb, value, size=9.5)
            for cc in (a, b):
                cell_margins(cc, 70, 70, 60, 60)
        borders(ft, colour=RULE, size=4)
        fixed_widths(ft, [int(tw_dxa * 0.28), tw_dxa - int(tw_dxa * 0.28)])
    if cover.get("notice"):
        p = doc.add_paragraph(style=st["Small Prophet"])
        p.paragraph_format.space_before = Pt(18)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        write(p, cover["notice"], size=8.5, colour=GREY)
    p = doc.add_paragraph()
    p.add_run().add_break(WD_BREAK.PAGE)

    # -- contents (only for a document long enough to need one) --------------------------------------------------------
    if _wants_contents(model):
        _docx_contents(doc, st, model, write, OxmlElement, qn, Mm, WD_BREAK)

    # -- body ----------------------------------------------------------------------------------------------------------
    def table_block(b):
        cols = [str(c) for c in b.get("columns", [])]
        rows = [[str(v) for v in r] for r in b.get("rows", [])]
        if not cols:
            return
        n = len(cols)
        rows = [(r + [""] * n)[:n] for r in rows]
        align = _align(b.get("align"), rows, n)
        if b.get("caption"):
            p = doc.add_paragraph(style=st["Caption Prophet"])
            write(p, f"Table {b['number']}. " + b["caption"])
        t = doc.add_table(rows=1, cols=n)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        hdr = t.rows[0]
        row_flags(hdr, header=True)
        for j, (cell, text) in enumerate(zip(hdr.cells, cols)):
            shade(cell, NAVY)
            cell_margins(cell)
            q = cell.paragraphs[0]
            q.style = st["Cell Head Prophet"]
            q.alignment = WD_ALIGN_PARAGRAPH.RIGHT if align[j] == "r" else WD_ALIGN_PARAGRAPH.LEFT
            write(q, text)
        for i, r in enumerate(rows):
            row = t.add_row()
            row_flags(row)
            for j, (cell, text) in enumerate(zip(row.cells, r)):
                if i % 2 == 1:
                    shade(cell, BAND)
                cell_margins(cell)
                q = cell.paragraphs[0]
                q.style = st["Cell Prophet"]
                q.alignment = WD_ALIGN_PARAGRAPH.RIGHT if align[j] == "r" else WD_ALIGN_PARAGRAPH.LEFT
                write(q, text)
        borders(t)
        fr = b.get("widths") or _auto_widths(cols, rows)
        tot = sum(fr) or 1
        fixed_widths(t, [tw_dxa * x / tot for x in fr])
        if b.get("source"):
            p = doc.add_paragraph(style=st["Source Prophet"])
            write(p, b["source"])
        else:
            doc.add_paragraph(style=st["Source Prophet"])

    def figure_block(b):
        from docx.shared import Mm as _Mm
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.line_spacing = 1.0      # Normal's exact 15 pt line would clip the picture to one line
        run = p.add_run()
        frac = float(b.get("width", 1.0))
        run.add_picture(b["path"], width=_Mm((210 - 2 * MARGIN_MM) * frac))
        docpr = run._r.find(".//" + qn("wp:docPr"))
        if docpr is not None:
            docpr.set("descr", plain(b.get("alt") or b.get("caption") or ""))
            docpr.set("title", f"Figure {b['number']}")
        cap = doc.add_paragraph(style=st["Caption Prophet"])
        cap.paragraph_format.keep_with_next = bool(b.get("source"))
        write(cap, f"Figure {b['number']}. " + b.get("caption", ""))
        if b.get("source"):
            p = doc.add_paragraph(style=st["Source Prophet"])
            write(p, b["source"])

    def callout_block(b):
        kind = b.get("kind", "note")
        t = doc.add_table(rows=1, cols=1)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        fixed_widths(t, [tw_dxa])
        cell = t.rows[0].cells[0]
        shade(cell, TINT.get(kind, TINT["note"]))
        cell_margins(cell, 120, 120, 180, 160)
        cell_edge(cell, "left", EDGE.get(kind, GREY), 24)
        row_flags(t.rows[0])
        q = cell.paragraphs[0]
        q.style = st["Cell Prophet"]
        if b.get("title"):
            write(q, b["title"], size=9.5, colour=EDGE.get(kind, GREY), bold=True)
            q = cell.add_paragraph(style=st["Cell Prophet"])
            q.paragraph_format.space_before = Pt(3)
        q.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if b.get("text"):
            write(q, b["text"], size=9.5)
        for item in b.get("items") or []:
            q = cell.add_paragraph(style=st["Cell Prophet"])
            q.paragraph_format.left_indent = Mm(4)
            q.paragraph_format.first_line_indent = Mm(-3)
            q.paragraph_format.space_before = Pt(2)
            write(q, "•  " + item, size=9.5)
        doc.add_paragraph().paragraph_format.space_after = Pt(4)

    def kpi_block(b):
        items = b.get("items") or []
        if not items:
            return
        t = doc.add_table(rows=1, cols=len(items))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        gap = 0
        fixed_widths(t, [tw_dxa / len(items)] * len(items))
        for cell, it in zip(t.rows[0].cells, items):
            shade(cell, TINT["key"])
            cell_margins(cell, 110, 110, 120, 120)
            cell_edge(cell, "top", NAVY, 18)
            q = cell.paragraphs[0]
            q.style = st["Cell Prophet"]
            write(q, it.get("label", ""), size=8, colour=GREY, bold=True)
            q = cell.add_paragraph(style=st["Cell Prophet"])
            q.paragraph_format.space_before = Pt(3)
            write(q, it.get("value", ""), size=15, colour=NAVY, bold=True)
            if it.get("sub"):
                q = cell.add_paragraph(style=st["Cell Prophet"])
                write(q, it["sub"], size=7.5, colour=GREY)
        row_flags(t.rows[0])
        _ = gap
        doc.add_paragraph().paragraph_format.space_after = Pt(6)

    first_h1 = True
    for b in model.get("blocks", []):
        kind = b.get("type")
        if kind == "heading":
            if b["level"] == 1 and b.get("new_page") and not first_h1:
                q = doc.add_paragraph()
                q.add_run().add_break(WD_BREAK.PAGE)
            first_h1 = first_h1 and b["level"] != 1
            p = doc.add_paragraph(style=st[f"Heading {b['level']}"])
            write(p, (b["number"] + "   " if b.get("number") else "") + b.get("text", ""))
            if b["level"] == 1:
                bottom_rule(p, colour=NAVY, size=8, space=4)
        elif kind == "para":
            style = {"lead": "Lead Prophet", "small": "Small Prophet"}.get(b.get("style", ""), "Normal")
            p = doc.add_paragraph(style=st[style])
            write(p, b.get("text", ""))
        elif kind == "bullets":
            ordered = bool(b.get("ordered"))
            for k, item in enumerate(b.get("items", [])):
                p = doc.add_paragraph(style=st["List Number" if ordered else "List Bullet"])
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                write(p, item)
            doc.paragraphs[-1].paragraph_format.space_after = Pt(8) if doc.paragraphs else None
        elif kind == "table":
            table_block(b)
        elif kind == "figure":
            figure_block(b)
        elif kind == "callout":
            callout_block(b)
        elif kind == "kpis":
            kpi_block(b)
        elif kind == "pagebreak":
            q = doc.add_paragraph()
            q.add_run().add_break(WD_BREAK.PAGE)

    cp = doc.core_properties
    cp.title = meta.get("title", "")[:250]
    cp.subject = meta.get("subtitle", "")[:250]
    cp.author = "Prophet"
    cp.keywords = "forecast, report"
    cp.comments = meta.get("reference", "")
    _ = WD_SECTION
    doc.save(out_path)


TEXT_PT = (210 - 2 * MARGIN_MM) / 25.4 * 72      # text width in points
CHAR_PT = TABLE_PT * 0.58                         # mean advance of a table character (DejaVu Sans, Calibri is narrower)
CELL_PAD_PT = 10.0                                # left plus right cell padding


def _align(given: Any, rows: list[list[str]], n: int) -> list[str]:
    """Per-column alignment: what the block gives, and for the rest, right for a column of numbers, else left."""
    auto = ["r" if rows and all(is_number(r[j]) or not r[j] for r in rows) and any(r[j] for r in rows) else "l"
            for j in range(n)]
    given = [a if a in ("l", "r", "c") else "l" for a in (given or [])][:n]
    return given + auto[len(given):]


def _wants_contents(model: dict) -> bool:
    """A contents page for a document of four or more sections; a short note goes straight to its text."""
    if "contents" in model:
        return bool(model["contents"])
    return sum(1 for b in model.get("blocks", []) if b.get("type") == "heading" and b.get("level") == 1) >= 4


def _docx_contents(doc, st, model, write, OxmlElement, qn, Mm, WD_BREAK) -> None:
    p = doc.add_paragraph(style=st["Heading 1"])
    write(p, "Contents")
    tp = doc.add_paragraph(style=st["TOC Prophet 2"])
    # A real TOC field (Word fills page numbers on opening, since updateFields is set); the entries written inside the
    # field are what any reader shows before the refresh, so the page is never empty.
    for kind, text in (("begin", None), ("instr", 'TOC \\o "1-2" \\h \\z \\u'), ("separate", None)):
        r = tp.add_run()
        if kind == "instr":
            it = OxmlElement("w:instrText")
            it.set(qn("xml:space"), "preserve")
            it.text = f" {text} "
            r._r.append(it)
        else:
            fc = OxmlElement("w:fldChar")
            fc.set(qn("w:fldCharType"), kind)
            r._r.append(fc)
    last = tp
    for k, e in enumerate(model.get("toc", [])):
        q = tp if k == 0 else doc.add_paragraph(style=st[f"TOC Prophet {e['level']}"])
        if k == 0:
            q.style = st[f"TOC Prophet {e['level']}"]
        if e["level"] == 2:
            q.paragraph_format.left_indent = Mm(6)
        write(q, (e["number"] + "  " if e["number"] else "") + e["text"])
        last = q
    r = last.add_run()
    fc = OxmlElement("w:fldChar")
    fc.set(qn("w:fldCharType"), "end")
    r._r.append(fc)
    p = doc.add_paragraph()
    p.add_run().add_break(WD_BREAK.PAGE)


CELL_MAX_LINES = 40       # a cell taller than this cannot sit on one page with its row, so it is cut (about 440 points)


def _fit_cell(value: str, width_pt: float) -> str:
    """The cell text, cut with an ellipsis when it would wrap to more than CELL_MAX_LINES lines in a column of this width.

    Panel round 20261214-004445 (EPL; also 20261213-145042 and 20261212-212535): reportlab raised LayoutError, "tallest cell
    1458.6 points, too large on page 15", because a cell held thousands of characters and a table row cannot split across
    pages; the mission ended without its report. Cut text keeps its plain words, not its markup."""
    limit = max(int(CELL_MAX_LINES * max(width_pt - CELL_PAD_PT, CHAR_PT) / CHAR_PT), 20)
    text = plain(value)
    return value if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _auto_widths(cols: list[str], rows: list[list[str]]) -> list[float]:
    """Column widths in points that sum to the text width. Each column first gets room for its longest unbreakable word
    (a header may break at a hyphen), so "Step" or a date never wraps mid-word; the rest goes to the columns with long
    text, in proportion to how much more they need. When even the words do not fit, every column shrinks alike."""
    need, want = [], []
    for j, c in enumerate(cols):
        head_words = [w for part in plain(c).split() for w in part.split("-")]
        body = [plain(r[j]) for r in rows[:200]]
        head_word = max([len(w) for w in head_words] + [1]) * CHAR_PT * 1.18   # header is bold, so wider
        word = max([len(w) for t in body for w in t.split()] + [2]) * CHAR_PT
        longest = max([len(plain(c))] + [len(t) for t in body])
        need.append(min(max(head_word, word), 30 * CHAR_PT) + CELL_PAD_PT)
        word = need[-1] / CHAR_PT
        want.append(max(min(longest, 80) * CHAR_PT + CELL_PAD_PT, need[-1]))
    total = sum(need)
    if total >= TEXT_PT:
        return [n * TEXT_PT / total for n in need]
    extra = [max(0.0, w - n) for w, n in zip(want, need)]
    room = TEXT_PT - total
    if sum(extra) <= room:                      # everything fits on one line: share the spare room by content length
        return [w + (TEXT_PT - sum(want)) * w / sum(want) for w in want]
    return [n + room * e / sum(extra) for n, e in zip(need, extra)]


# ========================================================================================================================
# PDF
# ========================================================================================================================

def _fonts() -> tuple[str, str]:
    """Serif body and sans headings, embedded. Matplotlib ships STIX (a Times-like serif with all four weights) and DejaVu
    Sans, so the PDF never depends on fonts installed on the machine."""
    import os

    import matplotlib
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    d = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    sets = {"Body": ("STIXGeneral.ttf", "STIXGeneralBol.ttf", "STIXGeneralItalic.ttf", "STIXGeneralBolIta.ttf"),
            "Sans": ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf", "DejaVuSans-BoldOblique.ttf"),
            "Mono": ("DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf", "DejaVuSansMono-Oblique.ttf",
                     "DejaVuSansMono-BoldOblique.ttf")}
    for fam, files in sets.items():
        names = [fam, fam + "-Bold", fam + "-Italic", fam + "-BoldItalic"]
        for n, f in zip(names, files):
            if n not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(n, os.path.join(d, f)))
        addMapping(fam, 0, 0, names[0])
        addMapping(fam, 1, 0, names[1])
        addMapping(fam, 0, 1, names[2])
        addMapping(fam, 1, 1, names[3])
    return "Body", "Sans"


def _xml(text: str, link_colour: str = TEAL) -> str:
    """Inline markup to ReportLab paragraph XML, escaped."""
    from xml.sax.saxutils import escape
    out = []
    for r in runs(text):
        t = escape(r["t"])
        if r.get("code"):
            t = f'<font face="Mono" size="-1">{t}</font>'
        if r.get("b"):
            t = f"<b>{t}</b>"
        if r.get("i"):
            t = f"<i>{t}</i>"
        if r.get("url"):
            t = f'<link href="{escape(r["url"])}" color="#{link_colour}"><u>{t}</u></link>'
        out.append(t)
    return "".join(out)


def render_pdf(model: dict, out_path: str) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, Image, KeepTogether, NextPageTemplate,
                                    PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)
    from reportlab.platypus.tableofcontents import TableOfContents

    model = number_blocks(model)
    meta = model.get("meta", {})
    body_font, sans = _fonts()
    hx = lambda s: colors.HexColor("#" + s)
    W, H = A4
    LM = RM = MARGIN_MM * mm
    TM, BM = 22 * mm, 20 * mm
    TW = W - LM - RM
    try:
        import pyphen  # noqa: F401  - ReportLab hyphenates with pyphen when it is installed
        hyph = {"hyphenationLang": "en_GB", "embeddedHyphenation": 1, "uriWasteReduce": 0.3}
    except ImportError:
        hyph = {}

    S = {
        "body": ParagraphStyle("body", fontName=body_font, fontSize=BODY_PT, leading=LEAD_PT, alignment=TA_JUSTIFY,
                               spaceAfter=6, textColor=hx(INK), allowWidows=0, allowOrphans=0, **hyph),
        "lead": ParagraphStyle("lead", fontName=body_font, fontSize=12, leading=16.5, alignment=TA_JUSTIFY, spaceAfter=10,
                               textColor=hx(INK), allowWidows=0, allowOrphans=0, **hyph),
        "small": ParagraphStyle("small", fontName=sans, fontSize=8.5, leading=11, textColor=hx(GREY), spaceAfter=4),
        "bullet": ParagraphStyle("bullet", fontName=body_font, fontSize=BODY_PT, leading=LEAD_PT, alignment=TA_JUSTIFY,
                                 leftIndent=14, bulletIndent=3, spaceAfter=3, textColor=hx(INK), **hyph),
        "cap": ParagraphStyle("cap", fontName=sans + "-Bold", fontSize=9, leading=11.5, textColor=hx(NAVY),
                              spaceBefore=8, spaceAfter=4, keepWithNext=1),
        "src": ParagraphStyle("src", fontName=sans + "-Italic", fontSize=7.5, leading=9.5, textColor=hx(GREY),
                              spaceBefore=3, spaceAfter=10),
        "cell": ParagraphStyle("cell", fontName=sans, fontSize=TABLE_PT, leading=10.6, textColor=hx(INK)),
        "cellr": ParagraphStyle("cellr", fontName=sans, fontSize=TABLE_PT, leading=10.6, textColor=hx(INK),
                                alignment=TA_RIGHT),
        "head": ParagraphStyle("head", fontName=sans + "-Bold", fontSize=TABLE_PT, leading=10.6, textColor=colors.white),
        "headr": ParagraphStyle("headr", fontName=sans + "-Bold", fontSize=TABLE_PT, leading=10.6,
                                textColor=colors.white, alignment=TA_RIGHT),
        "call": ParagraphStyle("call", fontName=body_font, fontSize=10, leading=13.8, textColor=hx(INK),
                               alignment=TA_JUSTIFY, **hyph),
        "callb": ParagraphStyle("callb", fontName=body_font, fontSize=10, leading=13.8, textColor=hx(INK),
                                leftIndent=11, bulletIndent=1, spaceBefore=2, alignment=TA_JUSTIFY, **hyph),
        "toc1": ParagraphStyle("toc1", fontName=sans + "-Bold", fontSize=10.5, leading=15, spaceBefore=5,
                               textColor=hx(INK)),
        "toc2": ParagraphStyle("toc2", fontName=sans, fontSize=10, leading=13.5, leftIndent=16, textColor=hx(INK)),
    }
    HS = {lvl: ParagraphStyle(f"h{lvl}", fontName=sans + "-Bold", fontSize=H_PT[lvl], leading=H_PT[lvl] * 1.25,
                              textColor=hx(NAVY if lvl < 3 else INK), spaceBefore={1: 4, 2: 12, 3: 9}[lvl],
                              spaceAfter={1: 10, 2: 5, 3: 3}[lvl], keepWithNext=1) for lvl in (1, 2, 3)}

    class Heading(Paragraph):
        def __init__(self, text, level, key, toc_text):
            super().__init__(text, HS[level])
            self.level, self.key, self.toc_text = level, key, toc_text

        def draw(self):
            super().draw()
            if self.level == 1:
                self.canv.setStrokeColor(hx(NAVY))
                self.canv.setLineWidth(1.1)
                self.canv.line(0, -4, self.width, -4)

    class Doc(BaseDocTemplate):
        def afterFlowable(self, flowable):
            if isinstance(flowable, Heading):
                self.canv.bookmarkPage(flowable.key)
                self.canv.addOutlineEntry(flowable.toc_text, flowable.key, level=flowable.level - 1, closed=False)
                if flowable.level <= 2:
                    self.notify("TOCEntry", (flowable.level - 1, flowable.toc_text, self.page, flowable.key))

    def chrome(c, d):
        c.saveState()
        c.setFont(sans, 8)
        c.setFillColor(hx(GREY))
        from reportlab.pdfbase.pdfmetrics import stringWidth
        title = plain(meta.get("header_title") or meta.get("title", ""))
        room = TW - stringWidth(plain(meta.get("as_of_label", "")), sans, 8) - 12
        while title and stringWidth(title, sans, 8) > room:
            title = title[:-2].rstrip() + "…" if not title.endswith("…") else title[:-2].rstrip() + "…"
        c.drawString(LM, H - 13 * mm, title)
        c.drawRightString(W - RM, H - 13 * mm, plain(meta.get("as_of_label", "")))
        c.setStrokeColor(hx(RULE))
        c.setLineWidth(0.5)
        c.line(LM, H - 14.6 * mm, W - RM, H - 14.6 * mm)
        c.drawString(LM, 11 * mm, plain(meta.get("footer", ""))[:120])
        c.restoreState()

    class Numbered(rl_canvas.Canvas):
        """Two passes over the saved pages, so every footer can say "page X of Y"."""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                if self._pageNumber > 1:
                    self.setFont(sans, 8)
                    self.setFillColor(hx(GREY))
                    self.drawRightString(W - RM, 11 * mm, f"Page {self._pageNumber} of {total}")
                super().showPage()
            super().save()

    doc = Doc(out_path, pagesize=A4, leftMargin=LM, rightMargin=RM, topMargin=TM, bottomMargin=BM,
              title=plain(meta.get("title", "")), author="Prophet", subject=plain(meta.get("subtitle", "")),
              creator="Prophet report engine", keywords="forecast, report")
    frame = Frame(LM, BM, TW, H - TM - BM, id="body", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate("cover", frames=[frame]), PageTemplate("body", frames=[frame], onPage=chrome)])

    story: list = []
    # -- cover ---------------------------------------------------------------------------------------------------------
    cover = model.get("cover", {})
    kick = ParagraphStyle("kick", fontName=sans + "-Bold", fontSize=9, leading=12, textColor=hx("C9D6E8"))
    ttl = ParagraphStyle("ttl", fontName=sans + "-Bold", fontSize=24, leading=29, textColor=colors.white, spaceBefore=10)
    sub = ParagraphStyle("sub", fontName=sans, fontSize=12, leading=16, textColor=hx("E3EAF3"), spaceBefore=8)
    band_cells = [Paragraph(_xml((meta.get("kicker") or "Forecast report").upper()), kick),
                  Paragraph(_xml(meta.get("title", "")), ttl)]
    if meta.get("subtitle"):
        band_cells.append(Paragraph(_xml(meta["subtitle"]), sub))
    band = Table([[band_cells]], colWidths=[TW])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(NAVY)), ("LEFTPADDING", (0, 0), (-1, -1), 18),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 18), ("TOPPADDING", (0, 0), (-1, -1), 20),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 22)]))
    story += [Spacer(1, 18 * mm), band, Spacer(1, 12 * mm)]
    facts = cover.get("facts") or []
    if facts:
        lab = ParagraphStyle("lab", fontName=sans + "-Bold", fontSize=9, leading=12, textColor=hx(GREY))
        val = ParagraphStyle("val", fontName=sans, fontSize=9.5, leading=12.5, textColor=hx(INK))
        ft = Table([[Paragraph(_xml(a), lab), Paragraph(_xml(b), val)] for a, b in facts], colWidths=[TW * 0.28, TW * 0.72])
        ft.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.6, hx(RULE)), ("LINEBELOW", (0, 0), (-1, -1), 0.6, hx(RULE)),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 3)]))
        story.append(ft)
    if cover.get("notice"):
        story += [Spacer(1, 10 * mm), Paragraph(_xml(cover["notice"]), ParagraphStyle(
            "notice", parent=S["small"], alignment=TA_JUSTIFY, leading=11.5))]
    story += [NextPageTemplate("body"), PageBreak()]

    # -- contents ------------------------------------------------------------------------------------------------------
    if _wants_contents(model):
        toc = TableOfContents()
        toc.levelStyles = [S["toc1"], S["toc2"]]
        toc.dotsMinLevel = 0
        story += [Paragraph("Contents", HS[1]), Spacer(1, 4), toc, PageBreak()]

    # -- body ----------------------------------------------------------------------------------------------------------
    def table_flow(b):
        cols = [str(c) for c in b.get("columns", [])]
        rows = [[str(v) for v in r] for r in b.get("rows", [])]
        if not cols:
            return []
        n = len(cols)
        rows = [(r + [""] * n)[:n] for r in rows]
        align = _align(b.get("align"), rows, n)
        fr = b.get("widths") or _auto_widths(cols, rows)
        tot = sum(fr) or 1
        widths = [TW * x / tot for x in fr]
        rows = [[_fit_cell(v, widths[j]) for j, v in enumerate(r)] for r in rows]
        data = [[Paragraph(_xml(c, "FFFFFF"), S["headr" if align[j] == "r" else "head"]) for j, c in enumerate(cols)]]
        data += [[Paragraph(_xml(v), S["cellr" if align[j] == "r" else "cell"]) for j, v in enumerate(r)] for r in rows]
        t = Table(data, colWidths=widths, repeatRows=1, splitByRow=1, hAlign="CENTER")
        style = [("BACKGROUND", (0, 0), (-1, 0), hx(NAVY)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("LINEBELOW", (0, 0), (-1, -1), 0.4, hx(RULE)), ("LINEABOVE", (0, 0), (-1, 0), 0.4, hx(NAVY)),
                 ("TOPPADDING", (0, 0), (-1, -1), 3.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
                 ("LEFTPADDING", (0, 0), (-1, -1), 4.5), ("RIGHTPADDING", (0, 0), (-1, -1), 4.5)]
        style += [("BACKGROUND", (0, i), (-1, i), hx(BAND)) for i in range(2, len(data), 2)]
        t.setStyle(TableStyle(style))
        out = []
        if b.get("caption"):
            out.append(Paragraph(_xml(f"Table {b['number']}. " + b["caption"]), S["cap"]))
        out.append(t)
        out.append(Paragraph(_xml(b["source"]), S["src"]) if b.get("source") else Spacer(1, 8))
        if len(rows) <= 14:
            return [KeepTogether(out)]
        return [CondPageBreak(60 * mm)] + out

    def figure_flow(b):
        path = b["path"]
        iw, ih = ImageReader(path).getSize()
        w = TW * float(b.get("width", 1.0))
        h = w * ih / iw
        if h > 150 * mm:
            h = 150 * mm
            w = h * iw / ih
        img = Image(path, width=w, height=h)
        img.hAlign = "CENTER"
        parts = [Spacer(1, 4), img, Paragraph(_xml(f"Figure {b['number']}. " + b.get("caption", "")),
                                              ParagraphStyle("figcap", parent=S["cap"], keepWithNext=0, spaceBefore=6))]
        if b.get("source"):
            parts.append(Paragraph(_xml(b["source"]), S["src"]))
        return [KeepTogether(parts)]

    def callout_flow(b):
        kind = b.get("kind", "note")
        inner = []
        if b.get("title"):
            inner.append(Paragraph(_xml(b["title"]), ParagraphStyle("ct", fontName=sans + "-Bold", fontSize=9.5, leading=12,
                                                                     textColor=hx(EDGE.get(kind, GREY)), spaceAfter=3)))
        if b.get("text"):
            inner.append(Paragraph(_xml(b["text"]), S["call"]))
        for it in b.get("items") or []:
            inner.append(Paragraph(_xml(it), S["callb"], bulletText="•"))
        t = Table([[inner]], colWidths=[TW])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hx(TINT.get(kind, TINT["note"]))),
                               ("LINEBEFORE", (0, 0), (0, -1), 3, hx(EDGE.get(kind, GREY))),
                               ("LEFTPADDING", (0, 0), (-1, -1), 11), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                               ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
        return [Spacer(1, 3), t, Spacer(1, 9)]

    def kpi_flow(b):
        items = b.get("items") or []
        if not items:
            return []
        lab = ParagraphStyle("kl", fontName=sans + "-Bold", fontSize=7.5, leading=9.5, textColor=hx(GREY))
        val = ParagraphStyle("kv", fontName=sans + "-Bold", fontSize=15, leading=19, textColor=hx(NAVY), spaceBefore=3)
        subs = ParagraphStyle("ks", fontName=sans, fontSize=7.5, leading=9.5, textColor=hx(GREY), spaceBefore=1)
        cells = [[Paragraph(_xml(it.get("label", "")).upper(), lab), Paragraph(_xml(it.get("value", "")), val)]
                 + ([Paragraph(_xml(it["sub"]), subs)] if it.get("sub") else []) for it in items]
        gap = 4
        cw = (TW - gap * (len(items) - 1)) / len(items)
        row, widths = [], []
        for k, c in enumerate(cells):
            if k:
                row.append("")
                widths.append(gap)
            row.append(c)
            widths.append(cw)
        t = Table([row], colWidths=widths)
        style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 7),
                 ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                 ("RIGHTPADDING", (0, 0), (-1, -1), 6)]
        for k in range(len(items)):
            col = 2 * k
            style += [("BACKGROUND", (col, 0), (col, 0), hx(TINT["key"])), ("LINEABOVE", (col, 0), (col, 0), 2, hx(NAVY))]
        t.setStyle(TableStyle(style))
        return [Spacer(1, 2), t, Spacer(1, 10)]

    first_h1 = True
    for k, b in enumerate(model.get("blocks", [])):
        kind = b.get("type")
        if kind == "heading":
            lvl = b["level"]
            text = (b["number"] + "   " if b.get("number") else "") + b.get("text", "")
            if lvl == 1 and b.get("new_page") and not first_h1:
                story.append(PageBreak())
            elif lvl == 1:
                story.append(CondPageBreak(55 * mm))
            elif lvl == 2:
                story.append(CondPageBreak(70 * mm))   # room for the heading and the start of what follows
            first_h1 = first_h1 and lvl != 1
            story.append(Heading(_xml(text), lvl, f"h{k}", plain(text)))
        elif kind == "para":
            story.append(Paragraph(_xml(b.get("text", "")), S.get(b.get("style") or "body", S["body"])))
        elif kind == "bullets":
            ordered = bool(b.get("ordered"))
            items = b.get("items", [])
            for i, item in enumerate(items):
                st = S["bullet"] if i < len(items) - 1 else ParagraphStyle("bl", parent=S["bullet"], spaceAfter=8)
                story.append(Paragraph(_xml(item), st, bulletText=f"{i + 1}." if ordered else "•"))
        elif kind == "table":
            story += table_flow(b)
        elif kind == "figure":
            story += figure_flow(b)
        elif kind == "callout":
            story += callout_flow(b)
        elif kind == "kpis":
            story += kpi_flow(b)
        elif kind == "pagebreak":
            story.append(PageBreak())
    _ = (TA_CENTER, TA_LEFT)
    doc.multiBuild(story, canvasmaker=Numbered)


# ========================================================================================================================
# Charts drawn for the page (a figure block with "chart" instead of "path")
# ========================================================================================================================

def draw_charts(model: dict, out_dir: str = "img") -> None:
    """Draws each figure block that carries chart data, at the text width and the document's type scale, and points
    the block at the PNG. Charts have no title inside the image: the numbered caption below is the title."""
    import os
    from datetime import datetime

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    plt.rcParams.update({"text.parse_math": False, "font.family": "DejaVu Sans", "font.size": 8.5,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#8A96A3",
                         "axes.labelcolor": "#" + INK, "xtick.color": "#5F6B7A", "ytick.color": "#5F6B7A",
                         "axes.titlesize": 9, "legend.fontsize": 8, "svg.fonttype": "none"})
    os.makedirs(out_dir, exist_ok=True)
    width_in = (210 - 2 * MARGIN_MM) / 25.4
    k = 0
    for b in model.get("blocks", []):
        spec = b.get("chart") if b.get("type") == "figure" else None
        if not isinstance(spec, dict):
            continue
        k += 1
        fig, ax = plt.subplots(figsize=(width_in, width_in * 0.5), dpi=220)
        dated = bool(spec.get("dates") and spec.get("future_dates"))
        conv = (lambda xs: [datetime.fromisoformat(str(t)[:19]) for t in xs]) if dated else None
        hist = spec.get("history") or []
        n = len(hist)
        hx_ = conv(spec["dates"]) if dated else list(range(n))
        fx_ = conv(spec["future_dates"]) if dated else list(range(n, n + len(spec.get("q50") or [])))
        orange, ink = "#D55E00", "#" + INK
        if spec.get("q10") and spec.get("q90"):
            ax.fill_between(fx_, spec["q10"], spec["q90"], color=orange, alpha=0.15, lw=0, label="10 to 90 range")
        if spec.get("q30") and spec.get("q70"):
            ax.fill_between(fx_, spec["q30"], spec["q70"], color=orange, alpha=0.28, lw=0, label="30 to 70 range")
        if hist:
            ax.plot(hx_, hist, color=ink, lw=1.3, label=spec.get("history_label") or "Observed")
        if spec.get("q50"):
            xs = ([hx_[-1]] + fx_) if hist else fx_
            ys = ([hist[-1]] + list(spec["q50"])) if hist else list(spec["q50"])
            ax.plot(xs, ys, color=orange, lw=2.0, label=spec.get("centre_label") or "Centre (median)")
        palette = ["#0072B2", "#009E73", "#CC79A7", "#56B4E9"]
        for j, extra in enumerate(spec.get("overlays") or []):
            vals = extra.get("values") or []
            if len(vals) == len(fx_):
                ax.plot(fx_, vals, color=palette[j % len(palette)], lw=1.5, ls=(0, (5, 2)), label=extra.get("name", ""))
        if hist:
            ax.axvline(hx_[-1], color="#8A96A3", lw=0.8, ls=(0, (3, 3)))
            ax.annotate("last data", (hx_[-1], 1.0), xycoords=("data", "axes fraction"), xytext=(-3, -2),
                        textcoords="offset points", ha="right", va="top", fontsize=7.5, color="#5F6B7A")
        if dated:
            loc = mdates.AutoDateLocator(minticks=4, maxticks=9)
            ax.xaxis.set_major_locator(loc)
            ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
        if spec.get("unit"):
            ax.set_ylabel(spec["unit"])
        ax.grid(axis="y", color="#E3E8EE", lw=0.7)
        ax.set_axisbelow(True)
        ax.margins(x=0.01)
        h, lab = ax.get_legend_handles_labels()
        ax.legend(h, lab, loc="upper center", bbox_to_anchor=(0.5, -0.11), ncol=min(len(lab), 5), frameon=False)
        if spec.get("shown_note"):
            fig.text(0.01, 0.005, spec["shown_note"], fontsize=7, color="#5F6B7A", va="bottom")
        fig.tight_layout(rect=(0, 0.03, 1, 1))
        path = f"{out_dir}/chart_{k}.png"
        fig.savefig(path)
        plt.close(fig)
        b["path"] = path
        b.pop("chart", None)


def render(model_path: str, docx_path: str, pdf_path: str) -> dict:
    model = json.load(open(model_path, encoding="utf-8"))
    draw_charts(model)
    render_docx(json.loads(json.dumps(model)), docx_path)
    render_pdf(json.loads(json.dumps(model)), pdf_path)
    return {"docx": docx_path, "pdf": pdf_path}
