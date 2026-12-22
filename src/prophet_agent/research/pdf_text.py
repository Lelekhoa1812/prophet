"""The text of a PDF, read in a short-lived child process.

Motivation: reports from governments, central banks, statistics offices and universities are mostly PDFs, and the page reader
refused all of them, so a research lane was left with home pages and news (mission FOURDAY, 2026-12-22).
Logic: PDFium (installed with pdfplumber) reads the file in a separate Python started with -I, given the bytes on stdin and a
time limit. PDFium is not safe to call from several threads, and a damaged or hostile file must not take the server down with
it. Pages are marked "[page n]" so a passage can be placed. A scan has no text layer and comes back empty.
"""
from __future__ import annotations

import json
import subprocess
import sys

MAX_BYTES = 15_000_000
MAX_PAGES = 200
MAX_CHARS = 600_000
TIMEOUT_S = 30.0

_CHILD = r"""
import json, sys
import pypdfium2 as p
pages, chars = int(sys.argv[1]), int(sys.argv[2])
doc = p.PdfDocument(sys.stdin.buffer.read())
out, size = [], 0
for i in range(min(len(doc), pages)):
    text = doc[i].get_textpage().get_text_range().replace("\r\n", "\n").strip()
    if text:
        out.append(f"[page {i + 1}]\n{text}")
        size += len(text)
    if size >= chars:
        break
meta = doc.get_metadata_dict()
sys.stdout.write(json.dumps({"text": "\n\n".join(out)[:chars], "pages": len(doc), "title": meta.get("Title") or "",
                             "created": meta.get("CreationDate") or ""}))
"""


def read(body: bytes, *, timeout: float = TIMEOUT_S) -> dict:
    """{"text", "pages", "title", "created"} for a readable PDF, else {"error": why}."""
    try:
        done = subprocess.run([sys.executable, "-I", "-c", _CHILD, str(MAX_PAGES), str(MAX_CHARS)], input=body,
                              capture_output=True, timeout=timeout, env={"PATH": "/usr/bin:/bin"})
    except subprocess.TimeoutExpired:
        return {"error": f"it took longer than {timeout:g} seconds to read"}
    except OSError as exc:
        return {"error": f"the reader could not start ({type(exc).__name__})"}
    if done.returncode != 0:
        why = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["unknown error"]
        return {"error": why[0][:160]}
    try:
        return json.loads(done.stdout)
    except ValueError:
        return {"error": "the reader returned nothing usable"}
