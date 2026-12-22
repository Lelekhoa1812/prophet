name: research_playbook
title: Research playbook
summary: Outside research and indirect effects: angles, sources, evidence for and against, and joining findings into one view.
aliases: web-research-playbook

# Research playbook

Research answers a question. Collecting facts about a topic does not.

**Choose the angles.** Write the question as one sentence. List what would have to be true for each plausible answer, and research that. Use the research plan's factors as a start, and drop or add angles as you learn.

**Follow the chain.** For each factor that matters, write the links from cause to outcome, then look for evidence on each link:
- Direct: what changes first, and for whom.
- Response: what people, firms, governments, rivals and markets do about it.
- Knock-on: what those responses change next, including effects that offset the first one.
- Social and political: who gains, who loses, who can block it, and what is seen as fair.
- Limits: capacity, law, money, time and trust.
A chain is as strong as its weakest link: name that link. Comparable cases, such as the same policy elsewhere or an earlier shock of the same kind, are usually better evidence than theory.

**Search.**
1. Start with primary sources: statistics offices, central banks, regulators, courts, legislation, company filings, the study itself. Name a `family` in `web_research` only when you also want that series' official data pages. For what has been measured or tried before, search with `kind` "studies": it finds published research with abstracts.
2. Use plain wordings a person would type, several different ones at once. When results miss the question, change the words or the kind of source, and shorten the query. Use `recency` for what moves, and `exclude_urls` for what you have read.
3. Read the page that settles a point with `web_fetch` and `queries`. A search snippet is a lead, not a fact.
4. Search for the opposite conclusion on purpose, at least once for each main finding.
5. Stop when a round brings no new independent source and no new claim, or when the open points would not change the answer.

**Weigh.**
- Closeness to the fact, date, method, independence, and what the author gains from being believed. Two copies of one wire story are one source.
- A figure needs its date, unit and definition. A source with no date is background.
- Where sources disagree, find out why (definition, period, method) before choosing. Report the disagreement when it stays open.
- A single weak source is reported as unconfirmed. Searched for and not found is a result: say so.

**Join it up.** Findings listed by topic are not an answer. State the overall view, how the factors add up or cancel, which one or two carry most of the weight, how sure you are, the best argument against it, and what would change it. Keep apart what the sources say and what you infer.

**Report (when you are a sub-agent).** One claim per line with its source id, address, date and a short exact quote, then the evidence against, the conflicts and the gaps. Your inference goes last and is labelled as yours. Never put a number in the report that no tool printed.
