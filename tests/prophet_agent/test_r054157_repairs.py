"""Round 20261211-054157 (SPX): a table row cut from its value, and an indicator reading read as a Brier score."""
from __future__ import annotations

from prophet_agent.research.passages import split_passages
from prophet_agent.runtime import contracts as C


def test_a_window_over_a_table_ends_at_a_row_so_each_row_keeps_its_value():
    rows = [f"| {m} 2027 | {19 + i * 0.37:.2f} |" for i, m in enumerate(
        ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October"])]
    table = "Cboe VIX futures settlement prices:\n| Contract expiration | VIX futures price |\n|---|---|\n" + "\n".join(rows)
    passages = split_passages(table, size=200, overlap=60)
    assert len(passages) > 1
    for p in passages:
        assert p.text.rstrip().endswith("|"), p.text                     # no window ends on "| August 2027 |" alone
        assert p.text.lstrip().startswith(("|", "Cboe")), p.text
    # every row is whole in some passage
    assert all(any(r in p.text for p in passages) for r in rows)


def test_prose_windows_still_end_at_a_space():
    text = " ".join(f"word{i}" for i in range(400))
    for p in split_passages(text, size=200, overlap=40):
        assert not p.text.endswith("wor")
        assert len(p.text) <= 200


def test_an_indicator_reading_before_a_brier_skill_is_not_a_brier_score():
    obs = [{"kind": "tool", "tool": "recession_probability", "args": {}, "result": {"ok": True},
            "full": {"brier_skill": 0.109}}]
    line = "US recession within 12 months: 11.4% probability (model, NFCI reading -0.422, Brier skill +0.109), -15% shift."
    assert C._scores_match(line, obs) == []
    # a misquoted score is still caught, whether it follows its name or is named after it in the same clause
    assert C._scores_match("Recession model (Brier skill 0.31).", obs)
    assert C._scores_match("The model scored 0.31 on Brier skill.", obs)


def test_a_probability_cap_written_as_a_decimal_is_not_a_withheld_total():
    """Round 20261211-062238 (GOLD bdb21dbe): "capped judgements (max 0.10 each, 0.25 total)" read as the gold price's total."""
    from prophet_agent.runtime import grounding
    line = ("- The scenario probabilities are capped judgements (max 0.10 each, 0.25 total) because no market contracts "
            "price the exact events;")
    assert grounding.claimed_totals(line) == []
    assert grounding.claimed_totals("The 24-month total is 4,812 dollars.")              # a real total is still found
    assert grounding.claimed_totals("Over the year the total comes to 0.25 million ounces.")  # no probability in the line
