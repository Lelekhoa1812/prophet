"""Live NIM probes (NIM.md §8). Prints statuses, timings and validity only: never keys, never generated text.

    PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe keys              # one 1-token call per key
    PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models            # claim schema, thinking off
    PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models --thinking  # also thinking on (slow, 25-60 s each)
    PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe schemas --provider matilda
                                                                                  # every schema the platform sends, one call each

``--provider NAME`` points any of them at another provider (default: NIM). ``schemas`` exists because a vendor's schema decoder
can refuse a keyword that only one platform schema uses (Matilda and the planner's two if/then rules under allOf, 2026-12-04):
a toy schema passes, and the first mission fails at step one. A row says whether the call needed the plain-JSON fallback.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from .errors import NimError, SchemaViolation
from .transport import DEFAULT_CHAIN, NimClient
from .schema import validate

PROBE_BUDGET_S = 240.0            # per model, per probe run: a probe never waits out the provider's half-hour rate limit
KEY_OK_STATUSES = (200, 429)      # 429 means the key is valid and cooling, not refused


class ProbeTimeout(NimError):
    """A model probe used up its own budget while waiting for an answer."""

CLAIM_PROMPT = [
    {"role": "system", "content": "Extract factual claims from the text. Use only what the text says."},
    {"role": "user", "content": "The warehouse ships 40 pallets a day. Stock nearing expiry is cleared in 14 days."},
]
CLAIM_SCHEMA = {
    "type": "object",
    "properties": {"claims": {"type": "array", "minItems": 1, "maxItems": 3, "items": {
        "type": "object",
        "properties": {"claim": {"type": "string"},
                       "confidence": {"type": "string", "enum": ["low", "medium", "high"]}},
        "required": ["claim", "confidence"],
    }}},
    "required": ["claims"],
}


def probe_keys(client: NimClient) -> list[dict]:
    return [client.probe(slot) for slot in range(1, len(client.keys) + 1)]


def keys_ok(rows: list[dict]) -> bool:
    """Every key reached the service and was not refused. A key that is cooling (429) is still valid."""
    return all(row["error"] is None and row["status"] in KEY_OK_STATUSES for row in rows)


def _budget_checkpoint(client: NimClient, limit: float):
    """A checkpoint the transport calls while it waits. It stops the probe once its own budget is spent, on the client's
    clock, so a rate-limit wait cannot hold the probe for longer than ``limit``."""
    deadline = client.clock() + limit

    def checkpoint() -> None:
        if client.clock() >= deadline:
            raise ProbeTimeout(f"no answer within {limit:.0f}s")
    return checkpoint


def platform_schemas() -> dict[str, dict]:
    """Every response schema the platform sends to a model, by the name it is sent under. Imported here, not at module level:
    the runtime imports the transport, and a probe must not make that a cycle."""
    from ..research import chart_vision, text_figures
    from ..runtime import goal, questions
    return {"plan": goal.PLAN_SCHEMA, "plan_nested": goal.PLAN_SCHEMA_NESTED, "eval": goal.EVAL_SCHEMA,
            "sub_eval": goal.SUB_EVAL_SCHEMA, "questions": questions.QUESTIONS_SCHEMA,
            "text_figures": text_figures.PROPOSAL_SCHEMA, "chart_axes": chart_vision.PROPOSAL_SCHEMA}


SCHEMA_PROMPT = [{"role": "user", "content": "Fill the JSON for the schema with plausible minimal values. Topic: a monthly gold "
                                              "price forecast. Keep every text field short."}]


def probe_schemas(client: NimClient, models: tuple[str, ...] | list[str] | None = None, *,
                  schemas: dict[str, dict] | None = None) -> list[dict]:
    """One schema-bound call per platform schema on the first model that answers. A row says whether the reply passed the local
    check and whether the call fell back to plain JSON mode (``fell_back``): that is a schema this vendor's decoder refuses."""
    rows = []
    chain = list(models or client.chain or DEFAULT_CHAIN)
    for name, schema in (schemas or platform_schemas()).items():
        started = time.monotonic()
        row: dict = {"schema": name, "model": chain[0]}
        for learned in [k for k in client.degraded if k[1] == name]:   # a remembered fallback would hide the first strict attempt
            del client.degraded[learned]
        try:
            reply = client.complete(chain, SCHEMA_PROMPT, thinking=False, schema=schema, schema_name=name, max_tokens=2048,
                                    budget_s=PROBE_BUDGET_S, checkpoint=_budget_checkpoint(client, PROBE_BUDGET_S))
            row.update(ok=True, model=reply.model, finish=reply.finish_reason,
                       schema_valid=validate(json.loads(reply.text), schema) is None,
                       fell_back=any(k[1] == name for k in client.degraded))
        except NimError as exc:
            row.update(ok=False, error=type(exc).__name__, detail=str(exc)[:200],
                       schema_valid=False if isinstance(exc, SchemaViolation) else None)
        except ValueError as exc:                    # the reply was not JSON
            row.update(ok=False, error="ValueError", detail=str(exc)[:200], schema_valid=False)
        row["elapsed_s"] = round(time.monotonic() - started, 2)
        rows.append(row)
    return rows


def probe_models(client: NimClient, *, thinking: bool, chain: tuple[str, ...] | list[str] | None = None) -> list[dict]:
    rows = []
    for model in (chain or DEFAULT_CHAIN):
        started = time.monotonic()
        row: dict = {"model": model, "thinking": "on" if thinking else "off"}
        try:
            reply = client.complete([model], CLAIM_PROMPT, thinking=thinking, schema=CLAIM_SCHEMA,
                                    schema_name="claim_probe_v1", max_tokens=8192 if thinking else 1024,
                                    budget_s=PROBE_BUDGET_S, checkpoint=_budget_checkpoint(client, PROBE_BUDGET_S))
            row.update(ok=True, finish=reply.finish_reason, key_slot=reply.key_slot,
                       schema_valid=validate(json.loads(reply.text), CLAIM_SCHEMA) is None,
                       text_chars=len(reply.text), usage=reply.usage)
        except NimError as exc:
            # schema_valid is False only when the local check refused the reply; for any other failure it is unknown.
            row.update(ok=False, error=type(exc).__name__, detail=str(exc)[:200],
                       schema_valid=False if isinstance(exc, SchemaViolation) else None)
        row["elapsed_s"] = round(time.monotonic() - started, 2)
        rows.append(row)
    return rows


HEALTH_PROMPT = [{"role": "user", "content": "Reply with the word ok."}]


def top_model_state(client: NimClient, *, budget_s: float = 60.0) -> str:
    """"up", "down" or "unknown" for the first model of the chain, from one tiny completion (no failover, no retries).

    Round 20261202-152245: the largest model answered HTTP 503, every call fell to the smaller models, and the round scored 0/6
    where rounds with 89 % of calls on the largest model scored 6/6. A round on a chain without its first model measures the
    service, not the code. A 429 is a model in demand and counts as up; a verified answer is up; a server error, or no answer in
    the budget, is down; a refused key or an unconfigured pool is unknown, so a setup problem never holds a round back."""
    row = client.check_model(DEFAULT_CHAIN[0], HEALTH_PROMPT, max_tokens=16, budget_s=budget_s)
    if row.get("status") == "verified":
        return "up"
    code = row.get("http_status")
    if code == 429:
        return "up"
    if isinstance(code, int) and (code >= 500 or code in (408, 425)):
        return "down"
    if code is None and row.get("error"):
        return "down"
    return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prophet_agent.nim.probe")
    parser.add_argument("what", choices=["keys", "models", "schemas"])
    parser.add_argument("--thinking", action="store_true", help="also run thinking-on for each model")
    parser.add_argument("--provider", default=None, help="probe this provider instead of NIM (matilda, gemini, openai, ...)")
    args = parser.parse_args(argv)
    try:
        client = NimClient.for_provider(args.provider) if args.provider else NimClient.from_env()
    except NimError as exc:
        print(f"not configured: {exc}")
        return 2
    with client:
        print(f"{len(client.keys)} key slot(s) configured (values not shown)")
        if args.what == "keys":
            key_rows = probe_keys(client)
            for row in key_rows:
                print(json.dumps(row))
            return 0 if keys_ok(key_rows) else 1
        if args.what == "schemas":
            rows = probe_schemas(client)
            for row in rows:
                print(json.dumps(row, default=str))
            return 0 if all(r["ok"] and r["schema_valid"] for r in rows) else 1
        runs = [False, True] if args.thinking else [False]
        all_ok = True
        chain = client.chain if args.provider else None
        for thinking in runs:
            for row in probe_models(client, thinking=thinking, chain=chain):
                print(json.dumps(row, default=str))
                all_ok = all_ok and row["ok"]
        return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
