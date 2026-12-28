"""API.md names checkpoint and interrupted as unfinished, and documents the resume path."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_api_md_does_not_treat_checkpoint_as_final():
    text = (ROOT / "API.md").read_text(encoding="utf-8")
    assert "Everything else is final" not in text
    assert "`checkpoint`" in text
    assert "`interrupted`" in text
    assert "/resume" in text


def test_api_md_says_a_start_503_after_create_keeps_the_idempotency_key():
    text = (ROOT / "API.md").read_text(encoding="utf-8")
    assert "A request that was refused (`422`, `429`, `503`) does not use its key" not in text
    assert "after the turn or mission was created" in text
    assert "returns the first id" in text
