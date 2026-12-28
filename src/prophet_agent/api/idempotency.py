"""Idempotency-Key records for the POST routes that start a run (round 7, item 4).

A record is (scope, key) -> the request's digest and the response first sent. Scope names the route (and, for a notebook
turn, the notebook), so one key can be used once per route. The table lives in the mission database, so a key survives a
restart. A record is written after the run was created. A start that then fails with 503 still binds the key to that mission,
so a retry returns the first id and creates no second row. A request refused before a row exists (429, 422, or 503
from the planner gate) leaves no record, so its retry is a fresh attempt.
"""
from __future__ import annotations

import hashlib
import json
import time

from pydantic import BaseModel

KEY_MAX = 200


def install(store) -> None:
    with store._tx() as c:
        c.execute("CREATE TABLE IF NOT EXISTS idempotency_keys (scope TEXT NOT NULL, key TEXT NOT NULL, "
                  "digest TEXT NOT NULL, response TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (scope, key))")


def digest(body: BaseModel) -> str:
    """The request's meaning as a digest: the parsed body, so the same fields in another order or with a default written
    out give the same digest."""
    return hashlib.sha256(body.model_dump_json().encode("utf-8")).hexdigest()


def lookup(store, scope: str, key: str) -> dict | None:
    with store.lock:
        row = store.conn.execute("SELECT digest, response FROM idempotency_keys WHERE scope=? AND key=?",
                                 (scope, key)).fetchone()
    if row is None:
        return None
    return {"digest": row[0], "response": json.loads(row[1])}


def remember(store, scope: str, key: str, body_digest: str, response: dict) -> None:
    with store._tx() as c:
        c.execute("INSERT OR IGNORE INTO idempotency_keys (scope, key, digest, response, created) VALUES (?,?,?,?,?)",
                  (scope, key, body_digest, json.dumps(response, default=str), time.time()))
