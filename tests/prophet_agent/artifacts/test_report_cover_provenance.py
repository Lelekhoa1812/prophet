"""The report cover names the series source. It does not claim nothing is synthetic when the pack says otherwise."""
from __future__ import annotations

import json

from prophet_agent.artifacts.report_content import build_model


def _history(tmp_path, label: str):
    run = tmp_path / "sbx" / "aaaa1111" / "data"
    run.mkdir(parents=True)
    hist = [4.0 + 0.01 * k for k in range(40)]
    pt = [5.2 + 0.01 * k for k in range(6)]
    (run / "input.json").write_text(json.dumps({
        "history": hist, "point": pt, "q10": [p - 0.4 for p in pt], "q90": [p + 0.4 for p in pt],
        "unit": "per cent", "title": "Forecast", "history_label": label,
    }))
    rows = [{"step": k + 1, "point": pt[k], "q10": pt[k] - 0.4, "q90": pt[k] + 0.4} for k in range(6)]
    return [
        {"kind": "tool", "tool": "forecast_report", "args": {"title": "Forecast"},
         "result": {"run_id": "aaaa1111", "table": {"rows": rows},
                    "window": {"first": "1", "last": "6", "steps": 6},
                    "forecast": {"last_observed": {"value": 4.4, "date": "2026-11-30"}}}},
    ]


def _basis(tmp_path, label: str) -> str:
    model, _ = build_model("Forecast the cash rate", {"answer": "The rate holds.", "status": "met"},
                           _history(tmp_path, label), today="2026-12-29", mission_id="m" * 32,
                           sandbox_root=tmp_path / "sbx")
    facts = {row[0]: row[1] for row in model["cover"]["facts"]}
    return facts["Basis of figures"]


def test_a_synthetic_pack_is_named_on_the_cover(tmp_path):
    basis = _basis(tmp_path, "synthetic (generated, not observed)")
    assert "synthetic" in basis.lower()
    assert "Nothing in this report is synthetic" not in basis


def test_an_unrecorded_pack_is_not_called_measured_downloaded_data(tmp_path):
    basis = _basis(tmp_path, "source not recorded")
    assert "source not recorded" in basis.lower()
    assert "Nothing in this report is synthetic" not in basis
