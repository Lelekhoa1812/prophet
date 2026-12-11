"""Quick answers: one web search and one model reply, for a question that needs a fact rather than a forecast.

Motivation (console run 2026-12-10, FreeRouter): "What is the gold price today?" in a notebook went through the full goal
loop, started four sub-agents and was still working after 30 minutes. A person asking for a current figure wants it in
under a minute, with its source and date. The full run stays one click away for anything that needs a forecast.

The reply is held to what the search returned: the model sees numbered passages, must cite each figure as [n], and every
number in its reply is checked against the passages. A number found in none of them is listed under the answer as not
found in the sources, so nothing reads as verified when it is not. The answer is stored as an ordinary run (mode "quick"),
so search, feedback, export and the activity log treat it like any other.
"""
from __future__ import annotations

import datetime as _dt
import logging
import re
import time
from typing import Any, Callable

QUICK_MODE = "quick"
MAX_SOURCES = 6
PASSAGES_PER_SOURCE = 3
PASSAGE_CHARS = 700
ANSWER_TOKENS = 700
ANSWER_BUDGET_S = 60.0
LABEL = ("Figures are as published by the sources listed, on the dates shown (researched, not measured by Prophet). "
         "This is a quick answer, not a forecast.")
NOT_ANSWERED = ("None of the pages found answered this, so there is no sourced answer. Try other words, or send it as a full "
                "run, which searches official statistics and more pages.")
NOTHING_FOUND = ("The search returned no readable sources for this question, so there is no sourced answer. Try other "
                 "words, or send it as a full run, which searches more widely.")

# A number not glued to a word, a date or a time ("2026-09-09" and "4:19" are not figures; dates are removed first).
_NUMBER = re.compile(r"(?<![\w.\-/:])[-+]?\d+(?:,\d{3})*(?:\.\d+)?")
_DATE_OR_TIME = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b")


def _page_date(raw: Any, today: str | None) -> Any:
    """A source's date, or None when it falls after today: a live BLS page carried 2027-01-13 on 11 December 2026 (its next
    release), which the reply would read as when the figure was published. A day's grace allows for time zones."""
    if not today or not isinstance(raw, str):
        return raw
    try:
        when, now = _dt.date.fromisoformat(raw[:10]), _dt.date.fromisoformat(today[:10])
    except ValueError:
        return raw
    return None if when > now + _dt.timedelta(days=1) else raw


def _sources(research: dict, today: str | None = None) -> list[dict]:
    out = []
    for s in research.get("sources") or []:
        passages = [str(p.get("text") or "")[:PASSAGE_CHARS] for p in (s.get("passages") or [])][:PASSAGES_PER_SOURCE]
        passages = [p for p in passages if p.strip()]
        if not passages:
            continue
        out.append({"n": len(out) + 1, "title": str(s.get("title") or s.get("final_url") or s.get("url") or "")[:200],
                    "url": str(s.get("final_url") or s.get("url") or ""), "date": _page_date(s.get("date"), today),
                    "passages": passages})
        if len(out) >= MAX_SOURCES:
            break
    return out


def build_prompt(question: str, sources: list[dict], today: str) -> str:
    blocks = []
    for s in sources:
        # The headline is quoted as evidence: live, a page headlined "Fed raises rates" was read as not reporting the
        # decision because its passages were the live blog's dot-plot commentary.
        lines = ([f"Headline: {s['title']}"] if s["title"] and not s["title"].startswith("http") else []) + s["passages"]
        body = "\n".join(f"  > {p}" for p in lines)
        blocks.append(f"[{s['n']}] {s['title']} ({s['url']}), dated {s['date'] or 'undated'}\n{body}")
    return (
        f"Today is {today}. Answer the question below from the numbered sources only.\n"
        "Rules:\n"
        "- At most 150 words, plain English, the direct answer first.\n"
        "- Every figure must come from a source passage, copied as written, with its date and a citation such as [2].\n"
        "- Do not calculate, estimate or forecast new figures. If sources disagree, give both with their citations.\n"
        "- If answering needs a calculation (a conversion, a sum, a change), give the sourced inputs it needs, such as "
        "the exchange rate, with their dates and citations, and say the calculation is not done in a quick answer.\n"
        "- Use only sources about the place and body the question names (another country's central bank or agency is "
        "not a source for this one).\n"
        "- For the latest or current value, report the most recently dated figure and write its date as 9 December 2026. "
        "Do not comment on how old it is; that is added after your answer.\n"
        "- A source dated before an event (a decision, a result, a release) cannot report its outcome; one dated on the "
        "event day or later can. Do not assume an event date the sources do not give.\n"
        "- A source's title is part of it: a headline that states a result may be cited for that result.\n"
        "- If the sources do not answer the question, say so in one sentence.\n"
        "- If the question asks for a forecast or an analysis, give what the sources say and end with the sentence: "
        "\"For a forecast, send this as a full run.\"\n\n"
        f"Question: {question}\n\nSources:\n" + "\n\n".join(blocks)
    )


def _digits(token: str) -> str:
    return token.replace(",", "").lstrip("+")


def figures_not_in_sources(answer: str, sources: list[dict]) -> list[str]:
    """Numbers in the answer that no passage contains (citation markers, years and small counts are skipped)."""
    hay = " ".join(" ".join(s["passages"]) for s in sources)
    hay_numbers = {_digits(m.group()) for m in _NUMBER.finditer(hay)}
    hay_numbers |= {n.rstrip("0").rstrip(".") for n in hay_numbers if "." in n}
    text = _DATE_OR_TIME.sub(" ", re.sub(r"\[\d+\]", " ", answer))
    # A written date that is a listed source's own date ("released 19 November 2026", from the page's date) is not a figure
    # the passages must hold; live, the 19 of it was reported as unverified.
    own = {str(s.get("date") or "")[:10] for s in sources if s.get("date")}

    def _own_date(m: re.Match) -> str:
        return " " if any(d.isoformat() in own for d in dates_in(m.group())) else m.group()
    text = _DMY.sub(_own_date, _MDY.sub(_own_date, text))
    missing: list[str] = []
    for m in _NUMBER.finditer(text):
        raw = m.group()
        num = _digits(raw)
        plain = num.lstrip("-")
        if len(plain.replace(".", "")) <= 1:
            continue                                  # "1 of 3", single digits: not a figure worth checking
        if re.fullmatch(r"(19|20)\d\d", plain):
            continue                                  # a year
        if num in hay_numbers or plain in hay_numbers or (("." in plain) and plain.rstrip("0").rstrip(".") in hay_numbers):
            continue
        if raw not in missing:
            missing.append(raw)
    return missing


STALE_DAYS = 31
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DMY = re.compile(r"\b(\d{1,2})\s+" + _MONTH + r",?\s+((?:19|20)\d\d)\b", re.I)
_MDY = re.compile(r"\b" + _MONTH + r"\s+(\d{1,2}),?\s+((?:19|20)\d\d)\b", re.I)
_ISO = re.compile(r"\b((?:19|20)\d\d)-(\d{1,2})-(\d{1,2})\b")


def dates_in(text: str) -> list[_dt.date]:
    """Calendar dates written in the text (9 December 2026, Dec 9, 2026, 2026-12-09). Impossible dates are skipped."""
    found: list[_dt.date] = []
    for d, mon, y in _DMY.findall(text):
        found.append((int(y), _MONTHS[mon[:3].lower()], int(d)))
    for mon, d, y in _MDY.findall(text):
        found.append((int(y), _MONTHS[mon[:3].lower()], int(d)))
    for y, mo, d in _ISO.findall(text):
        found.append((int(y), int(mo), int(d)))
    out = []
    for y, mo, d in found:
        try:
            out.append(_dt.date(y, mo, d))
        except ValueError:
            continue
    return out


def age_note(reply: str, today: str) -> str | None:
    """A line under the answer when the newest date it gives is over STALE_DAYS old, worked out here, not by the model
    (which said a figure from yesterday was "about one month" old). None when it is recent or gives no date."""
    dates = [d for d in dates_in(reply) if d <= _dt.date.fromisoformat(today)]
    if not dates:
        return None
    newest = max(dates)
    days = (_dt.date.fromisoformat(today) - newest).days
    if days <= STALE_DAYS:
        return None
    return (f"The newest date in this answer is {newest.day} {newest.strftime('%B %Y')}, {days} days before today; "
            "a newer figure may exist.")


_DM = re.compile(r"\b(\d{1,2})\s+" + _MONTH + r"(?:,?\s+((?:19|20)\d\d))?\b", re.I)
_MD = re.compile(r"\b" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+((?:19|20)\d\d))?\b", re.I)
_YEAR = re.compile(r"\b((?:19|20)\d\d)\b")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z*_])")
# A sentence about what comes next, or about the time before the event, is not a report of the event's outcome.
_NOT_OUTCOME = re.compile(r"\b(next|will|scheduled|expected|expects?|forecasts?|likely|would|could|may|might|ahead|"
                          r"upcoming|before|previous|previously|prior|earlier|had been|preview)\b", re.I)


def _event_dates(sentence: str, today: _dt.date) -> list[_dt.date]:
    """Dates a sentence names, with a day: "8 December" takes the year written in the sentence ("its December 2026 meeting
    on 8 December"), else the latest year that keeps it on or before today."""
    years = [int(y) for y in _YEAR.findall(sentence)]
    out = []
    for m in [*(_m.groups() for _m in _DM.finditer(sentence)), *((g[1], g[0], g[2]) for g in (_m.groups() for _m in _MD.finditer(sentence)))]:
        day, mon, year = m
        month = _MONTHS[mon[:3].lower()]
        for y in ([int(year)] if year else (years[-1:] or [today.year, today.year - 1])):
            try:
                d = _dt.date(y, month, int(day))
            except ValueError:
                break
            if year or years or d <= today:
                out.append(d)
                break
    return out + [d for d in dates_in(sentence) if d not in out]


def early_citations(reply: str, listed: list[dict], today: str) -> list[tuple[int, _dt.date, _dt.date]]:
    """Citations dated before the event the sentence reports (gap analysis 2026-12-11, D13). A live answer cited a preview
    published on 30 November for "The decision was unanimous" about the 8 December meeting: a page from before an event
    cannot report how it went. A sentence's event is the latest past date it names, or failing that the one named by the
    sentence before it. Sentences about what comes next or what came before are not checked."""
    now = _dt.date.fromisoformat(today)
    dated = {}
    for s in listed:
        try:
            dated[s["n"]] = _dt.date.fromisoformat(str(s.get("date") or "")[:10])
        except ValueError:
            continue
    flagged: dict[int, tuple[int, _dt.date, _dt.date]] = {}
    event = None
    for sentence in _SENTENCE.split(reply):
        past = [d for d in _event_dates(sentence, now) if d <= now]
        if past:
            event = max(past)
        if event is None or _NOT_OUTCOME.search(sentence) or any(d > now for d in _event_dates(sentence, now)):
            continue
        for n in map(int, re.findall(r"\[(\d+)\]", sentence)):
            if n in dated and dated[n] < event and n not in flagged:
                flagged[n] = (n, dated[n], event)
    return list(flagged.values())


_CITE_RANGE = re.compile(r"\[(\d+)\]\s*(?:[-\u2013\u2014]|to)\s*\[(\d+)\]")


def cited_numbers(reply: str) -> set[int]:
    """Every source number the reply cites. "[1]\u2013[5]" cites 1 to 5, not only 1 and 5 (live, 2026-12-11)."""
    out = {int(n) for n in re.findall(r"\[(\d+)\]", reply)}
    for a, b in _CITE_RANGE.findall(reply):
        lo, hi = sorted((int(a), int(b)))
        if hi - lo <= 20:
            out.update(range(lo, hi + 1))
    return out


def link_citations(reply: str, listed: list[dict]) -> str:
    """Each [n] that names a listed source becomes a link to it, so a figure's source is one click away. "[n](" (already a
    link) and numbers no source has are left as written."""
    urls = {s["n"]: s["url"] for s in listed if s.get("url", "").startswith(("http://", "https://"))}

    def sub(m: re.Match) -> str:
        n = int(m.group(1))
        return f"[[{n}]]({urls[n]})" if n in urls else m.group(0)
    return re.sub(r"(?<!\[)\[(\d+)\](?!\()", sub, reply)


_UNANSWERED = re.compile(r"\W*(?:(?:the|these) (?:numbered )?sources? (?:provided |listed |above )?(?:do|does|did) not "
                         r"(?:contain|say|give|report|include|answer|mention|state|show|provide)|none of the (?:numbered )?"
                         r"sources|no (?:numbered )?source (?:gives|says|reports|contains|provides|answers))", re.I)


def compose(question: str, research: dict, ask: Callable[[str], str | None], today: str | None = None) -> dict:
    today = today or time.strftime("%Y-%m-%d")
    sources = _sources(research, today)
    listed = [{"n": s["n"], "title": s["title"], "url": s["url"], "date": s["date"]} for s in sources]
    if not sources:
        return {"status": "not_met", "mode": QUICK_MODE, "answer": NOTHING_FOUND, "sources": [], "unverified": []}
    reply = (ask(build_prompt(question, sources, today)) or "").strip()
    if not reply:
        raise RuntimeError("the model returned no answer")
    # A figure the person gave in the question (a quoted passage's "$12,223.50") is theirs, not one the reply made up.
    missing = figures_not_in_sources(reply, sources + [{"passages": [question]}, {"passages": [s["title"] for s in sources]}])
    # Only the sources the reply cites are listed (the search also returns pages it did not use); none cited lists all.
    cited = cited_numbers(reply)
    if not cited & {s["n"] for s in listed}:
        # Nothing cited: the sources did not answer (a live Vietnam question listed two travel pages under its "not found").
        return {"status": "not_met", "mode": QUICK_MODE, "sources": [], "unverified": [],
                "answer": f"{reply}\n\n{NOT_ANSWERED}\n\n_{LABEL}_"}
    listed = [s for s in listed if s["n"] in cited]
    # A reply that says the sources do not answer, while citing the pages it looked at, was marked met (live: the Fed's
    # December decision). It is not answered, whatever it cites.
    unanswered = bool(_UNANSWERED.match(reply))
    lines = [link_citations(reply, listed)]
    if note := age_note(reply, today):
        lines += ["", note]
    early = [] if unanswered else early_citations(reply, listed, today)
    for n, published, event in early:
        lines += ["", f"Source [{n}] is dated {published.day} {published.strftime('%B %Y')}, before the {event.day} "
                      f"{event.strftime('%B %Y')} event it is cited for, so it cannot confirm what happened then."]
    # Live (2026-12-11): sources 1, 5 and 6 were written as an ordered list, which Markdown numbers from its first item, so
    # the RBA page the reply cited as [6] showed as item 3. Each source is a bullet that carries its own number.
    lines += ["", "**Sources**", ""]
    lines += [f"- **[{s['n']}]** [{s['title'] or s['url']}]({s['url']}){', ' + str(s['date']) if s['date'] else ''}"
              for s in listed]
    if missing:
        lines += ["", "Not found in the sources above, so not verified: " + ", ".join(missing) + "."]
    lines += ["", f"_{LABEL}_"]
    status = "not_met" if unanswered else "met" if not missing and not early else "partial"
    return {"status": status, "mode": QUICK_MODE, "answer": "\n".join(lines),
            "sources": listed, "unverified": missing}


DRAFT_EVERY_S = 0.25


def model_asker(model: str | None, on_text: Callable[[str], None] | None = None) -> Callable[[str], str | None]:
    """A one-shot call to the chosen catalogue model, or to the planner's default chain when none was chosen. With on_text,
    the reply is streamed and its visible text handed over as it grows (at most every DRAFT_EVERY_S), so the person reads
    it as it is written instead of waiting on a spinner."""
    def once(prompt: str) -> str | None:
        from prophet_agent.nim.errors import NimError
        from prophet_agent.nim.transport import preview_text, shared_client
        if model:
            from prophet_agent.nim.providers import MODELS
            provider, models = MODELS[model].provider, [model]
        else:
            from prophet_agent.settings import Settings
            provider, models = Settings().planner_choice()
        client = shared_client(provider)
        msgs = [{"role": "user", "content": prompt}]
        if on_text is None:
            return client.complete(list(models), msgs, max_tokens=ANSWER_TOKENS, budget_s=ANSWER_BUDGET_S).text
        parts: list[str] = []
        last, reply = 0.0, None
        for kind, value in client.stream(list(models), msgs, max_tokens=ANSWER_TOKENS, budget_s=ANSWER_BUDGET_S):
            if kind == "delta":
                parts.append(value)
                if time.monotonic() - last >= DRAFT_EVERY_S:
                    on_text(preview_text("".join(parts)))
                    last = time.monotonic()
            elif kind == "done":
                reply = value
        if reply is None:
            raise NimError(STREAM_CUT)
        return reply.text

    def ask(prompt: str) -> str | None:
        from prophet_agent.nim.errors import Exhausted, NimError
        try:
            return once(prompt)
        except NimError as exc:
            # Live on fr-auto (2026-12-11), two replies in a row ended mid-stream with no final message: treated like a busy
            # gateway, one more try after a pause.
            if not isinstance(exc, Exhausted) and str(exc) != STREAM_CUT:
                raise
            # One more try after a pause: a live fr-auto answer failed on a single gateway 503 that cleared seconds later.
            if on_text is not None:
                on_text("")
            time.sleep(RETRY_PAUSE_S)
            return once(prompt)
    return ask


RETRY_PAUSE_S = 4.0
STREAM_CUT = "stream ended without an answer"


def failure_reason(exc: BaseException) -> str:
    """What went wrong, in plain words, for the person (no exception names, no provider internals)."""
    from prophet_agent.nim.errors import Exhausted, NotConfigured
    if isinstance(exc, NotConfigured):
        return "No model is set up to answer. Add a key in Settings, or choose another model."
    if isinstance(exc, Exhausted):
        return ("The model service did not answer (it was busy or out of quota), even after a second try. Try again in a "
                "minute, or choose another model.")
    if str(exc) == STREAM_CUT:
        return ("The model service stopped before finishing its reply, even after a second try. Try again in a minute, or "
                "choose another model.")
    if isinstance(exc, RuntimeError) and "no answer" in str(exc):
        return "The model returned an empty reply. Try again, or choose another model."
    return "The quick answer could not be completed. Try again, or send it as a full run."


_FILLER = re.compile(r"\b(what|whats|what's|who|whom|which|when|where|how|much|many|is|are|was|were|did|does|do|the|a|an|"
                     r"of|in|on|at|for|to|its|it's|their|right|now|please|tell|me|today|currently|current|latest|last)\b",
                     re.I)


def keyword_query(question: str) -> str:
    """The question as search keywords with "latest" added: "What is Vietnam's latest unemployment rate?" becomes
    "Vietnam unemployment rate latest". A live run searched the question as written and got travel pages for Vietnam."""
    words = _FILLER.sub(" ", re.sub(r"'s\b", "", question.replace("?", " ")))
    words = " ".join(words.split())
    return f"{words} latest".strip() if words else question


# A question that leans on an earlier answer: a selected passage asked about, or a suggested follow-up. Searched as written it
# finds the earlier subject, not what is asked: live, "About this passage ... “$12,223.50 per tonne” What is that in Australian
# dollars?" searched copper prices and found no exchange rate.
_REFERS_BACK = re.compile(r"^\s*About this passage\b|\bThis follows my earlier question\b", re.I)


def refers_back(question: str) -> bool:
    return bool(_REFERS_BACK.search(question or ""))


def search_query(question: str, ask: Callable[[str], str | None] | None) -> str:
    """The text to search for. A self-contained question is searched as asked; one that refers back to an earlier answer is
    first turned into one search query by the model, naming what "that" or "it" refers to. Any failure keeps the question."""
    if ask is None or not refers_back(question):
        return question
    try:
        # Without the date the model filled in its own year: live, "copper price per tonne 9 December 2024" in December 2026.
        reply = ask(f"Today is {time.strftime('%d %B %Y')}. "
                    "Write one web search query, at most 12 words, that finds the facts needed to answer the person's last "
                    "question below. It refers back to an earlier answer, so name what it refers to (for example the "
                    "currency pair or the figure's subject). Search for the underlying fact, such as an exchange rate or "
                    "the latest reading, not for a calculation: a converter page does not print its result. Reply with "
                    "the query only.\n\n" + question[:1500])
    except Exception:                                              # the search still runs on the question as asked
        return question
    line = next((ln.strip().strip("\"'`“”").strip() for ln in (reply or "").splitlines() if ln.strip()), "")
    return line if 3 <= len(line) <= 200 and "\n" not in line else question


def default_research(question: str, key: str) -> dict:
    from prophet_agent.tools.research_tools import web_research_tool
    queries = [question[:200]]
    if (kw := keyword_query(question)[:200]) and kw.lower() != question.lower():
        queries.append(kw)
    return web_research_tool({"queries": queries, "fetch_top": 4, "passages_per_page": PASSAGES_PER_SOURCE,
                              "_premium_search": True}, key)


def _stop_asked(store: Any, mission_id: str) -> bool:
    """Stop was pressed: the run ends as stopped and keeps no answer (the search alone answers nothing)."""
    if not store.mission(mission_id).get("cancel_requested"):
        return False
    store.set_status(mission_id, "cancelled")
    return True


def run(store: Any, mission_id: str, question: str, ask: Callable[[str], str | None],
        research: Callable[[str, str], dict] = default_research,
        rewrite: Callable[[str], str | None] | None = None) -> None:
    """Search, answer and store; on any failure the run ends as failed with the reason in plain words."""
    log = logging.getLogger(__name__)
    try:
        store.set_status(mission_id, "running")
        query = search_query(question, rewrite)
        store.append_event(mission_id, "tool.started", {"key": f"quick:{mission_id}", "tool": "web_research",
                                                        **({"query": query} if query != question else {})})
        found = research(query, f"quick-{mission_id}")
        store.append_event(mission_id, "tool.done", {"key": f"quick:{mission_id}", "tool": "web_research",
                                                     "sources": len(found.get("sources") or [])})
        if _stop_asked(store, mission_id):
            return
        answer = compose(question, found, ask)
        if store.mission(mission_id).get("cancel_requested"):
            # Stop pressed while the answer was being written: it is finished and checked, so it is kept, labelled.
            store.set_answer(mission_id, {**answer, "stopped": True, "kept": "finished"})
            store.set_status(mission_id, "cancelled")
            return
        store.set_answer(mission_id, answer)
        store.set_status(mission_id, "completed")
    except Exception as exc:                                       # the person sees a reason, never a stack trace
        log.warning("quick answer failed: %s: %s", type(exc).__name__, str(exc)[:200])   # transport errors are redacted
        try:
            store.set_answer(mission_id, {"status": "not_met", "mode": QUICK_MODE, "answer": "",
                                          "reason": failure_reason(exc)})
            store.set_status(mission_id, "failed")
        except Exception:
            log.warning("quick answer could not record its failure")
