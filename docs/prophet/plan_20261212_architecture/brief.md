# Brief: answer contract and measured checks

## Restated goal
Prophet's checks should stop blocking correct answers and stop needing a new rule after most panel rounds. The way there is to
keep the evidence (every panel mission) and measure every check change against it, then to make the answer's figures, ranges,
probabilities, scenarios and dates typed data that checks read as fields and prose is rendered from. The model evaluator should
judge only what no check covers. Out of scope: replacing the durable loop, the ledger, the NIM transport or the forecasting
maths. Inferred, not stated by the owner: the API and console items are worth planning now but not first. The question that
moves the plan most: which phase comes first (see questions.md).

## Problem
The answer is free text from the model to the person. 107 checks, half reading that text with regular expressions, decide
whether it may leave; a model evaluator re-judges it; neither the verdicts nor the answers are kept. Of 49 fixes since
2026-12-10, 25 repaired a check that blocked a correct answer. Evidence: docs/prophet/ARCHITECTURE_REVIEW_20261212.md.

## Users
- The owner, who reads panel results and decides what the agent may claim.
- A developer agent that repairs rounds and must know whether a change helped.
- A person using the console, who must see what each figure is (forecast, observed, source claim, synthetic).

## Goals
- A check change is measured against every kept panel answer before it ships.
- The verdicted text is the delivered text.
- The evaluator never contradicts a check's verdict.
- Range, total, probability and scenario claims are typed fields, checked without reading prose.
- A continue after a code change keeps the recorded gate verdicts.

## Non-goals
- A rewrite of the goal loop in one step.
- Changing the 15 % improvement bar, the judgement caps or the locked decisions in ARCHITECTURE.md.
- Deploying the API beyond the owner's machine.

## Sources
- docs/prophet/ARCHITECTURE_REVIEW_20261212.md (this review, with the measured evidence).
- docs/prophet/AGENT_PLATFORM_MISSION_18.md (round log, fixes since 2026-12-10).
- docs/prophet/GAP_ANALYSIS_20261211.md (earlier defects D1 to D12).
- data/panel_loop/rounds.jsonl (314 rounds).
- Three read-only audits of 2026-12-12 (runtime, API, console), kept outside the repository.

## Size and risk
An initiative with six epics. The corpus, delivered-text and check-error epics are small and low risk. The evaluator and typed
answer epics change model-facing contracts and must be measured on the corpus before the panel uses them. The gate ledger epic
touches replay and must keep stored missions replayable.
