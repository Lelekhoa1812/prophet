"""Chat features around a finished answer: search across conversations, feedback, a Markdown transcript and follow-ups.

Motivation vs Logic
Motivation: the console's sidebar search matched quick-forecast titles only, so a notebook question or a figure in an answer
could not be found again; an answer could be copied but not rated or exported; and after an answer the person had to think
of the next question alone. Leading chat products offer all four (search over chats, thumbs with a reason, export, suggested
follow-ups), and an analyst who returns to a forecast days later needs them most.
Logic: everything here reads the mission store and writes only ``feedback`` events. Search is a plain LIKE over titles, goals,
answers and notebook instructions (the store is local and small; no index to keep in step). Follow-ups start from rules that
read the answer's own outcome, so they appear at once and never invent a capability; a model may then propose better ones
in the background, and a proposal is kept only when it passes the same limits (short, a question, no figures the answer
does not contain). Figures are never generated here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

log = logging.getLogger(__name__)

SEARCH_LIMIT = 30
SNIPPET_CHARS = 160
FEEDBACK_REASONS = ("wrong figure", "missed the question", "wrong source", "unsupported claim", "stale data",
                    "too long", "too vague", "slow", "great answer", "other")
MAX_REASON_CHARS = 500
MAX_SUGGESTIONS = 3
MAX_SUGGESTION_CHARS = 120


def _answer_text(answer: Any) -> str:
    if isinstance(answer, dict):
        text = answer.get("answer")
        return text if isinstance(text, str) else ""
    return answer if isinstance(answer, str) else ""


_MD_LINK = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\([^)\s]*\)")


def _plain(text: str) -> str:
    """Markdown as it reads: a link's text without its address ("[[5]](https://...)" is "[5]"), no emphasis, heading or
    table markers. A snippet is read in a one-line list, where the marks are noise."""
    text = _MD_LINK.sub(r"\1", text or "")
    text = re.sub(r"(\*\*|__|`)", "", text)
    text = re.sub(r"(?m)^\s{0,3}(#{1,6}\s+|[-*]\s+|\|)", "", text)
    return text.replace(" | ", " · ").replace("|", " ")


def _snippet(text: str, q: str | list[str]) -> str:
    """A window of the text around the first search term it holds (the start of the text when it holds none)."""
    flat = " ".join(_plain(text).split())
    terms = [q] if isinstance(q, str) else q
    hits = [i for i in (flat.lower().find(t.lower()) for t in terms if t) if i >= 0]
    at = min(hits) if hits else -1
    if at < 0:
        return flat[:SNIPPET_CHARS]
    start = max(0, at - SNIPPET_CHARS // 3)
    out = flat[start:start + SNIPPET_CHARS]
    return ("…" if start else "") + out + ("…" if start + SNIPPET_CHARS < len(flat) else "")


_PHRASE = re.compile(r'"([^"]+)"|(\S+)')


def search_terms(q: str) -> list[str]:
    """The words and "quoted phrases" of a search, each at least two characters, at most eight, duplicates dropped."""
    terms: list[str] = []
    for m in _PHRASE.finditer(" ".join((q or "").split())[:200]):
        t = (m.group(1) or m.group(2) or "").strip()
        if len(t) >= 2 and t.lower() not in (x.lower() for x in terms):
            terms.append(t)
    return terms[:8]


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _score(terms: list[str], fields: list[tuple[str, int]]) -> int:
    """0 unless every term is in some field; otherwise the summed weight of the best field each term is in."""
    total = 0
    for t in terms:
        best = max((w for text, w in fields if t.lower() in (text or "").lower()), default=0)
        if not best:
            return 0
        total += best
    return total


def search(store: Any, q: str, limit: int = SEARCH_LIMIT) -> list[dict]:
    """Quick forecasts and notebooks where every word and "quoted phrase" of ``q`` appears (any order, case ignored) in the
    title, question, answer or notebook instructions. A match in the title ranks above one in the question, and that above
    one in the answer; newest first among equals. The answer's stored evidence (tool outputs, pages read) is not searched:
    a word such as "fetch" would match every run. A notebook question leads to its notebook. Archived items are listed and
    marked, so nothing is lost to search."""
    terms = search_terms(q)
    if not terms:
        return []
    likes = [_like(t) for t in terms]
    where = " AND ".join("(COALESCE(goal,'') || ' ' || COALESCE(title,'') || ' ' || COALESCE(answer_json,'')) LIKE ? ESCAPE '\\'"
                         for _ in terms)
    nb_where = " AND ".join("(COALESCE(title,'') || ' ' || COALESCE(instructions,'')) LIKE ? ESCAPE '\\'" for _ in terms)
    with store.lock:
        missions = store.conn.execute(
            "SELECT id, notebook_id, goal, COALESCE(title, goal) AS title, answer_json, status, updated, archived "
            f"FROM missions WHERE {where} AND COALESCE(json_extract(budget_json, '$.temporary'), 0) = 0 "
            "ORDER BY updated DESC LIMIT ?", (*likes, int(limit) * 5)).fetchall()
        notebooks = store.conn.execute(
            f"SELECT id, title, instructions, updated, archived FROM notebooks WHERE {nb_where} ORDER BY updated DESC LIMIT ?",
            (*likes, int(limit))).fetchall()
        titles = {r["id"]: r["title"] for r in store.conn.execute("SELECT id, title FROM notebooks")}
    out: list[dict] = []
    seen_notebooks: set[str] = set()
    for r in notebooks:
        score = _score(terms, [(r["title"], 3), (r["instructions"], 1)])
        if not score:
            continue
        seen_notebooks.add(r["id"])
        title_hit = all(t.lower() in (r["title"] or "").lower() for t in terms)
        out.append({"kind": "notebook", "id": r["id"], "notebook_id": r["id"], "title": r["title"],
                    "snippet": _snippet((r["title"] if title_hit else r["instructions"]) or "", terms),
                    "updated": r["updated"], "archived": bool(r["archived"]), "score": score})
    for r in missions:
        try:
            answer = json.loads(r["answer_json"] or "null")
        except ValueError:
            answer = None
        text = _answer_text(answer) or ""
        score = _score(terms, [(r["title"], 3), (r["goal"], 2), (text, 1)])
        if not score:
            continue                 # the terms were only in the stored evidence
        # The answer's own words show best why it matched; a question match shows the question, not the title again.
        in_answer = any(t.lower() in text.lower() for t in terms)
        hay = text if in_answer else r["goal"]
        if r["notebook_id"]:
            if r["notebook_id"] in seen_notebooks and not in_answer:
                continue
            out.append({"kind": "notebook_turn", "id": r["id"], "notebook_id": r["notebook_id"],
                        "title": titles.get(r["notebook_id"]) or "Notebook", "turn": r["title"],
                        "snippet": _snippet(hay or "", terms), "updated": r["updated"], "status": r["status"],
                        "archived": bool(r["archived"]), "score": score})
        else:
            out.append({"kind": "forecast", "id": r["id"], "notebook_id": None, "title": r["title"],
                        "snippet": _snippet(hay or "", terms), "updated": r["updated"], "status": r["status"],
                        "archived": bool(r["archived"]), "score": score})
    out.sort(key=lambda x: (x["score"], x["updated"]), reverse=True)
    return out[:limit]


def record_feedback(store: Any, mission_id: str, rating: str, reason: str = "", note: str = "") -> dict:
    """Store a person's rating of an answer as a ``feedback`` event. The newest one is the rating; earlier ones stay as the
    record. Only a finished answer can be rated (a running one is still changing)."""
    if rating not in ("up", "down", "clear"):
        raise ValueError("rating must be up, down or clear")
    reason = reason if reason in FEEDBACK_REASONS else ("" if not reason else "other")
    note = " ".join((note or "").split())[:MAX_REASON_CHARS]
    mission = store.mission(mission_id)                      # KeyError for an unknown id
    if mission.get("status") in ("running", "queued", "created"):
        raise PermissionError("the answer is still being written; rate it when it has finished")
    payload = {"rating": rating, "reason": reason, "note": note, "at": time.time()}
    with store._tx() as c:                                   # a person's note, not a run step: no lease fence
        seq = store._emit(c, mission_id, "feedback", payload)
    return {"seq": seq, **payload}


def feedback(store: Any, mission_id: str) -> dict | None:
    """The newest rating of an answer, or None (also None after the person cleared it)."""
    rows = [e for e in store.events(mission_id) if e.get("kind") == "feedback"]
    if not rows:
        return None
    last = rows[-1].get("payload") or {}
    return None if last.get("rating") == "clear" else {k: last.get(k) for k in ("rating", "reason", "note", "at")}


MAX_FLAG_QUOTE = 400
MAX_FLAGS = 50


def _words(text: str) -> str:
    """Letters and digits only, lower case, one space apart: text selected on the rendered page loses Markdown marks, table
    pipes and line breaks, so a passage is matched on what it says, not on how it was laid out."""
    return " " + " ".join(re.findall(r"\w+", (text or "").lower())) + " "
def add_flag(store: Any, mission_id: str, quote: str, note: str = "") -> dict:
    """Mark a passage of a finished answer as wrong, as a ``flag`` event holding the passage. Separate from the rating: an answer
    can be helpful and still have a wrong line, and a person can flag several. The passage must be in the answer, so a flag
    always points at text the reader saw."""
    quote = " ".join((quote or "").split()).rstrip("…").strip()
    if len(quote) < 2:
        raise ValueError("select the passage to flag")
    quote = quote[:MAX_FLAG_QUOTE]
    note = " ".join((note or "").split())[:MAX_REASON_CHARS]
    mission = store.mission(mission_id)                      # KeyError for an unknown id
    if mission.get("status") in ("running", "queued", "created"):
        raise PermissionError("the answer is still being written; flag a passage when it has finished")
    if _words(quote).strip() not in _words(_plain(_answer_text(mission.get("answer")))):
        raise ValueError("that passage is not in this answer")
    if len(flags(store, mission_id)) >= MAX_FLAGS:
        raise ValueError(f"an answer holds at most {MAX_FLAGS} flags; remove one first")
    payload = {"quote": quote, "note": note, "at": time.time()}
    with store._tx() as c:                                   # a person's note, not a run step: no lease fence
        seq = store._emit(c, mission_id, "flag", payload)
    return {"id": seq, **payload}


def remove_flag(store: Any, mission_id: str, flag_id: int) -> dict:
    """Withdraw a flag. The flag event stays in the log; a ``flag.removed`` event names it."""
    if flag_id not in {f["id"] for f in flags(store, mission_id)}:
        raise KeyError(flag_id)
    with store._tx() as c:
        store._emit(c, mission_id, "flag.removed", {"id": flag_id, "at": time.time()})
    return {"removed": flag_id}


def flags(store: Any, mission_id: str) -> list[dict]:
    """The passages of an answer flagged as wrong and not withdrawn, oldest first."""
    out: dict[int, dict] = {}
    for e in store.events(mission_id):
        p = e.get("payload") or {}
        if e.get("kind") == "flag":
            out[int(e["seq"])] = {"id": int(e["seq"]), "quote": p.get("quote", ""), "note": p.get("note", ""), "at": p.get("at")}
        elif e.get("kind") == "flag.removed":
            out.pop(int(p.get("id", -1)), None)
    return list(out.values())


def feedback_summary(store: Any) -> dict:
    """Counts of current ratings across all answers, with the reasons given for a thumbs down."""
    with store.lock:
        rows = store.conn.execute("SELECT mission_id, payload_json FROM events WHERE kind='feedback' ORDER BY seq").fetchall()
    latest: dict[str, dict] = {}
    for r in rows:
        try:
            latest[r["mission_id"]] = json.loads(r["payload_json"])
        except ValueError:
            continue
    up = sum(1 for p in latest.values() if p.get("rating") == "up")
    down = [p for p in latest.values() if p.get("rating") == "down"]
    reasons: dict[str, int] = {}
    for p in down:
        reasons[p.get("reason") or "none given"] = reasons.get(p.get("reason") or "none given", 0) + 1
    with store.lock:
        marks = store.conn.execute("SELECT seq, kind, payload_json FROM events WHERE kind IN ('flag', 'flag.removed') "
                                   "ORDER BY seq").fetchall()
    open_flags: set[int] = set()
    for r in marks:
        if r["kind"] == "flag":
            open_flags.add(int(r["seq"]))
        else:
            try:
                open_flags.discard(int(json.loads(r["payload_json"]).get("id", -1)))
            except (ValueError, TypeError, AttributeError):
                continue
    return {"up": up, "down": len(down), "down_reasons": reasons, "flags": len(open_flags)}


def _when(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError):
        return ""


def mission_markdown(store: Any, mission_id: str, models: list[dict] | None = None) -> tuple[str, str]:
    """A quick forecast as Markdown: the question, the answer, the models that ran it, the files, with their sha256.
    ``models`` is the run's usage per model (usage ledger ``by_model``); model ids are as the provider reported them."""
    m = store.mission(mission_id)
    title = m.get("title") or m.get("goal") or "Forecast"
    lines = [f"# {title}", "", f"_Asked {_when(m.get('created'))}; status: {m.get('status')}._", "",
             "## Question", "", m.get("goal") or "", "", "## Answer", "", _answer_text(m.get("answer")) or "_No answer yet._"]
    lines += _model_lines(models or [])
    lines += _file_lines(store, mission_id)
    lines += _flag_lines(store, mission_id)
    return _filename(title), "\n".join(lines).rstrip() + "\n"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _model_lines(models: list[dict]) -> list[str]:
    """Which models answered this run, with their call and token counts. A run that made no model call has no section."""
    if not models:
        return []
    return ["", "## Models", ""] + [
        f"- {m.get('provider') or 'provider unknown'} / {m.get('model')}: {_plural(m.get('calls', 0), 'call')}, "
        f"{m.get('prompt_tokens', 0)} prompt and {m.get('completion_tokens', 0)} completion tokens"
        for m in models]


def _file_lines(store: Any, mission_id: str) -> list[str]:
    """The files the mission's analysis and report runs wrote, with the sha256 their manifests recorded (gap analysis
    2026-12-11, D12: the docstring promised them and none were written). A file recorded without a digest says so."""
    with store.lock:
        rows = store.conn.execute(
            "SELECT result_json FROM tool_calls WHERE mission_id=? AND tool IN ('forecast_report','sandbox_python') "
            "AND status='done' ORDER BY step_idx", (mission_id,)).fetchall()
    seen: dict[str, str] = {}
    for r in rows:
        try:
            res = json.loads(r["result_json"] or "null") or {}
        except ValueError:
            continue
        run_id = res.get("run_id") if isinstance(res, dict) else None
        for item in (res.get("outputs") or []) + (res.get("files") or []) if isinstance(res, dict) else []:
            if isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(run_id, str):
                seen[f"{run_id}/{item['path']}"] = str(item.get("sha256") or "")
    if not seen:
        return []
    return ["", "## Files", ""] + [f"- {path} (sha256 {digest})" if digest else f"- {path} (no digest recorded)"
                                   for path, digest in seen.items()]


def _flag_lines(store: Any, mission_id: str) -> list[str]:
    """Passages a reader flagged as wrong, so a copy taken away carries them with the answer."""
    marked = flags(store, mission_id)
    if not marked:
        return []
    return ["", "## Flagged as wrong", ""] + [f"- “{f['quote']}”" + (f" ({f['note']})" if f.get("note") else "")
                                              for f in marked]


def notebook_markdown(store: Any, notebooks: Any, notebook_id: str) -> tuple[str, str]:
    """A notebook as Markdown: its instructions, sources, and every question with its answer, oldest first."""
    nb = notebooks.get(notebook_id)
    title = nb.get("title") or "Notebook"
    lines = [f"# {title}", ""]
    if (nb.get("instructions") or "").strip():
        lines += ["## Instructions", "", nb["instructions"].strip(), ""]
    sources = [s for s in nb.get("sources") or [] if not s.get("removed")]
    if sources:
        lines += ["## Sources", ""] + [f"- {s.get('name')} ({s.get('bytes', 0)} bytes, sha256 {str(s.get('sha256', ''))[:12]}…)"
                                         for s in sources] + [""]
    for n, t in enumerate(nb.get("turns") or [], 1):
        lines += [f"## {n}. {t.get('goal') or ''}".rstrip(), "", f"_Asked {_when(t.get('created'))}; status: {t.get('status')}._",
                  "", _answer_text(t.get("answer")) or "_No answer yet._", ""]
        if t.get("id") and (marked := _flag_lines(store, t["id"])):
            lines += marked[1:] + [""]
    return _filename(title), "\n".join(lines).rstrip() + "\n"


def _filename(title: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:60] or "prophet"
    return f"{stem}.md"


# Follow-ups ---------------------------------------------------------------------------------------------------------------

_FIGURE = re.compile(r"\d[\d,.]*\s*%?")


QUICK_RULES = (
    "Forecast this for the next 3 months with a range.",
    "How has this changed over the past year?",
    "What is driving the latest move?",
)


def rule_suggestions(goal: str, answer: Any, status: str, quick: bool = False) -> list[str]:
    """Follow-ups that read the answer's own outcome. They name only what the agent can do (back-test, drivers, scenarios,
    a longer or shorter horizon, a chart), so a suggestion is never a promise the product cannot keep. A quick answer
    looked a figure up and made no forecast, so its follow-ups are a forecast, the history and the drivers."""
    if quick:
        return list(QUICK_RULES)
    text = _answer_text(answer).lower()
    goal_l = (goal or "").lower()
    out: list[str] = []
    if status in ("partial", "stalled", "failed", "impossible"):
        out.append("What would you need from me to close the gaps in this answer?")
    if "backtest" not in text and "back-test" not in text and "mase" not in text:
        out.append("How accurate has this method been on past data? Back-test it.")
    if "driver" not in text and "scenario" not in text:
        out.append("What are the main drivers, and how would a downside scenario change the forecast?")
    elif "scenario" in text:
        out.append("Which scenario matters most, and what would make it more likely?")
    if "month" in goal_l or "monthly" in text:
        out.append("Show the forecast by quarter instead, with the range for each quarter.")
    elif "week" in goal_l:
        out.append("Extend the forecast to the next 26 weeks with the range.")
    else:
        out.append("Extend the horizon and show how the range widens.")
    out.append("Summarise this for an executive in three sentences.")
    seen: list[str] = []
    for s in out:
        if s not in seen:
            seen.append(s)
    return seen[:MAX_SUGGESTIONS]


def clean_suggestions(raw: str, answer_text: str) -> list[str] | None:
    """Accept a model's follow-ups only when each is a short question and every figure in it appears in the answer."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        m = re.search(r"\[.*\]", raw or "", re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except ValueError:
            return None
    items = data.get("suggestions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return None
    kept: list[str] = []
    for s in items:
        if not isinstance(s, str):
            continue
        s = " ".join(s.split()).strip("-• ").strip()
        if not s or len(s) > MAX_SUGGESTION_CHARS or not s.endswith("?") and not s.endswith("."):
            continue
        if any(f.strip() not in answer_text for f in _FIGURE.findall(s) if f.strip()):
            continue                                        # a figure the answer does not contain is an invention
        kept.append(s)
    return kept[:MAX_SUGGESTIONS] or None


def propose_suggestions(goal: str, answer_text: str, ask_model: Callable[[str], str | None],
                        quick: bool = False) -> list[str] | None:
    kind = ("This answer looked up a current figure from the web and made no forecast; suggest a forecast, the history or "
            "the drivers of that figure. " if quick else "")
    try:
        reply = ask_model(
            "You suggest the next questions an analyst would ask a forecasting assistant after its answer. Give exactly three "
            "short follow-up questions (under 15 words each) that build on this answer: test it, explain it, or act on it. "
            + kind +
            "Use only figures that appear in the answer. Reply with JSON only: {\"suggestions\": [\"...\", \"...\", \"...\"]}"
            f"\n\nQuestion: {goal[:500]}\n\nAnswer:\n{answer_text[:3000]}")
    except Exception:  # a model outage must never break the answer view
        log.info("suggestion model unavailable; keeping the rule follow-ups", exc_info=True)
        return None
    return clean_suggestions(reply or "", answer_text)


def nim_ask_suggestions(text: str) -> str | None:
    from prophet_agent.nim.transport import shared_client
    from prophet_agent.settings import Settings

    provider, models = Settings().planner_choice()
    reply = shared_client(provider).complete(list(models), [{"role": "user", "content": text}], max_tokens=200,
                                             budget_s=25.0)
    return reply.text


SUGGESTION_CACHE_MAX = 256


class Suggestions:
    """Follow-ups per finished answer: rules at once, a model's proposal once it arrives (cached per answer version)."""

    def __init__(self, ask_model: Callable[[str], str | None] = nim_ask_suggestions, use_model: bool = True,
                 may_ask: Callable[[], bool] | None = None):
        self.ask_model = ask_model
        self.use_model = use_model
        # Asked before a model call is started: False keeps the answer rules-only (the paid token budget is used up).
        self.may_ask = may_ask
        # Keyed by the answer's text, not the row's updated time: a rename or a pin changes updated and made a new model call.
        # The cache is bounded: a long-running server showed every answer once and kept them all (gap analysis 2026-12-11, D2).
        self._cache: OrderedDict[tuple[str, str], dict] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, mission: dict) -> dict:
        key = (mission["id"], hashlib.sha256(_answer_text(mission.get("answer")).encode("utf-8")).hexdigest()[:16])
        status = str(mission.get("status") or "")
        # The status of a run waiting on the person is "waiting_user"; "waiting" alone never matched (D3).
        answer = mission.get("answer") if isinstance(mission.get("answer"), dict) else {}
        # A stopped run's kept draft is unchecked: no follow-ups are built on it.
        if status in ("running", "queued", "created", "waiting", "waiting_user") or answer.get("kept") == "draft":
            return {"suggestions": [], "source": "none", "pending": False}
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
            else:
                while len(self._cache) >= SUGGESTION_CACHE_MAX:
                    self._cache.popitem(last=False)
                quick = (mission.get("budget") or {}).get("mode") == "quick"
                may_spend = self.may_ask is None or self.may_ask()
                hit = {"suggestions": rule_suggestions(mission.get("goal") or "", mission.get("answer"), status, quick),
                       "source": "rules",
                       "pending": self.use_model and bool(_answer_text(mission.get("answer"))) and may_spend}
                self._cache[key] = hit
                if hit["pending"]:
                    threading.Thread(target=self._propose, args=(key, mission), name="suggest", daemon=True).start()
            return dict(hit)

    def _propose(self, key: tuple[str, str], mission: dict) -> None:
        text = _answer_text(mission.get("answer"))
        found = propose_suggestions(mission.get("goal") or "", text, self.ask_model,
                                    (mission.get("budget") or {}).get("mode") == "quick")
        with self._lock:
            hit = self._cache.get(key)
            if hit is None:
                return
            if found:
                hit.update(suggestions=found, source="model")
            hit["pending"] = False


# How long runs take here, measured from this database: created to the last event, over runs that ended (answered,
# could not finish, or stopped). Shown under a working run so people know whether to wait. Fewer than MIN_RUNS gives no
# figure, because a median of one or two runs says little.
MIN_RUNS = 3
_ENDED = ("completed", "partial", "failed", "cancelled", "outcome_unknown")


_QUICK_SQL = "COALESCE(json_extract(m.budget_json, '$.mode'), '') = 'quick'"


READER_EVENTS = ("feedback", "flag", "flag.removed")      # notes a reader adds after the run, not part of it


def run_time_stats(store: Any, limit: int = 200, quick: bool = False, since: float | None = None) -> dict:
    """Median and 90th percentile of run time over ended runs of one kind: full runs (the default, shown under a working
    run) or quick answers. They are kept apart: quick answers take seconds and would pull a full run's median down."""
    kind = _QUICK_SQL if quick else f"NOT ({_QUICK_SQL})"
    with store.lock:
        rows = store.conn.execute(
            # A rating or a flagged passage added later is an event too; the run ends at its own last event.
            "SELECT m.created AS created, (SELECT MAX(e.ts) FROM events e WHERE e.mission_id = m.id AND e.kind NOT IN "
            f"({','.join(repr(k) for k in READER_EVENTS)})) AS last "
            f"FROM missions m WHERE m.status IN ({','.join('?' * len(_ENDED))}) AND {kind} AND m.created >= ? "
            "ORDER BY m.updated DESC LIMIT ?",
            (*_ENDED, float(since or 0), int(limit))).fetchall()
    secs = sorted(float(r["last"]) - float(r["created"]) for r in rows
                  if r["last"] is not None and r["created"] is not None and float(r["last"]) >= float(r["created"]))
    if len(secs) < MIN_RUNS:
        return {"runs": len(secs), "median_s": None, "p90_s": None}

    def q(p: float) -> float:
        k = (len(secs) - 1) * p
        lo, hi = int(k), min(int(k) + 1, len(secs) - 1)
        return round(secs[lo] + (secs[hi] - secs[lo]) * (k - lo), 1)

    return {"runs": len(secs), "median_s": q(0.5), "p90_s": q(0.9)}


# The overview in Settings: how Prophet has been used here over a window, from this database and the usage ledger.
_STATUS_GROUP = {"completed": "answered", "partial": "partial", "failed": "failed", "outcome_unknown": "failed",
                 "interrupted": "failed", "cancelled": "stopped", "waiting_user": "waiting", "checkpoint": "waiting",
                 "budget_exhausted": "waiting", "iteration_budget": "waiting", "running": "working", "created": "working",
                 "queued": "working"}


def _failure_reason(answer: Any) -> str | None:
    if not isinstance(answer, dict):
        return None
    reason = answer.get("reason")
    if not reason and isinstance(answer.get("outcome"), dict):
        reason = answer["outcome"].get("summary")
    return " ".join(str(reason).split())[:140] if reason else None


def overview(store: Any, days: int = 30, tokens: list[dict] | None = None) -> dict:
    """Runs in the last ``days`` by outcome and kind, per day, their run times, the ratings, the commonest failure reasons
    and (given) the tokens per model. Side requests (/btw) count with the run they belong to, so they are left out."""
    since = time.time() - days * DAY_S
    with store.lock:
        rows = store.conn.execute(
            f"SELECT m.status, {_QUICK_SQL} AS quick, m.created, m.answer_json, "
            "(SELECT json_extract(e.payload_json, '$.reason') FROM events e WHERE e.mission_id = m.id "
            " AND e.kind = 'mission.status' AND json_extract(e.payload_json, '$.reason') IS NOT NULL "
            " ORDER BY e.seq DESC LIMIT 1) AS status_reason FROM missions m "
            "WHERE m.created >= ? AND m.id NOT IN (SELECT side_mission_id FROM side_missions)", (since,)).fetchall()
    outcome: dict[str, int] = {}
    kinds = {"quick": 0, "full": 0}
    per_day: dict[str, int] = {}
    failures: dict[str, int] = {}
    for r in rows:
        group = _STATUS_GROUP.get(r["status"], "other")
        outcome[group] = outcome.get(group, 0) + 1
        kinds["quick" if r["quick"] else "full"] += 1
        day = time.strftime("%Y-%m-%d", time.localtime(float(r["created"])))
        per_day[day] = per_day.get(day, 0) + 1
        if group == "failed":
            try:
                reason = _failure_reason(json.loads(r["answer_json"] or "null"))
            except ValueError:
                reason = None
            # An interrupted run has no answer; its reason is on its last status event.
            reason = reason or (" ".join(str(r["status_reason"]).split())[:140] if r["status_reason"] else None)
            failures[reason or "no reason recorded"] = failures.get(reason or "no reason recorded", 0) + 1
    ended = sum(outcome.get(g, 0) for g in ("answered", "partial", "failed", "stopped"))
    return {
        "days": days, "runs": len(rows), "outcome": outcome, "kinds": kinds,
        "answered_share": round(outcome.get("answered", 0) / ended, 3) if ended else None,
        "per_day": [{"day": d, "runs": per_day[d]} for d in sorted(per_day)],
        "run_time": {"full": run_time_stats(store, since=since), "quick": run_time_stats(store, quick=True, since=since)},
        "feedback": feedback_summary(store),
        "failures": [{"reason": k, "runs": v} for k, v in sorted(failures.items(), key=lambda kv: -kv[1])[:5]],
        "tokens": tokens or [],
    }


DAY_S = 86_400


NEEDS_YOU_REASONS = {"waiting_user": "question", "checkpoint": "paused", "budget_exhausted": "budget",
                     "iteration_budget": "budget"}


def needs_you(store: Any) -> list[dict]:
    """Runs that need the person, newest first: quick forecasts and notebook questions alike. A run waiting on a question, and a
    run paused at a checkpoint or a spent budget (it needs Continue or Answer now; gap analysis 2026-12-11, D4). ``reason`` says
    which: question, paused or budget."""
    marks = ",".join("?" for _ in NEEDS_YOU_REASONS)
    with store.lock:
        rows = store.conn.execute(
            "SELECT m.id, m.notebook_id, COALESCE(m.title, m.goal) AS title, m.updated, m.status, n.title AS notebook_title "
            "FROM missions m LEFT JOIN notebooks n ON n.id = m.notebook_id "
            f"WHERE m.status IN ({marks}) AND COALESCE(m.archived, 0) = 0 ORDER BY m.updated DESC LIMIT 50",
            tuple(NEEDS_YOU_REASONS)).fetchall()
    return [{"id": r["id"], "notebook_id": r["notebook_id"], "title": r["title"], "notebook_title": r["notebook_title"],
             "updated": r["updated"], "reason": NEEDS_YOU_REASONS[r["status"]]} for r in rows]


# Audit export: the event log between two times, as JSON lines or CSV, for review outside the console. Every event the
# runtime wrote is included with its mission and kind; payloads are the stored ones (keys are never written to the log).
AUDIT_MAX_ROWS = 50_000


def audit_events(store: Any, since: float | None = None, until: float | None = None, mission_id: str | None = None,
                 kinds: list[str] | None = None, limit: int = AUDIT_MAX_ROWS, model_calls: list[dict] | None = None) -> list[dict]:
    where, args = [], []
    if since is not None:
        where.append("e.ts >= ?"); args.append(float(since))
    if until is not None:
        where.append("e.ts < ?"); args.append(float(until))
    if mission_id:
        where.append("e.mission_id = ?"); args.append(mission_id)
    if kinds:
        where.append(f"e.kind IN ({','.join('?' * len(kinds))})"); args.extend(kinds)
    sql = ("SELECT e.seq, e.mission_id, m.notebook_id, e.kind, e.ts, e.payload_json FROM events e "
           "LEFT JOIN missions m ON m.id = e.mission_id" + (" WHERE " + " AND ".join(where) if where else "")
           + " ORDER BY e.ts, e.mission_id, e.seq LIMIT ?")
    with store.lock:
        rows = store.conn.execute(sql, (*args, max(1, min(int(limit), AUDIT_MAX_ROWS)))).fetchall()
    out = []
    for r in rows:
        try:
            payload = json.loads(r["payload_json"] or "null")
        except ValueError:
            payload = r["payload_json"]
        out.append({"ts": r["ts"], "at": _iso(r["ts"]), "mission_id": r["mission_id"], "notebook_id": r["notebook_id"],
                    "seq": r["seq"], "kind": r["kind"], "payload": payload})
    if model_calls and (not kinds or "model_call" in kinds):
        out += _call_rows(store, model_calls)
        out.sort(key=lambda x: (x["ts"], x["mission_id"] or "", x["seq"] or 0))
        out = out[:max(1, min(int(limit), AUDIT_MAX_ROWS))]
    return out


def _call_rows(store: Any, calls: list[dict]) -> list[dict]:
    """One audit row per model call (kind ``model_call``): the provider, the model id as reported, and the tokens. A call
    carries no event sequence number; its notebook is read from its run."""
    ids = sorted({c["mission_id"] for c in calls if c.get("mission_id")})
    notebooks: dict[str, str | None] = {}
    if ids:
        with store.lock:
            for mid, nb in store.conn.execute(
                    f"SELECT id, notebook_id FROM missions WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall():
                notebooks[mid] = nb
    return [{"ts": c["ts"], "at": _iso(c["ts"]), "mission_id": c.get("mission_id"),
             "notebook_id": notebooks.get(c.get("mission_id") or ""), "seq": None, "kind": "model_call",
             "payload": {"provider": c.get("provider"), "model": c.get("model"),
                         "prompt_tokens": c.get("prompt_tokens", 0), "completion_tokens": c.get("completion_tokens", 0)}}
            for c in calls]


def _iso(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(ts)))
    except (TypeError, ValueError, OverflowError):
        return ""


def audit_csv(rows: list[dict]) -> str:
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["at", "ts", "mission_id", "notebook_id", "seq", "kind", "payload"])
    for r in rows:
        w.writerow([r["at"], r["ts"], r["mission_id"], r["notebook_id"] or "", r["seq"], r["kind"],
                    json.dumps(r["payload"], ensure_ascii=False, separators=(",", ":"))])
    return buf.getvalue()


# Runs of the same question: the same words (case and spacing ignored) in the same place (both quick forecasts, or the
# same notebook). "Run again with another model" makes these, and the console offers them side by side.
def _norm_goal(goal: str) -> str:
    return " ".join((goal or "").lower().split())


def same_question(store: Any, mission_id: str, limit: int = 10) -> list[dict]:
    m = store.mission(mission_id)
    key = _norm_goal(m.get("goal", ""))
    nb = m.get("notebook_id")
    with store.lock:
        rows = store.conn.execute(
            "SELECT id, goal, status, created, budget_json, answer_json FROM missions WHERE id != ? AND archived = 0 AND "
            + ("notebook_id = ?" if nb else "notebook_id IS NULL") + " ORDER BY created DESC LIMIT 500",
            (mission_id, nb) if nb else (mission_id,)).fetchall()
    out = []
    for r in rows:
        if _norm_goal(r["goal"]) != key:
            continue
        try:
            budget = json.loads(r["budget_json"] or "{}")
        except ValueError:
            budget = {}
        try:
            answer = json.loads(r["answer_json"] or "null")
        except ValueError:
            answer = None
        out.append({"id": r["id"], "status": r["status"], "created": r["created"],
                    "model": budget.get("model") if isinstance(budget, dict) else None, "answer": _answer_text(answer)})
        if len(out) >= limit:
            break
    return out


# Saved prompts: questions a person wants to ask again, with {{placeholders}} filled in when used (for example "Forecast
# {{measure}} for {{place}} over the next {{horizon}}"). Kept in this database beside the runs, so they travel with it.
PROMPT_TITLE_MAX = 80
PROMPT_BODY_MAX = 2000
PROMPTS_MAX = 200
_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z][\w ]{0,30}?)\s*\}\}")


def _ensure_prompts(store: Any) -> None:
    with store.lock, store.conn:
        store.conn.execute(
            "CREATE TABLE IF NOT EXISTS saved_prompts (id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, "
            "created REAL NOT NULL, updated REAL NOT NULL, uses INTEGER NOT NULL DEFAULT 0, last_used REAL)")


def placeholders(body: str) -> list[str]:
    seen: list[str] = []
    for m in _PLACEHOLDER.finditer(body or ""):
        name = " ".join(m.group(1).split())
        if name not in seen:
            seen.append(name)
    return seen


def _prompt_row(r: Any) -> dict:
    return {"id": r["id"], "title": r["title"], "body": r["body"], "placeholders": placeholders(r["body"]),
            "created": r["created"], "updated": r["updated"], "uses": r["uses"], "last_used": r["last_used"]}


def _clean_prompt(title: Any, body: Any) -> tuple[str, str]:
    title = " ".join(str(title or "").split())[:PROMPT_TITLE_MAX]
    body = str(body or "").strip()
    if len(body) < 3:
        raise ValueError("a prompt needs at least 3 characters")
    if len(body) > PROMPT_BODY_MAX:
        raise ValueError(f"a prompt is at most {PROMPT_BODY_MAX} characters")
    return (title or " ".join(body.split())[:60]), body


def list_prompts(store: Any) -> list[dict]:
    _ensure_prompts(store)
    with store.lock:
        rows = store.conn.execute("SELECT * FROM saved_prompts ORDER BY COALESCE(last_used, updated) DESC").fetchall()
    return [_prompt_row(r) for r in rows]


def save_prompt(store: Any, title: Any, body: Any) -> dict:
    import uuid
    _ensure_prompts(store)
    title, body = _clean_prompt(title, body)
    now = time.time()
    with store.lock, store.conn:
        if store.conn.execute("SELECT COUNT(*) FROM saved_prompts").fetchone()[0] >= PROMPTS_MAX:
            raise ValueError(f"at most {PROMPTS_MAX} saved prompts; delete one first")
        pid = uuid.uuid4().hex
        store.conn.execute("INSERT INTO saved_prompts (id, title, body, created, updated) VALUES (?,?,?,?,?)",
                           (pid, title, body, now, now))
        row = store.conn.execute("SELECT * FROM saved_prompts WHERE id=?", (pid,)).fetchone()
    return _prompt_row(row)


def update_prompt(store: Any, pid: str, title: Any = None, body: Any = None, used: bool = False) -> dict:
    _ensure_prompts(store)
    with store.lock, store.conn:
        row = store.conn.execute("SELECT * FROM saved_prompts WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise KeyError(pid)
        if used:
            store.conn.execute("UPDATE saved_prompts SET uses=uses+1, last_used=? WHERE id=?", (time.time(), pid))
        if title is not None or body is not None:
            t, b = _clean_prompt(row["title"] if title is None else title, row["body"] if body is None else body)
            store.conn.execute("UPDATE saved_prompts SET title=?, body=?, updated=? WHERE id=?", (t, b, time.time(), pid))
        row = store.conn.execute("SELECT * FROM saved_prompts WHERE id=?", (pid,)).fetchone()
    return _prompt_row(row)


def delete_prompt(store: Any, pid: str) -> None:
    _ensure_prompts(store)
    with store.lock, store.conn:
        if store.conn.execute("DELETE FROM saved_prompts WHERE id=?", (pid,)).rowcount != 1:
            raise KeyError(pid)


def fill_prompt(body: str, values: dict[str, str]) -> str:
    """The prompt with each {{placeholder}} replaced by its value; one with no value is left as written."""
    def sub(m: re.Match) -> str:
        name = " ".join(m.group(1).split())
        value = str(values.get(name, "")).strip()
        return value if value else m.group(0)
    return _PLACEHOLDER.sub(sub, body)
