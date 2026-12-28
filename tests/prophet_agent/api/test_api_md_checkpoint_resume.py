"""API.md names checkpoint and interrupted as unfinished, and documents the resume path."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_api_md_does_not_treat_checkpoint_as_final():
    text = (ROOT / "API.md").read_text(encoding="utf-8")
    assert "Everything else is final" not in text
    assert "`checkpoint`" in text
    assert "`interrupted`" in text
    assert "/resume" in text
