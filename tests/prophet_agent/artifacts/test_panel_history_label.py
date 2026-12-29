"""A panel pack carries the source of its series, so its grid and its figure captions name it instead of 'source not recorded'."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from prophet_agent.artifacts import build_panel_pack


def _series(name: str, offset: float) -> dict:
    hist = [10 + offset + (i % 5) * 0.4 for i in range(40)]
    point = [hist[-1] + 0.2 * (i + 1) for i in range(4)]
    return {"name": name, "history": hist, "point": point,
            "q10": [p - 1.5 for p in point], "q90": [p + 1.5 for p in point]}


def test_a_panel_pack_names_the_series_source_in_its_payload_and_its_figure_source():
    label = "Stats NZ (https://www.stats.govt.nz/example)"
    res = build_panel_pack(series=[_series("Auckland", 0), _series("Wellington", 3)], title="Two regions",
                           note="Test panel.", history_label=label)
    assert res.ok, res.stderr
    payload = json.loads((Path(res.workdir) / "data" / "input.json").read_text(encoding="utf-8"))
    assert payload.get("history_label") == label
    with zipfile.ZipFile(Path(res.workdir) / "out" / "report.docx") as z:
        text = z.read("word/document.xml").decode("utf-8")
    assert "Source: measured, computed by this run from Stats NZ" in text
    assert "a series whose source is not recorded" not in text


def test_a_panel_pack_without_a_label_says_the_source_is_not_recorded():
    res = build_panel_pack(series=[_series("Only", 0)], title="One", note="Test panel.")
    assert res.ok, res.stderr
    payload = json.loads((Path(res.workdir) / "data" / "input.json").read_text(encoding="utf-8"))
    assert payload.get("history_label") == "source not recorded"
