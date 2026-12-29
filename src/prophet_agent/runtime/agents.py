"""Agent types: what a delegated sub-agent may use, know and be asked to return.

Motivation vs Logic
Motivation: one prompt cannot make a good researcher, a careful analyst and a sceptical verifier at the same time. Claude
Code, Codex and OpenCode all define agent types as small files (a description, a tool allowlist, a prompt) so the parent can
pick a role and the role limits what the agent can touch. Prophet does the same, in code, because its tools are code.
Logic: an ``AgentType`` names the tools it may call (always intersected with the tools the mission has), the playbooks it is
shown first, a short role prompt, and a step budget. The parent chooses a type and writes a brief; the brief is what the
sub-agent works from, because it does not see the parent's history. A type never widens the parent's tools. ``notes`` is
every agent's own working memory and is added to each.
"""
from __future__ import annotations

from dataclasses import dataclass

from prophet_agent.skills import read_skill

MAX_PARALLEL = 4          # sub-agents that may run at once from one plan step
MAX_AGENTS = 24           # sub-agents a mission may start in total (cost control: each is a full loop of model calls)


@dataclass(frozen=True)
class AgentType:
    name: str
    description: str
    tools: tuple[str, ...]
    skills: tuple[str, ...] = ()
    steps: int = 12
    role: str = ""


_COMMON = ("notes", "analyst_skill")

TYPES: dict[str, AgentType] = {t.name: t for t in (
    AgentType(
        "general", "A flexible helper for a self-contained step that fits no other type. Gets every tool the mission has.",
        tools=("*",), steps=12,
        role="You are a general sub-agent. Do the brief, nothing more, and report what you found with the evidence."),
    AgentType(
        "researcher",
        "Finds and reads outside sources on the web (news, policy, central banks, market reports) and returns dated, "
        "cited findings. Useful for events that drive a forecast: FX, commodities, equities, demand tied to "
        "policy, weather or news.",
        tools=("web_research", "web_search", "web_fetch", "find_in_page", "extract_page_charts", "extract_page_tables",
               "extract_text_figures", "download_web_data", "download_market_prices", "search_open_data", "download_open_data", "market_benchmark", "official_outlook",
               "event_calendar", "recession_probability", "prediction_markets", "inspect_data", "sandbox_python", *_COMMON),
        skills=("research_playbook",), steps=20,
        role="You are a research sub-agent. A few different angles usually help: plan them, search them together, read the best "
             "passages, follow up on what is missing, and you can stop once new searches add nothing. Every claim you report has "
             "a source id, a date and a quote that appears in the fetched text. Look for the strongest evidence against "
             "your answer as well as for it, and list it under contrary, each piece with its date. Give each figure its unit, "
             "the date it is for (as_of, as the source gives it) and its source id. Say what you could not find. Never put a "
             "number in your report that a tool did not print. Use a sandbox cell to read a file you downloaded, work out a "
             "figure from it or save a series, not to search: the sandbox has no network."),
    AgentType(
        "analyst",
        "Takes one slice of the data (one column, entity, period or defect) and analyses it down to the atomic level with "
        "Python: profile, decompose, test, compare, and report what it means for the forecast.",
        tools=("sandbox_python", "inspect_data", "detect_anomalies", "build_drivers", "save_table", "search_open_data",
               "download_open_data", "download_market_prices", "control_lab", "driver_scan", *_COMMON),
        skills=("profile_data",), steps=14,
        role="You are an analysis sub-agent. Small cells that print what they find work best. A number you chose because none was "
             "found is an assumption: list it as one beside every result it feeds. Read the data before you "
             "decide. Report findings with the numbers the cells printed, the decision you recommend and why, and the "
             "files you wrote (run id and path)."),
    AgentType(
        "modeler",
        "Runs forecasts and backtests and measures what helps TimesFM: baselines, control options, combinations.",
        tools=("sandbox_python", "timesfm_forecast", "backtest_series", "panel_backtest", "control_lab", "driver_scan",
               "forecast_report", "simulate_season", *_COMMON),
        skills=("choose_model", "timesfm_control"), steps=14,
        role="You are a modelling sub-agent. Compare against baselines on the same origins, adopt a treatment only when "
             "the lab or backtest says it helped, and report scores with the baseline each was measured against."),
    AgentType(
        "verifier",
        "A sceptical second reader. Re-computes the figures and checks the claims of a draft answer or another agent's "
        "report against the data and tool outputs, and returns what holds and what does not.",
        tools=("sandbox_python", "inspect_data", "backtest_series", "validate_table", "bind_series", *_COMMON), steps=10,
        role="You are a verification sub-agent. You do not build anything new. For each claim you were given, re-compute "
             "it from the data or from a stored output (carry the earlier run's file), and report holds, fails or cannot "
             "check, with the number you got. A claim you cannot reproduce is reported as such, never as holding. "
             "bind_series only when validate_table has accepted that same file."),
    AgentType(
        "principal_analyst",
        "States what table the question needs, collects pages, and reads why a download failed. It does not bind the "
        "series name and it does not forecast.",
        tools=("web_search", "web_fetch", "web_research", "find_in_page", "state_table_claim", "diagnose_source",
               "extract_page_tables", "download_web_data", "download_market_prices", *_COMMON),
        steps=12,
        role="You state the table claim, collect pages, and read each diagnosis. A file name is not the series. "
             "You do not bind a series and you do not forecast. Report the claim, the signals, and the candidate ids."),
    AgentType(
        "data_scientist",
        "Maps columns, reshapes a candidate in the sandbox, and checks it. A cell that runs is not an accepted table.",
        tools=("sandbox_python", "inspect_data", "validate_table", "fuse_sources", "calibrate_overlap", *_COMMON),
        steps=12,
        role="You map columns to the claim, reshape bytes in the sandbox, and call validate_table. You do not download "
             "and you do not bind. Report the verdict and the files the cells wrote."),
)}


def get(name: str | None) -> AgentType | None:
    return TYPES.get(str(name or "general").strip().lower())


def describe() -> str:
    """The agent types as planner-facing lines."""
    return "\n".join(f"- {t.name}: {t.description} Tools: {'all' if t.tools == ('*',) else ', '.join(t.tools)}."
                     for t in TYPES.values())


def allowed(agent: AgentType, available: dict) -> dict:
    """The mission's tools this type may use."""
    if agent.tools == ("*",):
        return dict(available)
    return {n: available[n] for n in agent.tools if n in available}


def playbooks(agent: AgentType) -> str:
    """The playbooks an agent type is shown first, as text. A missing playbook is skipped, not an error: a type can name
    one before it is written."""
    parts = []
    for name in agent.skills:
        try:
            parts.append(f"Playbook {name}:\n{read_skill(name)}")
        except KeyError:
            continue
    return "\n\n".join(parts)


HEALTH_CLASSES = ("met", "repeat_stop", "out_of_steps", "no_report", "other")


def health(steps: list[dict]) -> dict:
    """How a mission's sub-agents ended, read from its stored steps, and how their own web searches went.

    Motivation vs Logic
    Motivation (owner, 2026-12-01): sub-agents failed often and came back short. Rounds 20261201-100524 and -105237: 14 of 67
    met their brief, 31 stopped on a repeated call, 16 ran out of steps, 5 gave no report; in -105237, 343 of 622 of their
    search queries failed on every backend. The panel now records this per mission, so a change is judged on its rounds, not by hand.
    Logic: each stored sub-agent report is classed by its status and reason; a report is usable when it has text and its
    sub-agent made at least one successful call of its own (what the lead can build on); the web_research calls in its own evidence (seeded
    results from the lead and answered repeats left out) count queries and those that every search backend failed."""
    counts = dict.fromkeys(HEALTH_CLASSES, 0)
    pivots = queries = failed_queries = sourceless = research_calls = usable = scaffolds = 0
    for step in steps or []:
        out = step.get("output") if isinstance(step, dict) else None
        if not (isinstance(out, dict) and out.get("kind") == "subagent"):
            continue
        reason = str(out.get("reason") or "")
        if out.get("status") == "met":
            cls = "met"
        elif "no written answer" in reason:
            cls = "no_report"
        elif "repeating the same step" in reason:
            cls = "repeat_stop"
        elif out.get("status") == "checkpoint" or "out of steps" in reason:
            cls = "out_of_steps"
        else:
            cls = "other"
        counts[cls] += 1
        own_ok = 0
        for h in out.get("evidence") or []:
            if not isinstance(h, dict):
                continue
            if h.get("kind") == "pivot":
                pivots += 1
            if (h.get("kind") == "tool" and not h.get("seeded") and "result" in h and not h.get("error")
                    and not str(h.get("note") or "").startswith("this call was already")
                    and not (isinstance(h.get("result"), dict) and h["result"].get("ok") is False)):
                own_ok += 1
            if (h.get("tool") != "web_research" or h.get("seeded")
                    or str(h.get("note") or "").startswith("this call was already")):
                continue
            res = h.get("result") if isinstance(h.get("result"), dict) else {}
            research_calls += 1
            queries += len(res.get("searched_queries") or res.get("queries") or [])
            failed_queries += len(res.get("search_diagnostics") or [])
            sourceless += 0 if res.get("sources") else 1
        text = str(out.get("answer") or "").strip()
        if text.startswith("PARTIAL REPORT:"):
            scaffolds += 1          # the harness's hand-back of what a stopped sub-agent read, not a report it wrote
        usable += 1 if text and own_ok else 0
    total = sum(counts.values())
    return {"subagents": total, **counts, "met_share": round(counts["met"] / total, 3) if total else None,
            "usable_reports": usable, "scaffold_reports": scaffolds, "pivots": pivots, "research_calls": research_calls, "research_calls_without_source": sourceless,
            "queries": queries, "queries_failed_everywhere": failed_queries}
