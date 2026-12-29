<p align="center">
  <img src="docs/images/logo.png" alt="Prophet" width="96">
</p>

<h1 align="center">Prophet</h1>

<p align="center">
  <strong>Ask your spreadsheets and the public web questions in plain language. Get cited numbers, checked forecasts, charts and reports you can audit.</strong>
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="React 19" src="https://img.shields.io/badge/React-19-20232A?logo=react&logoColor=61DAFB">
  <img alt="TimesFM 3" src="https://img.shields.io/badge/forecasts-TimesFM%203-B5651D">
  <img alt="SQLite WAL" src="https://img.shields.io/badge/store-SQLite%20WAL-003B57?logo=sqlite&logoColor=white">
  <img alt="Status: research prototype" src="https://img.shields.io/badge/status-research%20prototype-E0A040">
</p>

<p align="center">
  <img src="docs/images/notebook-answer.png" alt="A notebook answering a question about two regions, with a growth comparison table and a six-month forecast" width="860">
</p>

## Contents

- [Why Prophet](#why-prophet)
- [What it does](#what-it-does)
- [Real questions, real answers](#real-questions-real-answers)
- [Quick start](#quick-start)
- [Using the console](#using-the-console)
- [How it works](#how-it-works)
- [Project layout](#project-layout)
- [Integrations](#integrations)
- [Development and checks](#development-and-checks)
- [Documentation](#documentation)
- [Status and limits](#status-and-limits)
- [Licence and notices](#licence-and-notices)

## Why Prophet

- **Answers show their working.** Every answer keeps the steps, the code that ran, what it printed and the sources it used. A figure without a source is flagged, not presented as fact.
- **Forecasts earn their place.** Each forecast is backtested against simple baselines on your own history, so you can see whether the model beats a naive guess. When it does not win, the answer says so.
- **Work can wait, and resume.** A run is a durable mission on SQLite. It survives a restart, resumes from the last recorded step, and never repeats a finished tool call. It stops and asks you when a decision is yours to make.
- **You control what leaves the machine.** The server listens on loopback only. Each notebook can switch web research off and choose which model providers may see its data, and a per-notebook sharing record says what is on.

## What it does

### Ask in plain language

Create a **notebook**, add one or more files and ask. A notebook keeps its files, its standing instructions, the kept tables it produced and the thread of questions and answers, so a follow-up question starts from where the last one ended.

- **Formats:** CSV, Excel (`xlsx`, `xlsm`, `xlsb`, `xls`), OpenDocument, Parquet and zipped bundles. Uploads are capped at 50 MB per file.
- **Messy workbooks:** hidden sheets, title rows, merged headers and several tables on one sheet are detected and reported. A damaged or password-protected file is flagged in words, not dropped.
- **Large files:** a CSV or Parquet file with more than 500,000 rows is queried where it sits, and only the small grouped result comes back. Totals come from every row, not a sample.
- **Cleaning and joins:** every cleaning step and join runs as code, and the thread keeps that code and its printed output.

<p align="center"><img src="docs/images/start-screen.png" alt="The start screen with quick actions and the message box" width="860"></p>

### Questions that pause for you

Prophet asks a structured question when a decision is genuinely yours, rather than guessing. Question cards show one question at a time, with numbered options, a free-text "something else", skip per question and a review step before anything is sent.

- **Plan first.** Turn it on and the forecast writes a plan and waits for your approval, or your change, before the first tool runs.
- **Approve actions.** Turn it on and any step that saves something outside the answer, or sends text to a service outside this machine, waits for your approval.
- **Needs you.** The sidebar lists every run that is waiting for you, and the activity panel shows what each one is doing now.
- **Checkpoints.** A long run pauses at a checkpoint. Continue, answer now, or resume it later from the thread.

### Forecasts with a baseline check

TimesFM 3 produces a point forecast and an 80% likely range. Prophet scores the same series against naive and seasonal baselines on the last windows of your history, so the forecast's claim is always tested.

- **Backtests:** walk-forward windows, with the error of each model shown per window (`backtest_series`, `BacktestWindows`).
- **Drivers:** promotion, holiday and event flags, and a driver map that records which factor moves the outcome, in which direction, how large, and from which source (`build_drivers`, `driver_map`, `driver_scan`).
- **Scenarios and reconciliation:** what-if forecasts (`scenario_forecast`), forecasts that agree across levels (`reconcile_forecasts`), and calibrated intervals (`calibrate_intervals`).
- **Panels and leagues:** one score per entity and model across a whole panel (`panel_backtest`), and season simulations with match-level scoring (`simulate_season`, `league_backtest`).
- **Anomalies:** unusual points are sorted into explained by a known event, explained by a driver, and unexplained (`detect_anomalies`, `event_calendar`).
- **Watches and drift:** a stored forecast can be watched; when its actuals arrive, the watch says whether they landed inside the range, and a drift check flags a run whose errors have moved (`ForecastWatchPanel`, `DriftAlert`).
- **Track record:** delivered forecasts are scored against a plain "no change from the last figure" guess once the real figure is published, measured from files on this computer (`TrackRecordSection`).

<p align="center"><img src="docs/images/forecast-range.png" alt="A six-month forecast table with 80% likely ranges and the backtest result" width="860"></p>

### Research and sources

Prophet can read the web and open data when a question needs it, and it says which source each figure came from.

- **Web research:** search, fetch a page, read it in full, search inside a stored page, or run a structured research pass with sub-agents (`web_search`, `web_fetch`, `find_in_page`, `web_research`).
- **Open and official data:** search and download open-data sources and official series, and market prices (`search_open_data`, `download_open_data`, `official_series`, `download_market_prices`).
- **Outlooks and markets:** official outlooks, market benchmarks, prediction markets and recession and risk-regime indicators, each with its date and basis (`official_outlook`, `market_benchmark`, `prediction_markets`, `recession_probability`, `risk_regime`).
- **Tables and figures in documents:** tables and charts are pulled from pages and PDFs, a source is diagnosed when it does not parse, and figures are checked against the text they came from (`extract_page_tables`, `extract_page_charts`, `extract_text_figures`, `diagnose_source`, `validate_table`, `state_table_claim`).
- **Fusing sources:** series from different sources are bound to one definition, and overlaps are calibrated before they are joined (`bind_series`, `fuse_sources`, `calibrate_overlap`).
- **Citations:** each cited figure is traced to its source. A figure that cannot be traced is reported as untraced, not presented as sourced.

<table>
<tr>
<td width="50%" valign="top">

**Forecast backtest with drivers.** Promotion and Christmas flags cut MASE from 0.717 to 0.499 on a three-year weekly series. The best simple baseline scores 1.246. *Synthetic demo data.*

<img src="docs/images/backtest-drivers.png" alt="Backtest table comparing TimesFM with and without drivers against naive baselines, followed by a 12-week forecast with 80% ranges">

</td>
<td width="50%" valign="top">

**Anomaly hunt.** Fifteen unusual weeks, sorted into explained by promotions, explained by Christmas, and unexplained, each with the reason it was or was not explained. *Synthetic demo data.*

<img src="docs/images/anomaly-explained.png" alt="Answer listing unusual weeks grouped as explained by promotions, explained by Christmas, and unexplained">

</td>
</tr>
<tr>
<td width="50%" valign="top">

**Cleaning a messy workbook.** A hidden sheet, a duplicate row and blank units are reported, then totals by region are computed from the cleaned table. *Synthetic demo data.*

<img src="docs/images/cleaning-workbook.png" alt="Answer profiling a workbook with a hidden sheet, one duplicate row and blank unit cells, and totals by region">

</td>
<td width="50%" valign="top">

**Reusing an earlier analysis.** A saved synthetic notebook reopens with its answer, growth table and six-month forecast intact.

<img src="docs/images/regional-demand-reuse.png" alt="A saved notebook answering which region is growing faster, with a growth comparison table and a forecast table">

</td>
</tr>
</table>

### Quick answers, quick forecasts and temporary chats

- **Quick answer.** One web search and one cited reply, usually under a minute, for a current figure or fact. It does not read a notebook's files. Quick answers are idempotent: a retry with the same key returns the first answer and runs no second search.
- **Quick forecast.** A one-off forecast from a file, with no notebook around it. It keeps its own history, which the command palette searches.
- **Temporary chat.** Starts the next quick forecast as a chat that is not kept in your history or search, and is deleted 24 hours after it ends.
- **Full run.** The default for a notebook question: forecasts, checks and the full set of outputs, usually several minutes.

<p align="center"><img src="docs/images/chart-promo-drivers.png" alt="Weekly units with promotion and Christmas weeks shaded, and a 12-week forecast with 80% and 40% ranges" width="860"></p>

### Charts, workbooks and reports

Each chart shows the history, the forecast and its likely range, and marks any promotion or Christmas weeks it was given. The numbers behind every chart are saved beside it as a CSV.

- **Charts:** PNG and SVG, built inside the analytics sandbox.
- **Workbooks and reports:** XLSX, DOCX and PDF report packs with a cover that states the basis of the figures.
- **Kept tables:** cleaned data, joins and features can be kept as versioned, immutable tables and reused by later questions (`save_table`, `derived/<name>.csv`).
- **Checksums:** every produced file carries a SHA-256 in a manifest, so you can check what you downloaded.
- **Reproducibility bundle:** a zip with the code cells, inputs and outputs (with their hashes), the configuration, the event log and a README that says what rerunning should reproduce.

<table>
<tr>
<td width="50%" valign="top">

**Intermittent demand.** Weekly units for a spare part that is often zero. The expected demand from a method built for sparse demand (TSB) is set against the 52-week average. Synthetic demo data.

<img src="docs/images/chart-intermittent-forecast.png" alt="Weekly units for the last 52 weeks, then about 2.6 expected units a week for 12 weeks, against a 52-week average of about 3.3">

</td>
<td width="50%" valign="top">

**Two channels over three years.** Monthly units for Online and Stores, from a saved synthetic analysis.

<img src="docs/images/chart-channels-monthly.png" alt="Line chart of monthly units for Online and Stores from January 2023 to December 2025">

</td>
</tr>
<tr>
<td width="50%" valign="top">

**Six-month forecast.** The Online series with its point forecast and likely range.

<img src="docs/images/chart-online-forecast.png" alt="Monthly Online units with a six-month forecast and shaded likely range">

</td>
<td width="50%" valign="top">

**Large file, charted.** Monthly revenue for 2024, computed from a 1.1 million row file.

<img src="docs/images/chart-monthly-revenue.png" alt="Line chart of total monthly revenue for 2024, around five and a half to five and eight-tenths million dollars">

</td>
</tr>
</table>

### Notebooks you can keep

- **Standing instructions.** Facts the agent must respect in every question in a notebook (units, currency, fiscal calendar, known events).
- **Sharing controls.** Web research on or off per notebook, and a choice of which configured model providers may receive its data. Every question shows what is on, and a question that would break the rule is refused before anything runs.
- **Forks and rewinds.** Fork a notebook to try another path. A rewind hides a forecast and can be undone.
- **Pin, archive, rename, search.** Keep the notebooks you use, archive the rest, and search across notebooks, questions and answers.
- **Export.** Export a notebook as Markdown, or download all of its files as one zip.
- **Saved prompts and commands.** Save a prompt you reuse, and find it with the command palette.

<p align="center"><img src="docs/images/regional-demand-reuse.png" alt="A saved notebook answering which region is growing faster" width="860"></p>

### Models and privacy

Prophet plans with the model providers you configure. Keys live in a git-ignored `.env` file (or the environment) and are never printed, stored in a ledger or committed. The settings screen shows each key masked, with the result of its last check.

| Kind | Providers |
|---|---|
| Hosted | NVIDIA NIM (the default planner, with failover between its keys and models), Claude, ChatGPT, Gemini, Grok, Matilda, OpenRouter, FreeRouter |
| On this device | Ollama, vLLM, and Strata (connected, never started by Prophet) |

- **Local models.** Settings, Model providers, then Ollama or vLLM. Prophet detects the machine (OS, chip, memory and GPU backend), offers the matching installer, starts and stops the server, and downloads a model you name or one you pick from LLMFit's ranking for this hardware. See [docs/prophet/LOCAL_INFERENCE.md](docs/prophet/LOCAL_INFERENCE.md).
- **Usage budgets.** Tokens used per model over the last 1, 7 and 30 days, against ceilings you set, with an estimate of cost from prices you enter.
- **Audit log.** The event log between two times can be exported as JSON or CSV.
- **Data export and clearing.** Everything the ledger holds can be exported as one JSON file. Clearing data needs the exact phrase, and keeps settings, keys and usage records.

### Durable, idempotent runs

A run is a durable mission. Every model decision and tool result is stored before the run moves on, so an interrupted run resumes without asking the model again for finished work. A tool call that finished is never repeated. A non-idempotent call that a crash left half-finished is not retried; the mission stops with `outcome_unknown` so you can decide.

Analytics code runs in a restricted child process with read-only inputs, a memory cap on Linux, a time limit and an audit hook that blocks writes outside the run's folder. It is a guardrail, not isolation, so open only files you trust.

## Real questions, real answers

These are unedited answers from Prophet. The datasets in the first set are synthetic demo files, so the figures are illustrative, not observed results.

The second set is a live run from 28 December 2026: the Reserve Bank of Australia cash rate and a five-year range, asked as a notebook question by a research panel. It ran 42 research sub-agents, read public sources, and kept the figures with their citations. Those figures are as the run cited them; they have not been independently verified.

<p align="center"><img src="docs/images/live-run-thread.png" alt="A notebook thread with the RBA cash-rate question, the activity panel listing 42 research sub-agents and the message box with its icon controls" width="860"></p>

<p align="center"><img src="docs/images/live-run-drivers.png" alt="A driver table from the RBA cash-rate run, listing inflation, employment, GDP, global rates, exchange rate and market pricing as drivers, each with its direction and its cited source" width="860"></p>

The screenshots show a model-key banner because the copy used to take them has no key configured. Nothing in them was sent to a model.

## Quick start

**Requirements**

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node.js, to build the web console
- An NVIDIA NIM API key for the default planner (or another provider's key, set in Settings)
- Apple silicon: the TimesFM 3 runtime is installed through MLX (`timesfm[mlx]`), so the install needs it.

**Install and run**

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate && uv pip install -e ".[dev]"
cp .env.example .env              # add at least one NVIDIA_NIM_API_KEY_n
(cd web && npm install && npm run build)
PYTHONPATH=src python -m prophet_agent.api
```

Open <http://127.0.0.1:8010>, choose **Notebook**, attach a file and ask a question.

Settings you may want:

| Variable | What it does |
|---|---|
| `PROPHET_API_PORT` | The port the API listens on (default `8010`) |
| `PROPHET_HOME` | The folder for data (`data/`), default is the repository. Point it at a scratch folder to try Prophet without touching your data |
| `PROPHET_API_URL` | Where the Vite development server proxies `/api` (default `http://127.0.0.1:8010`) |
| `PROPHET_CONSOLE_DEV=1` | Lets the API accept writes from the Vite development server on port 5173. Off by default |

For the console in development, run `cd web && npm run dev` next to the API and open <http://127.0.0.1:5173>.

**Run models on this device (optional).** Settings, Model providers, then Ollama or vLLM. See [docs/prophet/LOCAL_INFERENCE.md](docs/prophet/LOCAL_INFERENCE.md).

## Using the console

| Keys | Does |
|---|---|
| `Ctrl K` or `⌘ K` | Search everything and run a command |
| `Ctrl /` or `⌘ /` | Show the shortcut sheet |
| `Enter` | Send the question |
| `Shift Enter` | New line in the question |
| `@` | Mention a file in the question |
| `/` | Pick a skill or tool for the question |
| `Esc` | Close a dialog or menu |

The layout is three panels on a wide screen: the sidebar with notebooks, quick forecasts and the **needs you** list; the thread; and the activity panel with the background tasks, the sub-agents, the code that ran and the outputs. On a phone it is one column, with the sidebar and activity panel behind their buttons. Controls that are icons carry a tooltip and a label for screen readers, and the state of an on/off switch shows in its fill, not in colour alone.

## How it works

```mermaid
flowchart LR
    Q[Question] --> P[Planner<br/>model providers]
    P -->|tool call| T[Tools<br/>profile, sandbox, forecast, research]
    T -->|stored result| L[(Event log<br/>SQLite WAL)]
    L --> P
    P -->|needs a decision| U[Structured question]
    U -->|answer| P
    P --> A[Answer, charts,<br/>workbooks, reports]
```

A durable goal loop plans, acts and evaluates. Each model decision and tool result is stored before the run moves on, and a finished tool call is never repeated. Analytics code runs in a restricted child process; everything it writes is listed with a checksum. Sub-agents research one question each in their own lane and report back to the main thread.

## Project layout

| Area | Location |
|---|---|
| Model access, key pool, failover, schema-bound output | `src/prophet_agent/nim/` |
| Model providers, local inference: device detection, installers, Ollama, vLLM, LLMFit | `src/prophet_agent/local_llm/` |
| Durable runtime, event log, ledger, questions | `src/prophet_agent/runtime/` |
| Notebooks, sources, kept tables, sharing | `src/prophet_agent/notebooks.py`, `src/prophet_agent/datasets.py` |
| Forecast maths and TimesFM 3 | `src/prophet_agent/forecast/` |
| Tools the agent calls | `src/prophet_agent/tools/` |
| Web research, open data and source extraction | `src/prophet_agent/research/`, `src/prophet_agent/opendata/`, `src/prophet_agent/source_table/` |
| Sandboxed analytics and artefacts | `src/prophet_agent/sandbox/`, `src/prophet_agent/artifacts/` |
| Versioned prompt contracts and skills | `src/prophet_agent/prompts/`, `src/prophet_agent/skills/` |
| Synthetic demand data for backtests | `src/prophet_agent/synth/` |
| HTTP API (missions, notebooks, settings, usage, local inference) | `src/prophet_agent/api/` |
| MCP bridge for other agents | `src/prophet_agent/mcp_server.py` |
| Web console | `web/` |

## Integrations

- **HTTP API.** Create notebooks, upload files, send turns, poll, answer questions, stop, and download outputs. Every write takes an `Idempotency-Key`, so a retry after a timeout does not run twice. See [API.md](API.md).
- **MCP server.** Twelve tools for Claude, Cursor and other MCP clients: create a notebook, add a file, ask, poll, answer, stop, continue, answer now, list files, run a quick forecast and list notebooks. The bridge holds no state and no keys.

```bash
claude mcp add prophet -e PYTHONPATH=/absolute/path/to/prophet/src -- /absolute/path/to/prophet/.venv/bin/python -m prophet_agent.mcp_server
```

## Development and checks

```bash
scripts/check.sh            # offline gate: Python tests without the real model, web tests, typecheck, corpus check
scripts/check.sh --real     # also the real TimesFM 3 tests (Apple silicon, cached weights)
cd web && ./node_modules/.bin/tsc --noEmit && npm run build
```

There is no hosted CI: `scripts/check.sh` is the gate, and it is run locally before a change is pushed. Please run it and the web typecheck before opening a pull request. [CLAUDE.md](CLAUDE.md) has the working conventions used in this repository.

## Documentation

- [API.md](API.md): HTTP routes, the MCP server, the guarantees and the limits.
- [docs/prophet/ARCHITECTURE.md](docs/prophet/ARCHITECTURE.md): locked design decisions, including the licence gate.
- [docs/prophet/GOAL.md](docs/prophet/GOAL.md): completion criteria and the evidence behind them.
- [docs/prophet/LOCAL_INFERENCE.md](docs/prophet/LOCAL_INFERENCE.md): Ollama, vLLM, LLMFit and Strata on your own machine.
- [docs/prophet/ANALYST_PLAYBOOK.md](docs/prophet/ANALYST_PLAYBOOK.md): how Prophet works a dataset, and the checks it makes before it forecasts.
- [docs/prophet/DATASETS.md](docs/prophet/DATASETS.md) and [docs/prophet/DATASET_LICENCES.md](docs/prophet/DATASET_LICENCES.md): the real-world series used for stress tests and their licence wording.
- [docs/prophet/EVALS.md](docs/prophet/EVALS.md): offline mission evals, which replay recorded runs through the goal loop with no model or network.

## Status and limits

- **Research prototype.** Prophet is not a deployed product and is not connected to any ERP or production system.
- **Accuracy bar not met.** The goal is a 15% improvement over the best baseline on the synthetic benchmark. It is not met, and no result in this repository claims that it is. The evidence is in [docs/prophet/GOAL.md](docs/prophet/GOAL.md).
- **Synthetic figures.** Numbers from the built-in data generator are synthetic. Label every figure as synthetic replay, real staging, or measured.
- **Live research is cited, not verified.** A figure from the web is only as good as its source. Check the citation before you rely on it.
- **Not a substitute for judgement.** Prophet reports what its data and sources show, with their limits. A decision that depends on the forecast needs a person to own it.

## Licence and notices

- **Project licence:** Apache License 2.0, see [LICENSE](LICENSE). Copyright 2026 Dang Khoa Le.
- **TimesFM 3 weights** are released for non-commercial research use. Do not use outputs for commercial decisions, client deliverables or paid services. The licence gate is in [docs/prophet/ARCHITECTURE.md](docs/prophet/ARCHITECTURE.md), and [NOTICE.md](NOTICE.md) has the full notices.
- **Analytics sandbox:** a guardrail, not isolation. Open only files you trust.
- **Examples:** the screenshots use synthetic datasets, except the live run, which uses public sources as cited at the time.
