"""The section headers the loop appends to an answer after the evaluator's verdict, from the stored results.

Moved out of goal.py (2026-12-15, architecture review 3.3) so the list of appended sections is read in one place. The
behaviour is unchanged: a section is named only when its builder returns text, and one that cannot be built is not promised.
"""
from __future__ import annotations

from prophet_agent.runtime import contracts, driver_quality, league_table, market_block, monthly_path, scan_table


def code_sections(history: list[dict], goal: str) -> list[str]:
    """The sections the loop appends to the answer after the evaluator's verdict, by their headers."""
    from prophet_agent.runtime import league_table, market_block, monthly_path, scan_table
    out = []
    for header, make in ((league_table.HEADER, lambda: league_table.table_markdown(history)),
                         (monthly_path.HEADER, lambda: monthly_path.derived_markdown(history, goal)),
                         (scan_table.HEADER, lambda: scan_table.table_markdown(history)),
                         (market_block.HEADER, lambda: market_block.table_markdown(history)),
                         (driver_quality.HEADER, lambda: driver_quality.view_block(history, goal)),
                         ("Accuracy check (computed from the stored backtest)", lambda: contracts.trust_statement(history))):
        try:
            if make():
                out.append(header)
        except Exception:                          # noqa: BLE001 - a section that cannot be built is not promised
            continue
    return out
