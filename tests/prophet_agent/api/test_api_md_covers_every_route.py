"""Every route the API serves is described in API.md, so a person or another agent can drive it from the document alone.

A path is matched after its parameters are normalised (``{id}``, ``$TURN`` and ``<id>`` are the same parameter), so the
method and the spelling of a parameter do not matter here; the method of each route is checked in its own section.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _norm(path: str) -> str:
    path = re.sub(r"\{[^}]+\}", "{}", path)
    path = re.sub(r"\$[A-Za-z_]+", "{}", path)
    path = re.sub(r"<[^>]+>", "{}", path)
    return path.rstrip(".,")


def _served() -> set[tuple[str, str]]:
    app = (ROOT / "src" / "prophet_agent" / "api" / "app.py").read_text(encoding="utf-8")
    return {(m.upper(), _norm(p)) for m, p in re.findall(r'@app\.(get|post|put|patch|delete)\("([^"]+)"', app)}


def _documented() -> set[str]:
    doc = (ROOT / "API.md").read_text(encoding="utf-8")
    return {_norm(p) for p in re.findall(r'(/api/[^\s`"\'\)\]|,;?]+)', doc)}


def test_every_served_route_path_is_in_api_md():
    missing = sorted(route for route in _served() if route[1] not in _documented())
    assert not missing, "routes served but not in API.md: " + ", ".join(f"{m} {p}" for m, p in missing)
