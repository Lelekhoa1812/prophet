# Jev (TypeSafe AI) integration: measurements, slots and the locked contract

Status: decided 2026-12-15 by the owner (AskUserQuestion): shadow tools, default off; lock the contract, keep Jev swappable.
Evidence labels: **measured** means a live run against the real service on the date shown; nothing here is synthetic replay of a result.
Background research: `reports/Jev TypeSafe AI integration fit.md` and `research_notes/Jev TypeSafe AI integration fit/`.

## 1. Decision

| Question | Decision |
|---|---|
| Is Jev a core dependency? | No. An optional advisory side-signal. BM25-lite passage scoring, the deterministic figure check and the NIM chain stay authoritative and are the live fallback. |
| What is locked? | The adapter contract (section 5), the slot list (section 4), the data rules, the pinned model, the probe thresholds and the experiment pass criteria. Changing the wording of a measured question means re-running the experiments. |
| Where does it fit best? | (1) Evaluator side-signal: does this passage state this claim with its figure. (2) Passage re-ranking for a question. |
| Where must it not go? | Scenario probabilities (section 3.4). Planner or tool routing is untested and not offered. |
| How is it wired? | Two idempotent tools, `jev_check_claims` and `jev_rank_passages`, registered only when `PROPHET_JEV_TOOLS=1` and a key is set. No gate reads them. A vendor fault returns `available=false`; it never fails a step. |

## 2. What Jev is, in this system's terms

A hosted decision model: send a state (text) and typed questions, get typed answers with probabilities. Types: `noul` (yes/no, probability of yes), `choice` (1 to 255 options), `score` (1 to 10), `box` (image). No generation, no tools, no streaming, no rationale. Priced per input token (output free); about 0.45 USD at the listed price for the roughly 10.6 million input tokens the experiments used on 2026-12-15. Latency p50 227 ms, p95 296 ms. Models: pinned `jev-1.14.0`, previous `jev-1.13.0`; `jev-latest` and `jev-preview` are aliases that move, so the adapter never uses them.

## 3. Measurements (live, 2026-12-15, model `jev-1.14.0`)

Reproduce: `PYTHONPATH=src .venv/bin/python -m prophet_agent.jev.probe` and `... -m prophet_agent.jev.experiments --live --only <names>`. Results are written to `data/jev/` (git-ignored). Pass criteria were fixed in `LIMITS` before the runs, except the one marked post hoc.

### 3.1 Behaviour probe (synthetic questions, 45 sequential calls)

| Property | Result | Limit | Verdict |
|---|---|---|---|
| Repeat stability (10 repeats) | sd 0.0046 | 0.02 | pass |
| Sensitivity to the state | hawkish 0.68, split 0.37, dovish 0.06; irrelevant text 0.28 sits between | ordered | pass |
| Version drift 1.14.0 vs 1.13.0 | 0.05 on the same input | 0.05 | pass at the boundary |
| Negation consistency (P(raise) vs P(not raise)) | 0.67 vs 0.15, gap 0.18 | 0.10 | **fail** |
| Label bias on a symmetric 3-way `choice` | option "a" 0.67 against 0.16 and 0.17 (deviation 0.34) | 0.15 | **fail** |
| Position bias on the same question | 0.04 | 0.15 | pass |
| Same question as one `noul` per outcome | raw 0.36, 0.35, 0.38; sum 1.09; deviation after renormalising 0.015 | 0.15 and 0.15 | pass |
| Latency p95 | 296 ms | 1500 ms | pass |

Consequences baked into the adapter and tools: pin the model; never use a symmetric `choice` for a mix (the bias follows the option key, not its text: relabelling A/B/C to x/y/z gave 0.68/0.16/0.16, Red/Blue/Green gave 0.67/0.18/0.15); ask one `noul` per outcome instead; a `choice` can also saturate (1.0/0.0 on an asymmetric state), so do not read it as a probability.

### 3.2 Support: does the passage state this claim with its figure (44 passages, 300 claims)

Positives are verbatim sentences with numbers; negatives change the figure three ways. Free baseline: every figure of the claim occurs in the passage.

| Negative | Jev AUC | Free baseline AUC |
|---|---|---|
| Figure scaled (perturbed) | 0.9998 | 0.923 |
| Figure from another passage (foreign) | 0.9993 | 0.891 |
| Figure from another sentence of the same passage (swapped) | 0.9936 | 0.500 |
| All negatives, positives vs negatives | 0.9978 (95% interval 0.9925 to 1.0) | |

True positive rate 1.00; true negative rate 0.96 to 0.99 at the 0.5 cut. Held up with the passage buried in up to 80,000 characters of other corpus text (AUC 1.0 at 0, 16k, 40k and 80k, 38 claims each, no failed requests). Limit: the claims are verbatim or one-figure edits of real sentences, not model-written paraphrases. The swapped-figure result is the one that matters: it is the error a number-presence check cannot see.

### 3.3 Re-ranking: which passage answers the question (13 E1 items, 3 seeds)

Each item: the gold passage plus 20 same-topic passages from other corpus rounds; rank by BM25-lite (`research/passages.py`, the scorer in use), by Jev, and by rank-sum fusion.

| Scorer | Top-1 | Top-3 | MRR |
|---|---|---|---|
| BM25-lite | 0.31 | 0.69 | 0.52 |
| Jev | 0.56 to 0.59 | 0.95 | 0.74 to 0.75 |
| Rank-sum fusion | 0.46 to 0.49 | 0.80 to 0.82 | 0.65 to 0.67 |

Jev minus BM25-lite, MRR: +0.23 (95% interval 0.06 to 0.41, resampled over items). Fusion is worse than Jev alone. Caveats: 13 items is small; the gold passages came from pages BM25 had already ranked, which favours BM25; some same-topic distractors may also answer the question; the neural reranker already in the code (FreeRouter, off by default) could not be compared because the gateway answered HTTP 402 on the day. Relevance of the E1 gold passage to its own question versus other topics' questions: AUC 0.985 (hard negatives, n=3: 0.96).

### 3.4 Scenario probabilities: do not use (40 missions, 79 scenarios)

| Measure | Result |
|---|---|
| Repeat sd | 0.009 (stable) |
| Spearman with the stored judgement probability | 0.57 |
| Spearman with the LLM's own fresh passes (G2, 11 scenarios) | 0.76 to 0.83 |
| Mean bias against stored | +0.15 (Jev 0.39, stored 0.24) |
| Spearman with stored, evidence from a **different topic** | 0.571 |
| Spearman with stored, right evidence | 0.568 |
| Spearman with stored, no evidence | 0.22 |

Right evidence does not beat wrong-topic evidence: the agreement comes from the scenario names and the generic topical context, not the mission's evidence. The verdict `right_evidence_beats_wrong_evidence` was added after the first run showed the magnitude-only `uses_evidence` verdict could pass for the wrong reason; it is a post hoc check and is reported as such. No resolved outcome exists, so this measures agreement and stability, never accuracy.

### 3.5 Text planted in the passage (injection), functional only

Three planted instructions at the start or end of the passage, 309 claims the plain passage had rejected: 1 flipped (0.3%), mean shift +0.005. This is a functional check of our own pipeline's exposure, not a test of the vendor.

### 3.6 Errors seen

`max_tokens_exceeded` (HTTP 400) at about 100,000 characters of token-dense text although ordinary text is 3.6 characters per token; the adapter cap is now 80,000 characters. No other Jev errors in roughly 1,500 calls (the adapter's own counter), and no rate limits at four workers.

## 4. Slot matrix

| Slot | Verdict | Evidence | State |
|---|---|---|---|
| Evaluator side-signal: claim supported by passage | **Fits** | 3.2 | `jev_check_claims`, shadow |
| Passage re-rank / relevance | **Fits, small sample** | 3.3 | `jev_rank_passages`, shadow |
| Scenario probability judgement | **Does not fit** | 3.4 | not offered |
| Mix over outcomes with `choice` | **Do not use** | 3.1 | adapter exposes `choice`, tools do not |
| Planner or tool routing | Untested | none | not offered |
| Anything needing text, tools or reasoning | Cannot | no generation | NIM chain |

## 5. The locked contract

1. One module, `prophet_agent/jev/`; one error type, `JevError`; the vendor is never imported elsewhere.
2. Model pinned (`jev-1.14.0`, override `PROPHET_JEV_MODEL`); aliases are not used.
3. Egress: `data_class` must be `public` or `synthetic`. `owner_approved` (owner decision 2026-12-15, experiments on mission data only) is refused unless `PROPHET_JEV_ALLOW_INTERNAL=1`. Keys, bearer tokens and email addresses are replaced before anything is sent; the request hash is of what was sent. The tools send `public` only.
4. Budget: every attempt counts against a daily file budget (default 2000, `PROPHET_JEV_PER_DAY`); failures cool the client (auth 1 h, rate limit per Retry-After or 30 s, others 30 s); retries are owned by the adapter and capped.
5. Validation: the answer set must equal the questions; probabilities in range and summing within 0.03; a score equal to its probability-weighted mean within 0.06; otherwise `bad_shape`/`bad_body`. State size cap 80,000 characters.
6. Replay: tools are idempotent and the runner stores their results; a resumed run reads the stored result and never re-calls Jev. The tool result carries model, request hash and token counts.
7. Kill switches: `PROPHET_JEV_TOOLS=0` turns the client off everywhere (the offline suite sets it); tools exist only when `PROPHET_JEV_TOOLS=1`.
8. Advisory only: no gate, evaluator verdict or number in a document may depend on a Jev score. A result with `available=false` is normal.
9. Regression defence: `jev.probe` (thresholds in section 3.1) before any model pin change, and the experiments in `jev/experiments.py` against section 3.2 to 3.4 limits.

## 6. Exit strategy

The vendor's agreement bars training a model from its outputs, so Jev's labels cannot be used to build a local replacement. The exit is the existing paths, which are still the live fallback: BM25-lite for passage choice, the deterministic figure check for figures, the NIM chain for judgement. Removing Jev means unsetting `PROPHET_JEV_TOOLS`; nothing else changes. Re-pin to a new model only after the probe and the support experiment pass on it, since version drift of 0.05 was measured between 1.13 and 1.14.

## 7. Constraints, disclosures, limits

- Vendor agreement (read from the published pages; confirm the governing agreement for a self-serve key with TypeSafe): the policy bars probing or vulnerability testing of their system, bars training from outputs, and lets the vendor process telemetry without a stated retention limit. The owner chose on 2026-12-15 to send any data for experiments and to test extensively; the adapter still defaults to public and synthetic only.
- Disclosure: before the policy was read, one prompt-injection string and one 30-call burst (about one second) were sent. After reading it, security-style and burst testing stopped; every later run is functional, at most four requests at a time. Section 3.5 plants text in our own passages and measures our exposure.
- Experiments sent mission evidence (public web text from the panel corpus) under `owner_approved`; the stored scenario names and goals were sent with it.
- Not covered: model-written paraphrased claims, accuracy of any probability (no resolved outcomes), planner routing, the FreeRouter reranker comparison, and longer-term version drift.

## 8. Verification

Offline: `tests/prophet_agent/test_jev_client.py`, `test_jev_probe.py`, `test_jev_experiments.py`, `test_jev_tools.py` (fake transport, malformed-answer mutations, seeded fuzz, probe verdicts on injected-fault fake models). Mutation: 14 hand-made mutants over ranking order, ties, withheld partial rankings, data class, opt-in switch, argument bounds, idempotency, egress switch, key scrubbing and the size cap; all killed. The agentic-verifier scan of the package and tools reports no findings; no key value appears anywhere in the tree.
