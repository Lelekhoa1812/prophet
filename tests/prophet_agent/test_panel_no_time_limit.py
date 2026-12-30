"""Panel missions run until they finish (owner, 2026-11-27 and 2026-12-30), so each question asks for no time limit."""
from __future__ import annotations

from test_panel_resume_interrupted import _panel


def test_a_panel_question_asks_for_no_time_limit(tmp_path):
    panel = _panel()
    sent: list[dict] = []

    def call(method, path, body=None, **kwargs):
        if path.endswith("/turns"):
            sent.append(body)
            raise RuntimeError("stop after the question is sent")
        return {"id": "n1"}

    panel.call = call
    try:
        panel.run_one("GOLD", tmp_path)
    except RuntimeError:
        pass

    assert [b["time_limit"] for b in sent] == [False]
