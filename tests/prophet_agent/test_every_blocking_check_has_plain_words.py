"""A person whose answer is marked partial is told which check did not pass, in words, never "a required check".

Run of 30 December 2026: an inflation answer was marked partial because it stated a forecast no tool had produced, and the
person read only "a required check did not pass"."""
import ast
from pathlib import Path

from prophet_agent.api.outcome import CHECK_PLAIN

CONTRACTS = Path(__file__).resolve().parents[2] / "src/prophet_agent/runtime/contracts.py"


def _blocking_names() -> set[str]:
    """Names of checks that can fail and block: every _check call that is not only advice and not always passing."""
    names = set()
    for node in ast.walk(ast.parse(CONTRACTS.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_check" and len(node.args) > 2):
            continue
        name, ok = node.args[0], node.args[1]
        severity = node.args[3] if len(node.args) > 3 else None
        if not isinstance(name, ast.Constant) or (isinstance(ok, ast.Constant) and ok.value is True):
            continue
        if not (isinstance(severity, ast.Constant) and severity.value in ("warn", "note")):
            names.add(name.value)
    return names


def test_every_blocking_check_is_worded():
    assert sorted(_blocking_names() - set(CHECK_PLAIN)) == []


def test_the_words_are_short_and_name_no_internal_identifier():
    for name, words in CHECK_PLAIN.items():
        assert 10 < len(words) <= 110 and "_" not in words and words[0].islower(), name
