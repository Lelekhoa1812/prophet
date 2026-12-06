"""Analyst skills: short playbooks the planner reads on demand, not in the planner prompt.

Motivation vs Logic
Motivation: the planner prompt must stay short, but a principal analyst's how-to knowledge (decision rules, thresholds,
anti-patterns) is long. Each skill is one markdown file with a two-line front matter. The planner sees the names and
one-line summaries cheaply, and reads a single body only when it needs it (progressive disclosure).
Logic: files are named by slug and parsed the same way every time. ``read_skill`` returns the body with the front matter
removed. An unknown name raises KeyError listing the valid names, so a typo is corrected, not guessed.
"""
from __future__ import annotations

from pathlib import Path

SKILLS_DIR = Path(__file__).parent


def _parse(path: Path) -> tuple[dict[str, str], str]:
    """Front matter (``key: value`` lines up to the first blank line) and the body after it."""
    lines = path.read_text(encoding="utf-8").split("\n")
    meta: dict[str, str] = {}
    i = 0
    while i < len(lines) and lines[i].strip():
        key, _, value = lines[i].partition(":")
        meta[key.strip()] = value.strip()
        i += 1
    return meta, "\n".join(lines[i:]).strip()


def _index() -> dict[str, tuple[dict[str, str], Path]]:
    out: dict[str, tuple[dict[str, str], Path]] = {}
    for path in sorted(SKILLS_DIR.glob("*.md")):
        meta, _ = _parse(path)
        out[meta.get("name", path.stem)] = (meta, path)
    return out


def _aliases(meta: dict[str, str]) -> list[str]:
    return [a.strip() for a in meta.get("aliases", "").split(",") if a.strip()]


def canonical(name: str) -> str | None:
    """The current id of a skill named by its id or by an old id kept in ``aliases`` (Mission 16 renamed the kebab ids,
    such as ``choose-model-by-backtest``, to snake_case ids of at most three words, such as ``choose_model``; stored
    messages, ledgers and links keep the old ones). None for a name that is neither."""
    index = _index()
    if name in index:
        return name
    for key, (meta, _) in index.items():
        if name in _aliases(meta):
            return key
    return None


def list_skills() -> list[dict]:
    """Every skill as {name, title, summary, aliases}, sorted by name."""
    return [{"name": name, "title": meta.get("title") or name.replace("_", " ").capitalize(),
             "summary": meta.get("summary", ""), "aliases": _aliases(meta)} for name, (meta, _) in _index().items()]


def read_skill(name: str) -> str:
    """The body of one skill (front matter removed), by id or old id. KeyError lists the valid names for an unknown one."""
    index = _index()
    key = canonical(name)
    if key is None:
        raise KeyError(f"unknown skill {name!r}; valid names: {', '.join(sorted(index))}")
    return _parse(index[key][1])[1]


__all__ = ["SKILLS_DIR", "canonical", "list_skills", "read_skill"]
