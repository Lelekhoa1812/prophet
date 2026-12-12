# Epic: Typed claims in the answer

Covers: CAP-06

## Story S-typed-1: Answer object and contracts module
Status: draft
Verify: the schema module imports nothing from runtime or tools (an import test), and a stored verified answer converts to the object and renders back to text the figure check passes.

## Story S-typed-2: Ranges and totals as claims
Status: draft
Verify: answer_total_withheld and the range checks read claim fields; the four stored answers that needed repairs to answer_total_withheld pass, and a horizon total still blocks.

## Story S-typed-3: Probabilities with their source as claims
Status: draft
Verify: market_probability_traced and model_probability_traced compare claim fields with the stored market and model steps; the rounds 160928 and 150513 answers replay to the same verdicts with no regular expression over prose.

## Story S-typed-4: Rendered prose carries no untyped number
Status: draft
Verify: a check confirms every number in the rendered prose is a slot; a test with a free number in connective text is refused.
