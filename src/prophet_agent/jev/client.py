"""Jev (TypeSafe AI) System One client: typed yes/no, choice and score answers with probabilities.

Motivation: Jev is a hosted decision model, not a text generator. A request is a ``state`` plus named typed questions; the
answer to each is a number or one of the options you listed, with probabilities. It has no streaming, no tools and no
rationale, so it cannot stand in for a chain model; it can only be a cheap, bounded side-signal (docs/prophet/JEV_INTEGRATION.md
holds the measurements and the decision). It is a young vendor (launched 2026-09-15), so nothing here may make a run depend on it.

Logic, in the order a call goes:
- The key is read from the environment or the git-ignored .env on every call (JEV_TYPESAFE_API_KEY, else TYPESAFE_API_KEY), never
  logged, stored or put in an error. PROPHET_JEV_TOOLS=0 switches the client off (the offline tests do).
- The model is a pinned version, never an alias: the aliases move when TypeSafe ships (measured: jev-1.13.0 and jev-1.14.0 give
  different numbers for the same input), and a replay must mean the same thing next month. PROPHET_JEV_MODEL overrides it.
- Every call declares what it sends: data_class is "public" (a page or passage from the open web) or "synthetic". Anything else is
  refused, so an uploaded file or a person's text cannot be sent by a caller that forgot to ask. "owner_approved" (the owner's
  decision of 2026-12-15, for experiments on Prophet's own mission data) is refused unless PROPHET_JEV_ALLOW_INTERNAL=1 is set.
  Whatever the class, API keys, bearer tokens and email addresses are replaced before anything is sent, and the request hash is
  of what was sent.
- A daily call budget is kept on disk. Every attempt counts, including retries, so the true call count is visible. This client is
  the only owner of retries (429, 529, 5xx and network errors, with a short backoff); it never retries a refusal.
- The response is checked against the question that was asked: the same names, an answer of the right type, probabilities in
  [0, 1] that sum to 1, a chosen option that was offered, a score that equals its own probability-weighted mean. A response that
  fails is a JevError (bad_shape), never a number a caller might use.
- Nothing here raises past JevError. A failure is cooled for a while (an hour for a refused key) so a broken vendor costs one
  call, not one per step. The result carries the raw answers, the model that answered, the usage and a request hash so the
  caller can store it and never call again on replay.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from prophet_agent.config import DATA, load_dotenv_values

BASE_URL = "https://api.typesafe.ai"
DEFAULT_MODEL = "jev-1.14.0"
KEY_VARS = ("JEV_TYPESAFE_API_KEY", "TYPESAFE_API_KEY")
DATA_CLASSES = ("public", "synthetic", "owner_approved")
DEFAULT_PER_DAY = 2000
TIMEOUT_S = 30.0
MAX_STATE_CHARS = 80_000           # measured: ordinary text is ~3.6 chars/token, but 100k characters of denser text was refused
                                   # (max_tokens_exceeded, 32k tokens per question); 80k stays inside it at 2.5 chars/token
MAX_RETRY_WAIT_S = 20.0
MAX_COOLDOWN_S = 3600.0
RETRY_CODES = ("rate_limited", "overloaded", "server", "network")
NAME = re.compile(r"[A-Za-z0-9_.\-]{1,64}")
SECRET = re.compile(r"nvapi-[A-Za-z0-9_\-]{8,}|sk-[A-Za-z0-9_\-]{12,}|Bearer\s+[A-Za-z0-9._~+/\-]{12,}|"
                    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
SUM_TOLERANCE = 0.03               # answers are rounded to two places
MEAN_TOLERANCE = 0.06              # a score is the probability-weighted mean of its levels, rounded


class JevError(Exception):
    """A call that did not give a usable answer. ``code`` is one of not_configured, egress_refused, bad_request, budget_spent,
    cooling, auth, rate_limited, overloaded, server, network, too_large, bad_body, bad_shape; ``status`` the HTTP status when
    there was one. The message never holds the key or the request's text."""

    def __init__(self, message: str, *, code: str = "error", status: int | None = None, retry_after: float | None = None,
                 request_id: str | None = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.retry_after = retry_after
        self.request_id = request_id


@dataclass(frozen=True)
class Answer:
    """One typed answer. noul: ``value`` is the probability of yes and ``probabilities`` is empty. choice: ``value`` is the chosen
    option. score: ``value`` is the probability-weighted level (0 is the first level you listed)."""
    kind: str
    value: float | str
    confidence: float | None = None
    probabilities: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "value": self.value, "confidence": self.confidence, "probabilities": dict(self.probabilities)}


@dataclass(frozen=True)
class JevResult:
    model: str
    answers: dict[str, Answer]
    input_tokens: int
    output_tokens: int
    request_id: str | None
    latency_ms: int
    attempts: int
    request_hash: str
    scrubbed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"model": self.model, "answers": {k: a.to_dict() for k, a in self.answers.items()},
                "usage": {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens},
                "request_id": self.request_id, "latency_ms": self.latency_ms, "attempts": self.attempts,
                "request_hash": self.request_hash, "scrubbed": self.scrubbed}


def scrub(value: Any, key: str = "") -> tuple[Any, int]:
    """``value`` with every key, bearer token and email address replaced by <redacted>, and how many were replaced. Walks strings,
    lists and objects; anything else is returned as it is."""
    count = 0

    def walk(node: Any) -> Any:
        nonlocal count
        if isinstance(node, str):
            text = node
            if key and key in text:
                count += text.count(key)
                text = text.replace(key, "<redacted>")
            text, n = SECRET.subn("<redacted>", text)
            count += n
            return text
        if isinstance(node, list):
            return [walk(v) for v in node]
        if isinstance(node, dict):
            return {walk(k) if isinstance(k, str) else k: walk(v) for k, v in node.items()}
        return node
    return walk(value), count


# --- questions -------------------------------------------------------------------------------------------------------------

def noul(instructions: str, *, true: str | None = None, false: str | None = None) -> dict[str, Any]:
    """A yes/no question or statement, answered with the probability of yes. ``true`` and ``false`` say what each means."""
    q: dict[str, Any] = {"type": "noul", "instructions": _text(instructions, "instructions")}
    if true is not None or false is not None:
        q["criteria"] = {k: _text(v, k) for k, v in (("true", true), ("false", false)) if v is not None}
    return q


def choice(instructions: str, options: Mapping[str, str]) -> dict[str, Any]:
    """Pick one of 1 to 255 options. Keys are the names the answer returns; values say when each applies."""
    if not 1 <= len(options) <= 255:
        raise JevError("a choice needs 1 to 255 options", code="bad_request")
    for key in options:
        if not isinstance(key, str) or not key.strip():
            raise JevError("a choice option needs a non-empty name", code="bad_request")
    return {"type": "choice", "instructions": _text(instructions, "instructions"),
            "criteria": {str(k): _text(v, "criteria") for k, v in options.items()}}


def score(instructions: str, levels: Sequence[str]) -> dict[str, Any]:
    """Rate on 1 to 10 ordered levels; the first level scores 0."""
    if not 1 <= len(levels) <= 10:
        raise JevError("a score needs 1 to 10 levels", code="bad_request")
    return {"type": "score", "instructions": _text(instructions, "instructions"),
            "criteria": [_text(v, "criteria") for v in levels]}


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise JevError(f"{what} must be a non-empty string", code="bad_request")
    return value


# --- configuration, budget, cooling ----------------------------------------------------------------------------------------

_LOCK = threading.Lock()
_COOLING: dict[str, float] = {}


def _env() -> dict[str, str]:
    return {**load_dotenv_values(), **os.environ}


def _key() -> str:
    env = _env()
    for name in KEY_VARS:
        value = env.get(name, "").strip()
        if value:
            return value
    return ""


def configured() -> bool:
    """A key is set and the client is not switched off (PROPHET_JEV_TOOLS=0; the offline tests set it)."""
    return _env().get("PROPHET_JEV_TOOLS", "1").strip() != "0" and bool(_key())


def model_name() -> str:
    return _env().get("PROPHET_JEV_MODEL", "").strip() or DEFAULT_MODEL


def budget_path() -> Path:
    return DATA / "jev" / "budget.json"


def daily_budget() -> int:
    raw = _env().get("PROPHET_JEV_PER_DAY", "")
    try:
        return max(0, int(raw)) if raw.strip() else DEFAULT_PER_DAY
    except ValueError:
        return DEFAULT_PER_DAY


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _read_budget() -> dict:
    try:
        data = json.loads(budget_path().read_text())
        if isinstance(data, dict) and data.get("date") == _today():
            return data
    except (OSError, ValueError):
        pass
    return {"date": _today(), "calls": 0, "input_tokens": 0, "output_tokens": 0}


def usage() -> dict[str, Any]:
    """Today's calls and tokens against the budget, for diagnostics."""
    with _LOCK:
        data = _read_budget()
    return {"date": data["date"], "calls": int(data.get("calls", 0)), "budget": daily_budget(),
            "input_tokens": int(data.get("input_tokens", 0)), "output_tokens": int(data.get("output_tokens", 0))}


def _write_budget(data: dict) -> None:
    path = budget_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(path)
    except OSError:
        pass                    # an unwritable budget file must not stop a run; the in-memory cooling still applies


def _spend() -> None:
    """Count one dispatched attempt against today's budget, or refuse it. Counted before the call: a refused or failed
    attempt still reached the vendor."""
    with _LOCK:
        data = _read_budget()
        cap = daily_budget()
        if int(data.get("calls", 0)) >= cap:
            raise JevError(f"today's budget of {cap} Jev calls is spent", code="budget_spent")
        data["calls"] = int(data.get("calls", 0)) + 1
        _write_budget(data)


def _record_tokens(input_tokens: int, output_tokens: int) -> None:
    with _LOCK:
        data = _read_budget()
        data["input_tokens"] = int(data.get("input_tokens", 0)) + input_tokens
        data["output_tokens"] = int(data.get("output_tokens", 0)) + output_tokens
        _write_budget(data)


def cooling_left() -> float:
    with _LOCK:
        return max(0.0, _COOLING.get("jev", 0.0) - time.monotonic())


def _cool(seconds: float) -> None:
    with _LOCK:
        _COOLING["jev"] = max(_COOLING.get("jev", 0.0), time.monotonic() + min(max(seconds, 1.0), MAX_COOLDOWN_S))


def reset() -> None:
    """Forget cooling state (tests)."""
    with _LOCK:
        _COOLING.clear()


# --- transport -------------------------------------------------------------------------------------------------------------

Transport = Callable[[str, dict, bytes, float], "tuple[int, Mapping[str, str], bytes]"]


def _urllib_transport(url: str, headers: dict, body: bytes, timeout: float) -> tuple[int, Mapping[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise JevError(f"network: {type(exc).__name__}", code="network") from None


def request_hash(model: str, state: Any, questions: Mapping[str, Any]) -> str:
    """A stable hash of what was asked, for a ledger key: the same request on replay finds the stored answer."""
    body = json.dumps({"model": model, "state": state, "questions": questions}, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# --- response checking -----------------------------------------------------------------------------------------------------

def _num(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise JevError(f"{what} is not a finite number", code="bad_shape")
    return float(value)


def _unit(value: Any, what: str) -> float:
    number = _num(value, what)
    if not 0.0 <= number <= 1.0:
        raise JevError(f"{what} is outside [0, 1]", code="bad_shape")
    return number


def _probabilities(raw: Any, allowed: Sequence[str], what: str) -> dict[str, float]:
    if not isinstance(raw, dict) or not raw:
        raise JevError(f"{what} has no probabilities", code="bad_shape")
    out: dict[str, float] = {}
    for key, value in raw.items():
        if str(key) not in allowed:
            raise JevError(f"{what} has a probability for an option that was not offered", code="bad_shape")
        out[str(key)] = _unit(value, f"{what} probability")
    if abs(sum(out.values()) - 1.0) > SUM_TOLERANCE:
        raise JevError(f"{what} probabilities do not sum to 1", code="bad_shape")
    return out


def _check_answer(name: str, question: Mapping[str, Any], raw: Any) -> Answer:
    if not isinstance(raw, dict) or raw.get("type") != question["type"]:
        raise JevError(f"the answer to {name} is not a {question['type']} answer", code="bad_shape")
    kind = question["type"]
    if kind == "noul":
        return Answer("noul", _unit(raw.get("noul"), f"{name} noul"))
    confidence = _unit(raw.get("confidence"), f"{name} confidence")
    if kind == "choice":
        options = list(question["criteria"])
        chosen = raw.get("choice")
        if chosen not in options:
            raise JevError(f"{name} chose an option that was not offered", code="bad_shape")
        probs = _probabilities(raw.get("probabilities"), options, name)
        return Answer("choice", str(chosen), confidence, probs)
    levels = [str(i) for i in range(len(question["criteria"]))]
    probs = _probabilities(raw.get("probabilities"), levels, name)
    value = _num(raw.get("score"), f"{name} score")
    if not 0.0 <= value <= len(levels) - 1:
        raise JevError(f"{name} score is outside its levels", code="bad_shape")
    mean = sum(int(k) * p for k, p in probs.items())
    if abs(mean - value) > MEAN_TOLERANCE:
        raise JevError(f"{name} score does not match its own probabilities", code="bad_shape")
    return Answer("score", value, confidence, probs)


def _parse(questions: Mapping[str, Mapping[str, Any]], payload: Any) -> tuple[str, dict[str, Answer], int, int]:
    if not isinstance(payload, dict):
        raise JevError("the response is not an object", code="bad_shape")
    answers = payload.get("answers")
    if not isinstance(answers, dict) or set(answers) != set(questions):
        raise JevError("the response does not answer exactly the questions that were asked", code="bad_shape")
    model = payload.get("model")
    if not isinstance(model, str) or not model:
        raise JevError("the response does not name the model that answered", code="bad_shape")
    use = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    tokens = []
    for field_name in ("input_tokens", "output_tokens"):
        value = use.get(field_name)
        tokens.append(int(value) if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0)
    parsed = {name: _check_answer(name, questions[name], answers[name]) for name in questions}
    return model, parsed, tokens[0], tokens[1]


# --- errors ----------------------------------------------------------------------------------------------------------------

def _retry_after(headers: Mapping[str, str]) -> float | None:
    for name, value in headers.items():
        if name.lower() == "retry-after":
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    return None


def _request_id(headers: Mapping[str, str]) -> str | None:
    for name, value in headers.items():
        if name.lower() == "x-typesafe-request-id":
            return str(value)[:80]
    return None


def _http_error(status: int, headers: Mapping[str, str], body: bytes, key: str) -> JevError:
    """The error for a non-200 answer. The text of a 422 echoes the whole request, so only the field path and the rule are kept."""
    retry_after = _retry_after(headers)
    request_id = _request_id(headers)
    detail: Any = None
    try:
        detail = json.loads(body.decode("utf-8", "replace")).get("detail")
    except (ValueError, AttributeError):
        pass
    note = ""
    if isinstance(detail, dict):
        note = str(detail.get("message") or detail.get("error_type") or "")[:160]
    elif isinstance(detail, list):
        parts = []
        for item in detail[:3]:
            if isinstance(item, dict):
                parts.append(f"{'.'.join(str(p) for p in (item.get('loc') or [])[:6])}: {str(item.get('msg') or '')[:80]}")
        note = "; ".join(parts)
    if key:
        note = note.replace(key, "<key>")
    code = {400: "bad_request", 422: "bad_request", 401: "auth", 403: "auth", 413: "too_large", 415: "bad_request",
            429: "rate_limited", 529: "overloaded"}.get(status, "server" if status >= 500 else "bad_request")
    return JevError(f"HTTP {status} {code}: {note}".rstrip(": "), code=code, status=status, retry_after=retry_after,
                    request_id=request_id)


# --- the call --------------------------------------------------------------------------------------------------------------

def ask(state: Any, questions: Mapping[str, Mapping[str, Any]], *, data_class: str, model: str | None = None,
        timeout: float = TIMEOUT_S, retries: int = 1, transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep) -> JevResult:
    """Ask Jev the typed ``questions`` about ``state`` and return the checked answers, or raise JevError.

    ``data_class`` must be "public" or "synthetic": it is the caller's statement that the state holds only open-web or invented
    content. ``state`` is a string, an object or an array (as the API takes it). ``retries`` is the number of extra attempts after a
    429, 529, 5xx or network error; each attempt counts against the daily budget. ``transport`` replaces the HTTP call (tests)."""
    if data_class not in DATA_CLASSES:
        raise JevError("data_class must be 'public' or 'synthetic': nothing else may be sent to the vendor", code="egress_refused")
    if data_class == "owner_approved" and _env().get("PROPHET_JEV_ALLOW_INTERNAL", "0").strip() != "1":
        raise JevError("owner_approved data is sent only when PROPHET_JEV_ALLOW_INTERNAL=1", code="egress_refused")
    if not configured():
        raise JevError("Jev is not configured (no key, or PROPHET_JEV_TOOLS=0)", code="not_configured")
    if not isinstance(questions, Mapping) or not questions:
        raise JevError("at least one question is needed", code="bad_request")
    for name, question in questions.items():
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise JevError("a question name is 1 to 64 letters, digits, dot, dash or underscore", code="bad_request")
        if not isinstance(question, Mapping) or question.get("type") not in ("noul", "choice", "score"):
            raise JevError(f"question {name} is not a noul, choice or score question", code="bad_request")
    if isinstance(state, str):
        size = len(state)
    else:
        try:
            size = len(json.dumps(state, ensure_ascii=False))
        except (TypeError, ValueError):
            raise JevError("the state cannot be sent as JSON", code="bad_request") from None
    if size > MAX_STATE_CHARS:
        raise JevError(f"the state is {size} characters; the limit here is {MAX_STATE_CHARS}", code="too_large")
    left = cooling_left()
    if left > 0:
        raise JevError(f"Jev is resting for {int(left)} s after a failure", code="cooling")
    use_model = model or model_name()
    key = _key()
    state, hidden_state = scrub(state, key)
    clean_questions, hidden_questions = scrub({k: dict(v) for k, v in questions.items()}, key)
    payload = {"model": use_model, "state": state, "questions": clean_questions}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "prophet-agent/1"}
    send = transport or _urllib_transport
    attempts = max(1, min(int(retries) + 1, 6))
    last: JevError | None = None
    for attempt in range(1, attempts + 1):
        _spend()
        started = time.monotonic()
        try:
            try:
                status, resp_headers, raw = send(BASE_URL + "/v1/systemone", headers, body, timeout)
            except JevError:
                raise
            except Exception as exc:  # noqa: BLE001 - a truncated read or a TLS fault is a network failure, never a crash
                raise JevError(f"network: {type(exc).__name__}", code="network") from None
            if status != 200:
                raise _http_error(status, resp_headers, raw, key)
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                raise JevError("the response is not JSON", code="bad_body", status=status,
                               request_id=_request_id(resp_headers)) from None
            model_used, answers, in_tok, out_tok = _parse(clean_questions, data)
            _record_tokens(in_tok, out_tok)
            return JevResult(model_used, answers, in_tok, out_tok, _request_id(resp_headers),
                             int((time.monotonic() - started) * 1000), attempt, request_hash(use_model, state, clean_questions),
                             hidden_state + hidden_questions)
        except JevError as exc:
            last = exc
            if exc.code in RETRY_CODES and attempt < attempts:
                sleep(min(exc.retry_after if exc.retry_after is not None else float(2 ** (attempt - 1)), MAX_RETRY_WAIT_S))
                continue
            break
    assert last is not None
    if last.code == "auth":
        _cool(MAX_COOLDOWN_S)
    elif last.code in ("rate_limited", "overloaded"):
        _cool(last.retry_after if last.retry_after is not None else 30.0)
    elif last.code in ("server", "network", "bad_body"):
        _cool(30.0)
    raise last
