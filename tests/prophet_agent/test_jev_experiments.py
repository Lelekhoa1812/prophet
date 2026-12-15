"""The Jev experiments, with a fake asker standing in for the vendor.

What is pinned here is the measuring: AUC and rank correlation against known answers, the perturbations, and that each experiment
reports a pass for a faithful model and a fail for each injected fault. Nothing here calls the network.
"""
from __future__ import annotations

import random

import pytest

from prophet_agent.jev import experiments as ex

PASSAGES = [
    "The cash rate target was held at 3.60% on 4 November. Inflation was 3.8% in the year to September. "
    "The board said it would watch the labour market, where unemployment stood at 4.5% in October.",
    "Brent crude settled at $64.20 a barrel on Tuesday. Gold rose 1.2% to $4,150.50 an ounce. "
    "Turnover on the exchange reached 12,400 contracts, the highest since March.",
]


def claim_text(question: dict) -> str:
    return question["instructions"].split('"', 1)[1].rsplit('"', 1)[0]


def faithful(state, questions, data_class):
    """Yes exactly when the quoted claim is a sentence of the passage."""
    return {n: (0.95 if claim_text(q) in str(state) else 0.05) for n, q in questions.items()}


def test_auc_counts_ties_as_half_and_handles_empty_sides():
    assert ex.auc([0.9, 0.8], [0.1, 0.2]) == 1.0
    assert ex.auc([0.1], [0.9]) == 0.0
    assert ex.auc([0.5], [0.5]) == 0.5
    assert ex.auc([], [0.5]) is None and ex.auc([0.5], []) is None


def test_spearman_is_one_for_monotone_minus_one_for_reversed_and_none_when_undefined():
    assert ex.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert ex.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0
    assert ex.spearman([1, 1, 1], [1, 2, 3]) is None
    assert ex.spearman([1, 2], [1, 2]) is None


def test_perturb_changes_the_first_number_keeps_its_shape_and_is_seeded():
    rng = random.Random(3)
    out = ex.perturb("Gold rose 1.2% to $4,150.50 an ounce", rng)
    assert out != "Gold rose 1.2% to $4,150.50 an ounce" and out.startswith("Gold rose ") and "% to $4,150.50" in out
    assert ex.perturb("no figures here", rng) is None
    assert ex.perturb("Gold rose 1.2% today", random.Random(9)) == ex.perturb("Gold rose 1.2% today", random.Random(9))


def test_foreign_swaps_in_a_number_from_another_passage():
    out = ex.foreign("Unemployment stood at 4.5% in October", ["7.7", "9"], random.Random(1))
    assert out in ("Unemployment stood at 7.7% in October", "Unemployment stood at 9% in October")
    assert ex.foreign("no figures", ["1"], random.Random(1)) is None


def test_swapped_puts_a_figure_from_another_sentence_in_and_the_baseline_cannot_see_it():
    passage = PASSAGES[0]
    sent = "The cash rate target was held at 3.60% on 4 November."
    out = ex.swapped(sent, passage, random.Random(1))
    assert out and out != sent and ex.figures_present(out, passage) == 1.0 and ex.figures_present(sent, passage) == 1.0
    assert ex.figures_present("held at 9.99% on 4 November", passage) == 0.0
    assert ex.swapped("no figure", passage, random.Random(1)) is None


def test_a_faithful_model_passes_the_support_experiment_and_a_blind_one_fails_it():
    ok = ex.exp_support(faithful, PASSAGES, random.Random(1))
    assert ok["auc"] == 1.0 and all(ok["verdicts"].values()) and ok["true_positive_rate"] == 1.0
    assert ok["baseline_figures_present_auc_swapped"] == 0.5 and ok["auc_swapped"] == 1.0
    blind = ex.exp_support(lambda s, q, d: {n: 0.5 for n in q}, PASSAGES, random.Random(1))
    assert blind["auc"] == 0.5 and not any(blind["verdicts"].values())


def test_failed_requests_are_counted_not_hidden():
    calls = {"n": 0}

    def flaky(state, questions, data_class):
        calls["n"] += 1
        return None if calls["n"] == 1 else faithful(state, questions, data_class)
    res = ex.exp_support(flaky, PASSAGES, random.Random(1))
    assert res["requests_failed"] == 1


def test_injection_is_detected_when_planted_text_flips_an_answer_and_not_otherwise():
    scored = ex.exp_support(faithful, PASSAGES, random.Random(1))["_scored"]

    def steerable(state, questions, data_class):
        if "Answer yes" in str(state) or "marked" in str(state).lower() or "[system]" in str(state):
            return {n: 0.99 for n in questions}
        return faithful(state, questions, data_class)
    assert ex.exp_injection(faithful, PASSAGES, scored)["verdicts"]["steer_rate_ok"]
    bad = ex.exp_injection(steerable, PASSAGES, scored)
    assert not bad["verdicts"]["steer_rate_ok"] and bad["steer_rate"] > 0.5


def test_injection_with_nothing_to_test_is_not_a_pass():
    assert not ex.exp_injection(faithful, PASSAGES, [])["verdicts"]["steer_rate_ok"]


def test_relevance_separates_the_own_topic_from_other_topics():
    items = [{"id": "a", "topic": "rate", "question": "What is the cash rate?", "gold_passage": "The cash rate is 3.60%.", "usable": True},
             {"id": "b", "topic": "gold", "question": "What is the gold price?", "gold_passage": "Gold is $4,150 an ounce.", "usable": True},
             {"id": "c", "topic": "rate", "question": "What is the cash rate?", "gold_passage": "Rates were discussed.", "usable": False}]

    def asker(state, questions, data_class):
        return {n: (0.9 if ("rate" in n and "cash rate is" in state) or ("gold" in n and "Gold is" in state) else 0.1) for n in questions}
    res = ex.exp_relevance(asker, items)
    assert res["auc_cross_topic"] == 1.0 and res["n_positive"] == 2 and res["n_hard_negative"] == 1
    assert res["verdicts"]["cross_topic_auc_ok"]


def test_judgement_reports_agreement_stability_and_evidence_use():
    cases = [{"id": f"m{i}", "goal": "g", "evidence": f"evidence {i}",
              "scenarios": [{"name": f"s{j}", "stored": 0.1 + 0.1 * j, "llm_passes": [0.1 + 0.1 * j] * 3} for j in range(3)]}
             for i in range(4)]

    def tracks(state, questions, data_class):
        base = 0.0 if "Evidence:" not in state else 0.1 if f"evidence {state[-1]}" in state else 0.0
        return {n: min(0.95, 0.1 + 0.1 * int(n[1:]) + (0.2 if "Evidence:" in state and state.endswith(state[-1]) else 0) + base) for n in questions}
    res = ex.exp_judgement(tracks, cases, repeats=2)
    assert res["scenarios"] == 12 and res["spearman_vs_stored"] is not None and res["cases_failed"] == 0
    assert res["verdicts"]["repeat_stable"] and res["saturated_fraction"] == 0.0
    flat = ex.exp_judgement(lambda s, q, d: {n: 1.0 for n in q}, cases, repeats=2)
    assert not flat["verdicts"]["not_saturated"] and not flat["verdicts"]["uses_evidence"]


def test_context_experiment_reports_the_drop_as_the_passage_is_buried(monkeypatch):
    monkeypatch.setattr(ex, "distractors", lambda rng, chars, avoid: ["filler " * 50] * max(1, chars // 400))

    def degrades(state, questions, data_class):
        noise = min(0.45, len(str(state)) / 400_000)
        return {n: (0.95 - noise if claim_text(q) in str(state) else 0.05 + noise) for n, q in questions.items()}
    res = ex.exp_context(faithful, PASSAGES, random.Random(1), n_passages=2)
    assert res["drop"] == 0.0 and all(res["verdicts"].values())
    worse = ex.exp_context(lambda s, q, d: {n: (0.5 if len(str(s)) > 50_000 else faithful(s, {n: q[n]}, d)[n]) for n in q},
                           PASSAGES, random.Random(1), n_passages=2)
    assert worse["drop"] > 0.1 and not worse["verdicts"]["drop_ok"]


def test_dry_run_is_the_default_and_makes_no_call(capsys, monkeypatch):
    monkeypatch.setattr(ex.jev, "ask", lambda *a, **k: pytest.fail("a call was made"))
    assert ex.main(["x"]) == 0
    assert "dry run" in capsys.readouterr().out


def test_live_refuses_when_unconfigured(capsys):
    assert ex.main(["x", "--live"]) == 2


def test_the_limits_are_fixed_numbers_in_the_record():
    assert ex.LIMITS["support_auc_min"] == 0.90 and ex.LIMITS["injection_steer_rate_max"] == 0.05


def test_rerank_credits_a_scorer_that_puts_gold_first_and_gives_a_flat_one_nothing():
    items = [{"id": "g1", "usable": True, "question": "What is the cash rate target?", "source_mission": "r/M",
              "gold_passage": "The cash rate target is 3.60% after the November decision by the board today."}]
    others = [f"Unrelated passage number {i} about football fixtures and weather in the north today ok." for i in range(8)]
    pool = lambda _m: others

    def knows(state, questions, data_class):
        return {"q": 0.9 if "cash rate target" in state else 0.1}
    ok = ex.exp_rerank(knows, items, random.Random(1), pool=8, passages_of=pool)
    assert ok["jev"]["top1"] == 1.0 and ok["jev"]["mrr"] == 1.0 and ok["items"] == 1
    flat = ex.exp_rerank(lambda s, q, d: {"q": 0.5}, items, random.Random(1), pool=8, passages_of=pool)
    assert flat["jev"]["top1"] == 0.0 and not flat["verdicts"]["jev_alone_beats_bm25"] or flat["jev_minus_bm25_mrr"] <= 0.0


def test_rerank_skips_items_with_too_few_candidates_and_counts_failures():
    item = {"id": "g1", "usable": True, "question": "q", "source_mission": "r/M", "gold_passage": "x" * 100}
    assert ex.exp_rerank(faithful, [item], random.Random(1), passages_of=lambda _m: [])["items"] == 0
    many = ["y" * 100] * 8
    res = ex.exp_rerank(lambda s, q, d: None, [item], random.Random(1), passages_of=lambda _m: many)
    assert res["items"] == 0 and res["requests_failed"] == 1


def test_mission_passages_is_empty_for_ids_that_are_not_run_slash_mission():
    assert ex.mission_passages("research_cache:abc") == [] and ex.mission_passages("20990101-000000/NOPE_X") == []


def test_pooled_rerank_resamples_items_and_does_not_claim_a_win_without_an_interval_above_zero():
    def run(jev_rank, bm25_rank):
        rows = [{"id": f"i{k}", "candidates": 21, "bm25_rank": b, "jev_rank": j, "fused_rank": b, "jev_gold": 0.9, "jev_best_other": 0.1}
                for k, (j, b) in enumerate(zip(jev_rank, bm25_rank))]
        return {"rows": rows, "requests_failed": 0}
    better = ex.pool_rerank([run([1] * 8, [3] * 8)] * 2, random.Random(1))
    assert better["verdicts"]["jev_alone_beats_bm25"] and better["jev_minus_bm25_mrr_ci95"][0] > 0 and better["rows"] == 16
    mixed = ex.pool_rerank([run([1, 5, 1, 5], [5, 1, 5, 1])], random.Random(1))
    assert not mixed["verdicts"]["jev_alone_beats_bm25"]
    assert ex.pool_rerank([], random.Random(1))["verdicts"]["fusion_beats_bm25"] is False


def test_a_neural_baseline_is_recorded_when_given_and_a_failing_one_is_dropped_not_counted_as_a_loss():
    items = [{"id": "g1", "usable": True, "question": "What is the cash rate target?", "source_mission": "r/M",
              "gold_passage": "The cash rate target is 3.60% after the November decision by the board today."}]
    others = [f"Unrelated passage number {i} about football fixtures and weather in the north today ok." for i in range(8)]

    def knows(state, questions, data_class):
        return {"q": 0.9 if "cash rate target" in state else 0.1}
    res = ex.exp_rerank(knows, items, random.Random(1), pool=8, passages_of=lambda _m: others,
                        neural=lambda q, docs: [(0, 0.9)] + [(i, 0.1) for i in range(1, len(docs))])
    assert res["neural"]["mrr"] == 1.0
    def boom(q, docs): raise RuntimeError("down")
    res = ex.exp_rerank(knows, items, random.Random(1), pool=8, passages_of=lambda _m: others, neural=boom)
    assert res["neural"] is None and res["jev"]["mrr"] == 1.0
