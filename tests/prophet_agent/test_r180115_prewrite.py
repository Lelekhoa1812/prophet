"""Round 20261211-180115 (AURATE e699818c): a pre-written answer with figures no call printed is rewritten once before it is judged.

Five pre-written answers in a row held "Energy index 112.3, Metals 118.5", which no call printed. Each pre-write started from the
same draft knowing nothing of the evaluator's refusal, so the mission stalled partial.
"""
from __future__ import annotations

from prophet_agent.runtime import goal


class _Store:
    def tool_results(self, mission_id, tool):
        return []


class _Ctx:
    lane = "worker"
    mission_id = "m1"

    def __init__(self):
        self.steps: list[str] = []
        self.store = _Store()

    def step(self, name, fn):
        self.steps.append(name)
        return fn(self)


class _Brain:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    def write(self, messages):
        self.seen.append(messages)
        return self.replies.pop(0)


HISTORY = [{"kind": "tool", "tool": "download_web_data", "args": {},
            "result": {"rows": 436, "last": {"date": "2026-11-30", "value": 3.85}}}]
GOAL = "Forecast Australia's cash rate target."


def test_an_unsupported_figure_is_rewritten_once_and_the_rewrite_is_used():
    ctx = _Ctx()
    brain = _Brain(["The cash rate stands at 3.85. Energy index 112.3, Metals 118.5.",
                    "The cash rate stands at 3.85. Commodity prices were read but not printed."])
    out = goal._prewrite(ctx, brain, "d0", 3, GOAL, HISTORY, goal.Memo(), "", "draft text", "2026-12-11")
    assert out == "The cash rate stands at 3.85. Commodity prices were read but not printed."
    assert ctx.steps == ["precompose:d0:3", "precomposefix:d0:3"]
    told = brain.seen[1][-1]["content"]
    assert "112.3" in told and "118.5" in told and "Energy index 112.3" in told   # the composer rewrites its own text


def test_a_supported_answer_is_not_rewritten():
    ctx = _Ctx()
    brain = _Brain(["The cash rate stands at 3.85."])
    out = goal._prewrite(ctx, brain, "d0", 1, GOAL, HISTORY, goal.Memo(), "", "draft text", "2026-12-11")
    assert out == "The cash rate stands at 3.85." and ctx.steps == ["precompose:d0:1"]


def test_an_empty_rewrite_keeps_the_first_answer_for_the_evaluator():
    ctx = _Ctx()
    brain = _Brain(["Energy index 112.3.", "  "])
    out = goal._prewrite(ctx, brain, "d0", 2, GOAL, HISTORY, goal.Memo(), "", "draft text", "2026-12-11")
    assert out == "Energy index 112.3."


def test_a_range_price_no_liquid_row_carries_is_taken_out_not_replaced():
    # Round 20261211-180115 (SPX 84f395fb): the 2027 bin's 12.0% is a thin row of an event whose prices do not add up.
    from prophet_agent.runtime import contracts
    y26 = {"title": "S&P close price end of 2026?", "url": "https://kalshi.com/markets/kxinxy#KXINXY-26DEC31H1600",
           "coherent": True, "markets": [{"label": "7,200 to 7,399.99", "yes": 0.225, "thin": False},
                                         {"label": "6,800 to 6,999.99", "yes": 0.19, "thin": False},
                                         {"label": "8,000 to 8,199.99", "yes": 0.015, "thin": False}]}
    y27 = {"title": "S&P 2027 year end price range", "url": "https://kalshi.com/markets/kxinxy#KXINXY-27DEC31H1600",
           "coherent": False, "markets": [{"label": "8,400 to 8,599.99", "yes": 0.12, "thin": True},
                                          {"label": "7,800 to 7,999.99", "yes": 0.115, "thin": False}]}
    history = [{"kind": "tool", "tool": "prediction_markets", "result": {"events": [y26, y27]},
                "full": {"as_of": "2026-12-11", "events": [y26, y27]}}]
    text = ("**Markets view**: The Kalshi market prices S&P 500 year-end 2026 in bands (e.g., 7,200-7,399.99 (22.5%), "
            "6,800-6,999.99 (19.0%)) and 2027 year-end at 8,400-8,599.99 (12.0%); directions broadly agree over 2027.")
    before = [c for c in contracts.check_answer(text, history) if c["name"] == "answer_market_price"]
    assert before and not before[0]["ok"]
    fixed = contracts.fix_market_quotes(text, history)
    assert "12.0%" not in fixed and "8,400-8,599.99 (thinly traded; no price quoted)" in fixed
    assert "7,200-7,399.99 (22.5%)" in fixed and "6,800-6,999.99 (19.0%)" in fixed
    assert [c for c in contracts.check_answer(fixed, history) if c["name"] == "answer_market_price" and not c["ok"]] == []


def test_the_write_up_after_refused_finishes_is_rewritten_without_unprinted_figures():
    # Round 20261211-222220 (GOLD ddd83c1e): the write-up composed afresh put back "106.2" and "694".
    ctx = _Ctx()
    brain = _Brain(["The cash rate stands at 3.85.  Dollar index 106.2."])
    out = goal._without_unverified(ctx, brain, "composeloopfix:d0:9", GOAL, HISTORY, goal.Memo(), "",
                                   "The cash rate stands at 3.85. Dollar index 106.2; buying 694t.", "2026-12-11")
    assert ctx.steps == ["composeloopfix:d0:9"] and "694" in brain.seen[0][-1]["content"]
    assert out == "The cash rate stands at 3.85.  Dollar index 106.2."    # one rewrite; what it still holds is the check's


def test_saved_scan_break_dates_ground_an_answer_whose_printed_output_was_cut(tmp_path, monkeypatch):
    # Round 20261211-222220 (GOLD ddd83c1e): out/scan.json held four breaks; the printed output was cut after the first.
    import json
    from prophet_agent.runtime import grounding
    from prophet_agent.sandbox import runner
    run = tmp_path / "r1" / "out"
    run.mkdir(parents=True)
    breaks = [{"at": f"{d} 00:00:00"} for d in ("1979-05-01", "2009-11-01", "2020-04-01", "2025-02-01")]
    (run / "scan.json").write_text(json.dumps({"findings": [{"id": "changepoints.level_shift", "severity": "minor",
                                                             "evidence": {"breaks": breaks}}]}))
    monkeypatch.setattr(runner, "SANDBOX_ROOT", tmp_path)
    hist = [{"kind": "tool", "tool": "sandbox_python",
             "result": {"run_id": "r1", "outputs": ["out/scan.json"], "stdout": 'level shifts: {"breaks": [{"at": "1979-05-01 00:00:00", "shift...'}}]
    text = "The scan flagged level shifts at 1979-05-01, 2009-11-01, 2020-04-01 and 2025-02-01."
    assert grounding.unverified(text, hist, "Forecast gold.", "2026-12-11") == []
    other = "The scan flagged level shifts at 1979-05-01, 2009-11-01 and 2011-03-01."
    assert grounding.unverified(other, hist, "Forecast gold.", "2026-12-11") == ["2011-03-01"]


def test_the_composer_is_given_the_saved_scan_break_dates(tmp_path, monkeypatch):
    # Rounds 20261211-162152 and 20261212-013330 (AURATE): "a regime change in 2020 were detected by the scan" where the scan's
    # breaks were 1992, 2008, 2013 and 2023.
    import json
    run = tmp_path / "r1" / "out"
    run.mkdir(parents=True)
    breaks = [{"at": f"{d} 00:00:00"} for d in ("2023-02-28", "1992-04-30", "2008-12-31", "2013-08-31")]
    (run / "scan.json").write_text(json.dumps({"findings": [{"id": "changepoints.level_shift", "severity": "minor",
                                                             "evidence": {"breaks": breaks}}]}))
    monkeypatch.setattr(goal, "SANDBOX_ROOT", tmp_path)
    hist = [{"kind": "tool", "tool": "sandbox_python", "result": {"run_id": "r1", "outputs": ["out/scan.json"]}}]
    assert goal._scan_break_dates(hist) == ["1992-04-30", "2008-12-31", "2013-08-31", "2023-02-28"]
    msgs = goal._compose_messages(GOAL, hist, goal.Memo(), "", "draft", ctx=_Ctx())
    text = " ".join(m["content"] for m in msgs)
    assert "1992-04-30, 2008-12-31, 2013-08-31, 2023-02-28" in text and "do not attribute it to the scan" in text
    assert goal._scan_break_dates([]) == []
