"""JSON-schema helpers for NIM's strict grammar.

Motivation vs Logic
Motivation: NIM's strict `json_schema` mode rejects keywords it cannot express (`uniqueItems`, `$schema`, `title`, and
whatever the 400 body names). Stripping `title` everywhere once deleted a *property called title* from a real schema,
so every answer was rejected. Keywords and property names live in different places and must be treated differently.
Logic: `strip_schema` removes keywords only; the values of `properties`, `patternProperties`, `$defs`, `definitions`
and `dependentSchemas` are name->schema maps whose keys are data and are never touched. `validate` always checks the
ORIGINAL schema locally, because server-side enforcement is best effort.
"""
from __future__ import annotations

import json
import re
from typing import Any

import jsonschema

STRIP_ALWAYS = frozenset({"uniqueItems", "$schema", "$id", "title"})
NAME_MAPS = frozenset({"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"})
_UNIMPL = re.compile(r"Unimplemented keys?:\s*(\[[^\]]*\])", re.I)


def strip_schema(node: Any, drop: frozenset[str] = STRIP_ALWAYS) -> Any:
    """Drop grammar keywords, never property names."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k in drop:
                continue
            if k in NAME_MAPS and isinstance(v, dict):
                out[k] = {name: strip_schema(sub, drop) for name, sub in v.items()}
            else:
                out[k] = strip_schema(v, drop)
        return out
    if isinstance(node, list):
        return [strip_schema(i, drop) for i in node]
    return node


def unimplemented_keys(body_text: str) -> set[str]:
    """Parse `Unimplemented keys: ["minItems"]` out of a 400 body. Empty set when the text does not say."""
    # The 400 body is JSON, so the list arrives with escaped quotes (\"minItems\"); unescape before matching
    m = _UNIMPL.search((body_text or "").replace('\\"', '"'))
    if not m:
        return set()
    try:
        return {str(k) for k in json.loads(m.group(1).replace("'", '"'))}
    except ValueError:
        return set()


def is_format_error(body_text: str) -> bool:
    t = (body_text or "").lower()
    return any(s in t for s in ("grammar", "response_format", "json_schema", "guided", "bad request", "structured output"))


def validate(instance: Any, schema: dict) -> str | None:
    """None when valid, otherwise a one-line reason (first error, path included)."""
    try:
        jsonschema.validate(instance, schema)
        return None
    except jsonschema.ValidationError as e:
        path = "/".join(str(p) for p in e.absolute_path) or "(root)"
        return f"{path}: {e.message}"[:300]
    except jsonschema.SchemaError as e:
        return f"invalid schema: {e.message}"[:300]


def expand_conditionals(schema: dict) -> dict:
    """Rewrite root-level ``allOf: [{if: {properties: {K: {const: c}}}, then: T}]`` as an ``anyOf`` of branches, for servers
    whose grammar engine ignores ``if``/``then``. Ollama (llama.cpp) enforced everything except the planner's "a call_tool
    plan carries args", so the model left args out and the local check refused the reply three times (measured 2026-12-04).
    Each constant gets a branch ``{K: const c} + T``; the remaining values of K's enum get one branch with no extra rule.
    A ``then`` that holds an ``anyOf`` of ``required`` lists keeps its first alternative. Anything this does not
    recognise leaves the schema as it was. The local check keeps the original schema, so this only narrows what is decoded."""
    conds = schema.get("allOf")
    if not isinstance(conds, list) or not conds:
        return schema
    parsed, key = [], None
    for c in conds:
        i, t = (c.get("if"), c.get("then")) if isinstance(c, dict) else (None, None)
        props = i.get("properties") if isinstance(i, dict) else None
        if not (isinstance(props, dict) and len(props) == 1 and isinstance(t, dict) and "else" not in c):
            return schema
        (k, spec), = props.items()
        if not (isinstance(spec, dict) and set(spec) == {"const"}) or (key not in (None, k)):
            return schema
        key = k
        parsed.append((spec["const"], t))
    enum = ((schema.get("properties") or {}).get(key) or {}).get("enum")
    if not isinstance(enum, list):
        return schema

    def variants(t: dict) -> list[dict]:
        rest = {a: b for a, b in t.items() if a != "anyOf"}
        alts = t.get("anyOf")
        if not alts:
            return [rest]
        if not all(isinstance(a, dict) and set(a) == {"required"} for a in alts):
            return [t]
        # Only the first alternative reaches the grammar. With "tool or name" both open, Qwen3 took the "name" branch, put a
        # label in name and the tool inside args ("unknown arguments ['args', 'tool']", measured 2026-12-04). The local check
        # still accepts either, and the planner moves "name" to "tool" itself.
        return [{**rest, "required": sorted({*rest.get("required", []), *alts[0]["required"]})}]

    base = {k: v for k, v in schema.items() if k != "allOf"}
    if "anyOf" in base:
        return schema

    def branch(key_spec: dict, extra: dict) -> dict:
        b = dict(base)
        b["properties"] = {**base.get("properties", {}), key: key_spec}
        b["required"] = sorted({*base.get("required", []), *extra.get("required", [])})
        return b

    branches = []
    for const, t in parsed:
        for v in variants(t):
            branches.append(branch({"const": const}, v))
    others = [e for e in enum if e not in {c for c, _ in parsed}]
    if others:
        branches.append(branch({"enum": others}, {}))
    # llama.cpp's grammar builder reads a node's anyOf and ignores its siblings, so each branch is a whole schema.
    return {"anyOf": branches}
