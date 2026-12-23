"""A module-level pattern defined twice under one name: the later one silently replaces the earlier in every function of the file.

On 2026-12-23 a new `_HTTP_STATUS` replaced an older one in grounding.py, and "error 404" in a correct answer became an unsupported
figure in archived missions.
"""
from __future__ import annotations

import ast
import collections
from pathlib import Path

import pytest

from prophet_agent.runtime import claim_check, grounding

SRC = Path(__file__).resolve().parents[2] / "src" / "prophet_agent"


def _compiled(tree: ast.Module) -> list[str]:
    return [t.id for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
            and ast.unparse(n.value.func) == "re.compile" for t in n.targets if isinstance(t, ast.Name)]


def test_no_module_defines_a_pattern_twice():
    twice = {f"{p.relative_to(SRC)}:{name}" for p in SRC.rglob("*.py")
             for name, n in collections.Counter(_compiled(ast.parse(p.read_text(encoding="utf-8")))).items() if n > 1}
    assert not twice


@pytest.mark.parametrize("text", ["the page gave error 404", "ABS SDMX 503 errors", "blocked (HTTP 403)", "status code 429"])
def test_a_server_reply_code_is_not_a_figure(text):
    assert not any(d in grounding._drop_labels(text) for d in ("404", "503", "403", "429"))


def test_a_sum_described_as_a_percentage_is_compared_on_that_scale():
    findings, checked, _ = claim_check.check_calculations(
        [{"quote": "as a percentage of the total it is 45", "expression": "9/20", "stated_result": "45"}])
    assert checked == 1 and findings == []


def _seen(text: str) -> list[dict]:
    return [{"kind": "tool", "tool": "web_fetch", "args": {}, "result": {"note": text}, "error": None}]


@pytest.mark.parametrize("answer", ["No primary source with a dated stance found (ABS trade pages 404).",
                                    "No readable odds found (oddschecker 403, oddsportal 404) [sub-agent a19].",
                                    "The meeting pages return 404; other sources were used.",
                                    "Not retrieved from official sources (consent walls, 404s) [15, 21].",
                                    "The tables could not be read (JavaScript shell and 404s); the path is unknown.",
                                    "Indices unavailable (paywalls / 404s), and primary sources behind paywalls or 404)."])
def test_a_bare_reply_code_the_run_recorded_is_not_a_figure(answer):
    assert grounding.unverified(answer, _seen("HTTP 404 (remembered); HTTP 403"), "Forecast the cash rate") == []


@pytest.mark.parametrize("answer, figure", [("Central banks buy ~400 t/year.", "400"), ("There were 404 homes sold.", "404"),
                                            ("Sales were $404.", "404"), ("Pages 404; and 404 homes were sold.", "404"),
                                            ("Gold traded in the 400s.", "400"), ("There were 404s of homes, 404 in all.", "404")])
def test_a_quantity_is_not_excused_by_a_reply_code(answer, figure):
    assert any(figure in f for f in grounding.unverified(answer, _seen("HTTP 404; HTTP 400"), "Forecast the cash rate"))


def test_a_reply_code_nobody_recorded_still_needs_a_source():
    assert grounding.unverified("The trade pages 404.", _seen("fine"), "Forecast the cash rate")
