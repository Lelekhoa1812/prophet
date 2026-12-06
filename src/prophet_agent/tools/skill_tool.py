"""Analyst skills as a runtime tool: the planner lists the playbooks, then reads only the one it needs.

Motivation vs Logic
Motivation: the decision rules a principal analyst follows (profiling, gaps, outliers, censoring, leakage, backtests,
intervals) would bloat the planner prompt if they were always present. A playbook read on demand keeps the prompt short
and puts the detail exactly where a step needs it.
Logic: the tool is pure (same input, same output), so it is marked idempotent. With no name it returns every skill's
name and summary. With a name it returns that skill's summary and body. An unknown name is refused with the valid names,
so the planner corrects itself rather than guessing.
"""
from __future__ import annotations

from typing import Any

from prophet_agent.runtime.runner import Tool
from prophet_agent.skills import list_skills, read_skill

ALLOWED_ARGS = {"name"}


def _run(args: dict, _key: str) -> dict[str, Any]:
    extra = sorted(set(args) - ALLOWED_ARGS)
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: name (optional)")
    name = args.get("name")
    skills = list_skills()
    if name is None:
        return {"skills": skills}
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"name must be one of: {', '.join(s['name'] for s in skills)}")
    asked = name.strip()
    key = resolve_name(asked, [s["name"] for s in skills])
    if key is None:
        raise ValueError(f"unknown skill {asked!r}; valid names: {', '.join(s['name'] for s in skills)}")
    text = read_skill(key)
    summary = next(s["summary"] for s in skills if s["name"] == key)
    out = {"name": key, "summary": summary, "text": text}
    if key != asked:
        out["resolved_from"] = asked
    return out


# Topic words from this tool's own description, mapped to the playbook that covers them. Live: two missions asked for
# "profiling_a_new_dataset" (the description's wording) and spent a call on the refusal.
TOPICS = {"profil": "profile_data", "first-contact": "profile_data", "gap": "missing_data",
          "missing": "missing_data", "outlier": "outlier_shifts", "level-shift": "outlier_shifts",
          "changepoint": "change_regimes", "regime": "change_regimes", "intermittent": "intermittent_demand",
          "zero": "intermittent_demand", "censor": "intermittent_demand",
          "season": "seasonality", "calendar": "seasonality", "smooth": "causal_smoothing",
          "leak": "causal_smoothing", "backtest": "choose_model", "choos": "choose_model",
          "timesfm": "timesfm_control", "flat": "timesfm_control",
          "driver": "forecast_drivers", "covariate": "forecast_drivers", "interval": "forecast_trust",
          "trust": "forecast_trust", "handover": "handover", "deliverable": "handover",
          "conformal": "forecast_combine", "combin": "forecast_combine",
          "kalman": "kalman_features", "knn": "analogue_impute", "imput": "analogue_impute",
          "market": "market_research", "macro": "market_research", "web": "research_playbook",
          "research": "research_playbook", "bayes": "bayesian_shrinkage", "shrink": "bayesian_shrinkage",
          "hierarch": "bayesian_shrinkage"}


def resolve_name(asked: str, names: list[str]) -> str | None:
    """The playbook a name refers to: exact, then an old id, then with spaces and hyphens as underscores, then the closest name, then the
    first topic word it contains. None when nothing matches, so the caller is shown the list."""
    import difflib
    import re
    if asked in names:
        return asked
    from prophet_agent.skills import canonical
    old = canonical(asked) or canonical(re.sub(r"[^a-z0-9]+", "-", asked.lower()).strip("-"))
    if old in names:
        return old          # an old kebab id (Mission 16 rename), as stored ledgers and links still send
    norm = re.sub(r"[^a-z0-9]+", "_", asked.lower()).strip("_")
    if norm in names:
        return norm
    close = difflib.get_close_matches(norm, names, n=1, cutoff=0.75)
    if close:
        return close[0]
    for word, target in TOPICS.items():
        if word in norm and target in names:
            return target
    return None


def skill_tool() -> Tool:
    return Tool("analyst_skill", _run, idempotent=True)


ANALYST_SKILL_SPEC = {
    "name": "analyst_skill",
    "title": "Analyst skills",
    "activity": "Reading an analysis playbook",
    "description": "Read a short analysis playbook when a step needs a decision rule: profiling a new dataset, gaps, "
                   "outliers and level shifts, zeros and intermittent demand, seasonality, smoothing without leakage, "
                   "choosing a model by backtest, TimesFM control, drivers, intervals, and the handover. Call with no name "
                   "to list the playbooks and their summaries, then with a name to read one. Read one before deciding a "
                   "treatment you are not sure of. A playbook states rules and thresholds; the tools' own checks still "
                   "apply.",
    "args": {"name": "optional skill name from the list; leave it out to list all skills with their summaries"},
}
