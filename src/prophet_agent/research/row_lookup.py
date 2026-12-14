"""Find the row of a landed CSV that holds a cited value (roadmap item 8, row mapping, approach C).

A cited value that is a row of the landed file, such as a dated rate or price, can be named by its row: the span
``<sha12>:row[i]`` is data row i counted from 0 under the header, the same convention the landed result uses for the rows it
prints. The lookup matches the cited column values exactly (numbers by value, text after trimming) and refuses when no row or
more than one row matches, so an ambiguous value is never given a row it may not have. A derived figure (a mean, a fit) is not a
row and is not looked up here; the caller labels it as derived instead.
"""
from __future__ import annotations

import csv
import hashlib
import io


def _same(cell: str, wanted: str) -> bool:
    a, b = cell.strip(), wanted.strip()
    if a == b:
        return True
    try:
        return float(a) == float(b)
    except ValueError:
        return False


def locate_row(table: bytes, match: dict[str, str], sha256: str | None = None) -> dict:
    """The row of ``table`` (a CSV whose first row is the header) whose named columns hold the given values.

    ``match`` maps a column name to the value the citation states. Returns one of:
    ``{"status": "found", "row": i, "span": "<sha12>:row[i]"}``, ``{"status": "not_found"}``,
    ``{"status": "ambiguous", "rows": [...]}`` (refused), or ``{"status": "refused", "reason": ...}`` when the file or the
    columns cannot be read. ``sha256`` is the hash of the file the call landed; when it is not given, the hash of ``table``
    is used. Nothing is fetched and nothing is written."""
    if not match:
        return {"status": "refused", "reason": "no column and value to match"}
    try:
        text = table.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {"status": "refused", "reason": "the file is not UTF-8 text"}
    rows = [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]
    if not rows:
        return {"status": "refused", "reason": "the file has no rows"}
    header = [cell.strip() for cell in rows[0]]
    try:
        cols = {name: header.index(name) for name in match}
    except ValueError as missing:
        return {"status": "refused", "reason": f"column not in the header: {missing}"}
    hits = []
    for index, row in enumerate(rows[1:]):
        if all(col < len(row) and _same(row[col], match[name]) for name, col in cols.items()):
            hits.append(index)
    if not hits:
        return {"status": "not_found"}
    if len(hits) > 1:
        return {"status": "ambiguous", "rows": hits[:10]}
    digest = sha256 or hashlib.sha256(table).hexdigest()
    return {"status": "found", "row": hits[0], "span": f"{digest[:12]}:row[{hits[0]}]"}
