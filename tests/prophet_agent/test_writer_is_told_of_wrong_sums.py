"""Sums the arithmetic check found wrong are told to the writer, not only to the judge (31 December 2026).

Motivation: of the 7 real faults in the panel's refused answers of 30 and 31 December, 3 were wrong sums (a bound, a blend, a
slope). The checker's findings reached the judge only, so the writer could repeat them.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from prophet_agent import prompts
from prophet_agent.runtime import goal as g
from prophet_agent.runtime.store import Store

SUM = {"kind": "calculation", "quote": "about $150 a month", "detail": "The answer gives 150 for: 'about $150 a month'. The "
       "expression (3687 - 4740) / 11 gives -95.7273."}
CLAIM = {"kind": "claim", "quote": "x", "detail": "Cited FRED: 'x' is not found in the passages."}


@pytest.fixture()
def ctx(tmp_path):
    store = Store(tmp_path / "s.sqlite")
    yield SimpleNamespace(store=store, mission_id=store.create_mission("g", {}))
    store.close()


def _check(ctx, idx, key, findings):
    ctx.store.finish_step(ctx.mission_id, idx, f"claimcheck:{key}", {"v": {"status": "ok", "findings": findings}})


def test_the_writer_is_told_what_the_newest_check_recomputed(ctx):
    assert g._sum_facts(ctx) == ""
    _check(ctx, 300_000, "d0:2", [SUM, CLAIM])
    facts = g._sum_facts(ctx)
    assert "gives -95.7273" in facts and "not found in the passages" not in facts and "can be wrong" in facts
    assert "-95.7273" in g._compose_messages("g", [], g.Memo(), "", "a draft", ctx=ctx)[1]["content"]
    _check(ctx, 500_000, "d0:4", [CLAIM])
    assert g._sum_facts(ctx) == "", "a newer check without a wrong sum replaces the older one"


def test_the_checker_is_asked_for_bounds_blends_and_average_changes():
    text = prompts.current("checker").text
    assert "bound" in text and "blend" in text and "average change" in text


def test_a_sub_agents_check_never_speaks_for_the_leads_draft(ctx):
    _check(ctx, 700_000, "d0:9", [])
    _check(ctx, 70_000_200_000, "d1.a3:4", [SUM])
    assert g._sum_facts(ctx) == ""
    _check(ctx, 800_000, "final:d0:10", [SUM])
    assert "-95.7273" in g._sum_facts(ctx)
