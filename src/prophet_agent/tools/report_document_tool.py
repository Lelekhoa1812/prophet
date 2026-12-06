"""The mission report tool: report.docx and report.pdf written from a finished mission's stored results.

Motivation vs Logic
Motivation: the forecast pack's own report is written before the agent has answered, so it can hold only a chart and a
method note. The report a person keeps needs the answer and everything behind it.
Logic: the goal loop calls this once, after the answer is final, with a document model built by code from the ledger
(``artifacts/report_content.py``). The tool renders it in the sandbox and returns the run's files like any pack, so the
files panel lists them and the manifest hashes them. Idempotent: it writes only to a fresh run folder.
"""
from __future__ import annotations

from typing import Any

from prophet_agent.artifacts.build import build_report_document
from prophet_agent.runtime.runner import Tool


def _run(args: dict, key: str) -> dict[str, Any]:
    model = args.get("model")
    if not isinstance(model, dict) or not isinstance(model.get("blocks"), list):
        raise ValueError("model must be a document model with blocks")
    images = args.get("images") if isinstance(args.get("images"), dict) else {}
    built = build_report_document(model, images)
    if not built.ok:
        raise RuntimeError(f"report build failed: {built.stderr[-600:]}")
    return {"run_id": built.run_id, "manifest": f"{built.workdir}/manifest.json",
            "files": [{"path": o.path, "sha256": o.sha256, "bytes": o.bytes} for o in built.outputs],
            "sections": [b.get("text") for b in model["blocks"] if b.get("type") == "heading" and b.get("level") == 1]}


def report_document_tool() -> Tool:
    return Tool("report_document", _run, True, title="Write the report", activity="Writing the report",
                doc="report_document(model, images): render the mission report (DOCX and PDF) from a document model. "
                    "Called by the runtime once the answer is final.")
