# Prophet API

Prophet is a local forecasting and spreadsheet-analysis agent. This document is for **other agents and scripts** that want to use it as a tool: ChatGPT, Claude, Cursor, or your own code acts as the brain, and Prophet does the data work (profiling files, running sandboxed Python, forecasting with TimesFM 3, producing charts and reports).

Everything here is plain HTTP and JSON on your own machine. Prophet sends data out only to services you turn on: the model providers in Settings (NVIDIA NIM by default; a notebook can limit which providers receive its data), and, when a run needs them, web search and page fetch (switched off per notebook), open-data sources (`download_open_data`, `download_web_data`) and market-price sources (`download_market_prices`). Local providers (Ollama, vLLM, Strata) run on your own machine. Each run's downloads are listed by `GET /api/missions/{id}/fetched`.

## Start the server

```bash
PYTHONPATH=src .venv/bin/python -m prophet_agent.api      # http://127.0.0.1:8010
```

Requirements: a `.env` with NVIDIA keys (`/api/health` reports `nim_keys_configured`). The server binds to 127.0.0.1 only and accepts loopback host names only. Browser writes are accepted only from the console's own origins; see [Browser writes](#browser-writes). Scripts and agent tools that send no `Origin` header are fine.

Three settings are read from the environment that starts the server (the shell or launcher), not from `.env`:

| variable | default | meaning |
|---|---|---|
| `PROPHET_API_PORT` | `8010` | the port the server listens on |
| `PROPHET_ALLOWED_ORIGINS` | empty | extra browser origins allowed to write, comma separated (see [Browser writes](#browser-writes)) |
| `PROPHET_MAX_RUNNING` | `6` | missions that may run at once (see [Running-mission limit](#running-mission-limit)) |
| `PROPHET_CONSOLE_DEV` | unset | `1` accepts browser writes from the Vite dev server on port 5173 (see [Browser writes](#browser-writes)); any other value does not |
| `PROPHET_SCORECARD_REFRESH` | on | `0` stops the daily read of published figures that scores past forecasts |

## The idea in one minute

1. Create a **notebook**. It is a durable workspace that keeps files, kept tables and a thread of questions.
2. **Upload files** to it (any number, any spreadsheet type). Prophet profiles each one in the background.
3. Send a **turn**: a plain-language goal such as "total sales by region, then forecast the next 8 weeks". Prophet plans, runs code, forecasts, and writes an answer.
4. **Poll** the turn until it finishes. If it needs a decision it pauses with a structured question; answer it and it continues.
5. **Download** the files it produced (charts, workbooks, reports, kept tables).

Only one turn runs at a time per notebook (a second one returns `409`). A turn can be stopped at any point.

## Conventions

- Base URL `http://127.0.0.1:8010`, JSON bodies, UTF-8. A JSON write must send `Content-Type: application/json`; any other body type gets `415`. The two raw file-upload routes take file bytes and are exempt.
- Ids are opaque strings. Do not parse them.
- Errors are `{"detail": "<message in words>"}` with a meaningful status: `404` unknown id; `409` busy, conflicting, or an `Idempotency-Key` reused for a different request; `413` too large (a file over 50 MB, a JSON body over 1 MB, or a zip download over 512 MB); `415` a body that is not JSON; `422` invalid input (a validation error is worded in `detail`, one phrase per problem, not as a list of error objects); `429` the running-mission limit is reached (send again after `Retry-After`); `503` no model key; `500` an error nobody planned for, in the same JSON shape (the server log has the details); `502` an open-data source did not answer a refresh.
- Timestamps are Unix seconds.
- A response of 1 KB or more is gzip-compressed when the request sends `Accept-Encoding: gzip`. Zip and image downloads are not recompressed.
- Paging: `limit` (default 50, at most 200) and `offset`. `GET /api/notebooks`, `GET /api/datasets` and `GET /api/notebooks/{nid}/turns` return a bare JSON array and send the next offset in an `X-Next-Offset` header when another page exists. The header is absent on the last page. `GET /api/missions` pages the same way: `X-Next-Offset` is sent when another page exists, and the header is absent on the last page. Its `limit` is at most 200.
- `GET /api/search?q=` takes at most 200 characters of `q`.

## Browser writes

A browser may write only from the console. Allowed origins:

- `http://127.0.0.1:8010` or `http://localhost:8010` (the API's own port);
- `http://127.0.0.1:5173` or `http://localhost:5173` (the Vite dev server), **only when the server starts with `PROPHET_CONSOLE_DEV=1`**. Without it a page on port 5173 gets `403`, because any local page on that port could otherwise clear the data or start an install (audit F-01, 2026-12-23). Set the variable in the shell that starts the API when you run the console in dev mode;
- the origin that the request's own `Host` header names, so a console served from the same host and port works;
- each origin in `PROPHET_ALLOWED_ORIGINS`, for example `https://console.example.test:8443,http://127.0.0.1:5180`. The variable is read from the environment on every request.

Any other origin gets `403` and nothing is written. A request with no `Origin` header (scripts, curl, the MCP bridge, the panel loop) is always allowed.

The Vite dev server proxies `/api` to the API with `changeOrigin: false`. The request keeps the browser's own `Host` (for example `localhost:5173`), so it passes the same-host rule even if the dev server moves to another port. Set `PROPHET_ALLOWED_ORIGINS` when a front end's origin differs from the `Host` it sends.

## Notebooks

### Create and list

```bash
curl -s -X POST localhost:8010/api/notebooks -H 'content-type: application/json' -d '{"title":"Q3 sales"}'
curl -s localhost:8010/api/notebooks
```

`POST` returns the notebook; `GET` returns rows with `id`, `title`, `sources`, `turns`, `status` (of the latest turn) and `updated`.

### Read everything about a notebook

```bash
curl -s localhost:8010/api/notebooks/$NID
```

Returns the notebook plus `sources`, `tables` (kept tables), `turns` and `version`, a digest of that body. Send it back as `?since=<version>` and an unchanged notebook answers `{"unchanged": true, "version": ...}` without the body. `404` no such notebook.

Each row of `GET /api/notebooks` has `id`, `title`, `created`, `updated`, `pinned`, `turns` and `sources` (counts) and `status` (of the newest turn).

### Rename, set standing instructions, archive

```bash
curl -s -X PATCH localhost:8010/api/notebooks/$NID -H 'content-type: application/json' \
  -d '{"title":"Q3 sales","instructions":"Amounts are in AUD. Fiscal year starts 1 July.","archived":false}'
```

`instructions` (up to 2000 characters) are shown to the planner on every turn.

## Sources (files)

### Upload

Send the **raw file bytes** as the request body. Give the file name in the `X-File-Name` header (percent-encode non-ASCII), or `?name=` for quick scripts.

```bash
curl -s -X POST localhost:8010/api/notebooks/$NID/sources \
  -H 'X-File-Name: orders%20Q3.xlsx' --data-binary @"orders Q3.xlsx"
```

Returns the source immediately (`status: "profiling"`). Identical bytes already in the notebook return the existing source with `duplicate: true`.

Supported inputs include delimited text (CSV, TSV and other delimiters, any common encoding, header row anywhere), Excel (`xlsx`, `xlsm`, `xlsb`, `xls`), OpenDocument (`ods`), Parquet, Feather, and gzip, bzip2 or zip archives that contain these. Hidden sheets are listed but not read. Several tables on one sheet are flagged. Damaged or password-protected files are reported, never "repaired" silently.

### Status and what Prophet found

`GET /api/notebooks/{nid}` lists each source with:

| field | meaning |
|---|---|
| `status` | `profiling`, `ready`, `needs_attention`, `failed` |
| `included` | whether questions can read it |
| `card.sheets[]` | per sheet or table: `sheet`, `rows`, `header_row`, `columns`, `issues` |
| `card.hidden_sheets` | sheets that were not read |
| `error` | the reason, in words, when `failed` or `needs_attention` |

Poll until no source is `profiling`.

### Include, exclude, remove

```bash
curl -s -X PATCH localhost:8010/api/notebooks/$NID/sources/$SID -H 'content-type: application/json' -d '{"included":false}'
curl -s -X PATCH localhost:8010/api/notebooks/$NID/sources/$SID -H 'content-type: application/json' -d '{"removed":true}'
```

Excluded files are not mounted into the sandbox and are left out of the planner's context.

## Turns (questions and work)

### Send a turn

```bash
curl -s -X POST localhost:8010/api/notebooks/$NID/turns -H 'content-type: application/json' \
  -H 'Idempotency-Key: turn-2026-12-23-001' \
  -d '{"goal":"Total revenue by region, then forecast the next 8 weeks with a range."}'
# {"id":"<turn id>","seq":1}
```

A turn returns `201` with `{"id","seq"}`. Besides `goal`, the body takes `model` (a catalogue id), `plan_first`, `approve_actions` and `time_limit`; `temporary` applies to quick forecasts only and is ignored here. `404` no such notebook; `409` busy or conflicting; `422` invalid input; `429` running limit; `503` no usable planner.

`goal` is 3 to 2000 characters. The planner sees the notebook's instructions, a card per included file, the kept tables and a summary of the last turns, so follow-ups like "now split that by product" work.

`approve_actions` (optional, default false): when true, a step that saves a table to the notebook or sends text outside this machine waits for the person's Approve or Reject before it runs. Web search, page fetches and downloads never wait, and a quick forecast with no notebook has nothing to save to, so it never asks. `plan_first` (optional, default false): when true, a plan is written and waits for Approve or a change before the first tool runs. The same fields are accepted on `POST /api/missions`. `time_limit` (turns only, optional, default true): when false the run works until it finishes, with no partial answer after 90 minutes.

**Idempotency-Key** (optional, on this route and on `POST /api/missions`): a key of 1 to 200 characters that you choose and keep for one request. A repeat with the same key and the same body returns the first turn (or mission) and starts nothing. The same key with a different body returns `409`. A key is used once per notebook (for a mission, once for all missions). Keys are kept in the mission database, so they survive a restart. A request refused before a row exists (`422`, `429`, or `503` from the planner gate) does not use its key, so retrying it is a fresh attempt. A `503` after the turn or mission was created still binds the key: a retry with the same key and body returns the first id and starts nothing. Without the header, every request starts a new turn.

### Running-mission limit

At most `PROPHET_MAX_RUNNING` missions run at once in one server process (default 6; a value below 1 or not a number means 6). Starting another one returns `429` with `Retry-After: 30` and writes nothing. The limit applies to a new turn, quick forecast or quick answer, a resume, a continue or answer-now, an answer that restarts a run, and a side request. The panel loop runs four at a time, so it fits under the default.

### Poll a turn

```bash
curl -s "localhost:8010/api/missions/$TURN?after=0"
```

A turn is a mission. Fields:

| field | meaning |
|---|---|
| `status` | see below |
| `answer` | when finished: `{"status":"met","answer":"<markdown>"}`, or the stored answer object when it could not finish. Its `reason` is for developers; show `outcome` instead |
| `outcome` | `{"status", "reasons": [...], "developer": {...}}`. Each reason has `code`, `user_reason` (plain words), `next_step`, and where relevant `checks` (`[{name, plain}]`), `figures` (untraced numbers) or `which` (the allowance that ran out). `developer` holds the planner's own text and the failed check names |
| `progress` | the latest status line: `checklist_done`, `checklist_total`, `next` and `elapsed_s`; `null` before the first one |
| `events` | ordered records; pass `after=<last seq>` to read only new ones |
| `steps` | the ledger of plan, act, ask and evaluate steps with their outputs |
| `questions` | open questions awaiting you |
| `cancel_requested` | `true` once a stop was asked for; the run may still be finishing its step. Turn rows carry it too |
| `draft` | the answer text while it is being written, not yet checked; `null` once the answer is stored |

`after_step=<idx>` returns only the steps with a larger index; without it every step is returned. An unknown id returns `404`.

Reason codes: `blocked_by_check` (a required check did not pass), `unverified_figures` (figures not traced to a tool result), `stalled` (the same step kept repeating), `answered_now` (you asked for the answer now), `answered_at_limit` (the run worked for its time limit), `budget_spent` (a checkpoint), `not_settled`, `impossible`, `failed`, `outcome_unknown`, `cancelled`. A `met` or `completed` turn has no reasons.

`partial` means the run finished with a best answer that was not verified as met. The turn's `status` and the answer's `status` are both `partial`, and `answer` holds the text, labelled as partial. It is a final status, not a failure: the answer and every step are kept, and the person can ask again with more detail. A `partial` turn happens when:

- a required check still failed after the planner had two chances to fix it (reason `blocked_by_check`, with `checks`);
- a figure in the answer could not be traced to a tool result, including a met answer that fails this trace (reason `unverified_figures`, with `figures`);
- the planner kept repeating the same step, and the answer was written from the findings made before that (reason `stalled`);
- the person asked for the answer now, with `answer-now` (reason `answered_now`);
- the run worked for 90 minutes (waiting for an answer from you does not count), so the answer was written from what it had (reason `answered_at_limit`);
- the answer was otherwise not settled (reason `not_settled`).

A `partial` turn can carry more than one reason. Its `stalled` reason comes only from a partial answer whose reason says the analysis kept repeating the same step; a turn that stalled with no answer to write has status `stalled` instead.

Statuses: `created`, `running`, `waiting_user`, `checkpoint`, `interrupted`, `completed`, `met`, `partial`, `failed`, `stalled`, `impossible`, `iteration_budget`, `budget_exhausted`, `outcome_unknown`, `cancelled`. Working states are `created` and `running`. `waiting_user` needs an answer. `checkpoint`, `budget_exhausted` and `iteration_budget` pause for continue or answer-now. `interrupted` can be resumed. Final statuses are `completed`, `met`, `partial`, `failed`, `stalled`, `impossible`, `outcome_unknown` and `cancelled`.

A good poll loop waits 2 seconds between calls and stops on any final status. Latency is measured, not promised: across 60 finished research missions on one machine (23 December 2026), the median run took about 45 minutes and 9 in 10 finished within about 95. Short questions can finish in well under that. `GET /api/stats/run-time` gives the figures for your own runs. Use `progress` to show how far a run has got.

### Resume an interrupted turn

A restart, or another process holding the database past every retry, can leave a turn `interrupted`. Resume reads the finished steps back and continues; it does not repeat them.

```bash
curl -s -X POST localhost:8010/api/missions/$TURN/resume       # 202: continue from the ledger
```

Resume returns `404` for an unknown id and `503` when no planner is configured. It returns `429` when the running-mission limit is reached, before it checks the state, so a turn that is not `interrupted` can get `429` while the limit is full; otherwise it returns `409` unless the turn is `interrupted`. Poll the turn again afterwards.

### Continue or answer now at a checkpoint

A part of the work ends at a checkpoint when its time or tool-call allowance is spent. Nothing is lost: every step is kept.
A turn also has 90 minutes of working time in all: at that point it writes a partial answer by itself and starts no further
sub-agents. Ask a follow-up turn in the same notebook to carry the work on. Pressing continue at an earlier checkpoint
starts the 90 minutes again.

```bash
curl -s -X POST localhost:8010/api/missions/$TURN/continue       # 202: next part with a fresh allowance
curl -s -X POST localhost:8010/api/missions/$TURN/answer-now    # 202: write the answer now, labelled partial
```

Both check the running-mission limit first, so they return `429` when it is reached, whatever the turn's state. Otherwise they return `409` unless the turn is at a checkpoint (`checkpoint`, or the older `budget_exhausted` and `iteration_budget`). Poll the turn again afterwards.

Continue takes an optional body, `{"model": "<catalogue id>"}`, that plans the next part on that model instead of the notebook's default. An unknown or unavailable model returns `422`, and a planner that is not configured returns `503`. A success returns `202` with `{"id", "status": "running"}`.

### Answer a question

When `status` is `waiting_user`, `questions` holds items in the AskUserQuestion shape:

```json
{"id":"<question id>","questions":[
  {"question":"Which column is the date?","header":"Date column","multiSelect":false,
   "options":[{"label":"order_date","description":"Looks like day-level dates"},
              {"label":"ship_date","description":"Only filled for shipped orders"}]}]}
```

Answer by header:

```bash
curl -s -X POST localhost:8010/api/questions/$QID/answer -H 'content-type: application/json' \
  -d '{"answers":{"Date column":"order_date"}}'
```

Keys are the question `header`. A single-choice answer is a string and a multi-select answer is a list of strings. The value may be one of the offered labels or your own free text (the UI's "Other"). The turn resumes.

### Stop

```bash
curl -s -X POST localhost:8010/api/missions/$TURN/cancel     # {"status":"cancelling"} or the final status
```

Safe to call on a finished turn. A paused turn (`checkpoint`, `budget_exhausted`, `iteration_budget` or `interrupted`) is closed the same way and ends `cancelled`.

### List the thread

```bash
curl -s "localhost:8010/api/notebooks/$NID/turns?limit=50&offset=0"    # X-Next-Offset when more follow
```

## Produced files and kept tables

Charts, workbooks and reports from a forecast run:

```bash
curl -s localhost:8010/api/missions/$TURN/artifacts     # [{"run_id","files":[{"path","sha256","bytes"}],"forecast":{...,"history_note","provenance_label"},"history":[...]}]
curl -OJ localhost:8010/api/artifacts/$RUN_ID/out/forecast.xlsx
```

Each file carries a `sha256` so a calling agent can verify what it downloaded.

Zip downloads (`/api/missions/{id}/repro`, `/api/missions/{id}/data`, `/api/notebooks/{nid}/data`) are written to a temporary file and streamed. One over 512 MB returns `413`.

Tables the analysis chose to keep (cleaned data, joins, features) are versioned and immutable:

```bash
curl -s localhost:8010/api/notebooks/$NID/tables
curl -s localhost:8010/api/notebooks/$NID/tables/$NAME/versions
curl -OJ "localhost:8010/api/notebooks/$NID/tables/$NAME/download?version=2"   # omit version for the latest
```

Kept tables are available to later turns as `derived/<name>.csv`.

### Panel backtests (one score per entity and model)

A panel backtest scores every entity against each model. The summary lists the panels a mission ran, and the entities are paged so a large panel stays readable:

```bash
curl -s localhost:8010/api/missions/$TURN/panels                       # [{"step","entities","models","overall","wins","best_overall","coverage_80",...}]
curl -s "localhost:8010/api/missions/$TURN/panels/$STEP/entities?page=1&page_size=25&sort=mase:timesfm&order=desc"
```

Each entity row gives `best_model` (lowest finite MASE, so lower is better) and `mase` for every model. `sort` is `entity`, `best`, or `mase:<model>`. `order` is `asc` or `desc`. `page_size` runs from 1 to 200. Bad paging or sort returns 422. An unknown mission or step returns 404.

### Reproducibility bundle (download)

A zip a person can keep and check, built from what the mission stored:

```bash
curl -OJ localhost:8010/api/missions/$TURN/repro        # prophet-<id>-repro.zip
```

It holds the code cells, the inputs and outputs with their sha256 (`hashes.json`), the ledger, the configuration (prompts, budget, packages), the events, the mission record, the answer and a `README.txt`. It is read-only and never includes `.env` or key-shaped text. Inputs over 200 MB are listed by hash and not copied. The README says that rerunning the same code on the same input should give the same figures. The bundle does not rerun anything, so checking the figures needs a fresh run. The download is streamed from a temporary file; over 512 MB it returns `413`.

### Data sharing per notebook

Each notebook may switch web research off and limit which configured model providers receive its data. Defaults keep everything on.

```bash
curl -s localhost:8010/api/notebooks/$NID/sharing     # {"web_research": true, "providers": null, "available": [{"name","label","enabled","ready"}]}
curl -s -X PUT localhost:8010/api/notebooks/$NID/sharing -H 'content-type: application/json' \
     -d '{"web_research": false, "providers": ["claude"]}'
```

Only the fields sent change. `providers: null` allows every configured provider. An empty list allows none. An unknown provider or a non-boolean `web_research` returns 422, and an unknown notebook returns 404.

The rules apply where the work runs, not only in the UI:

- With web research off, the web search, fetch and research tools are left out of every mission in the notebook, including sub-agents and the automatic research step.
- A new question naming a model from a provider the notebook does not allow returns 409 and writes no turn. Without a named model, the first allowed provider that is turned on and ready is used; if none is, the turn returns 409.
- Continue, answer-now and resume check the same rule and return 409 before anything changes. An automatic part that would break the rule is not started; the mission waits at its checkpoint.
- While a provider list is restricted, the notebook's title is not improved by a model call; the fallback title stays.

Changes apply to questions asked after the change and to parts that start after it. Quick forecasts (no notebook) are not covered by these settings.

## One-off quick forecasts (no notebook)

```bash
curl -s -X POST localhost:8010/api/datasets?name=weekly.csv --data-binary @weekly.csv     # {"id": ...}
curl -s -X POST localhost:8010/api/missions -H 'content-type: application/json' \
  -H 'Idempotency-Key: forecast-weekly-001' \
  -d '{"goal":"Forecast the next 8 weeks","dataset_ids":["<id>"]}'
curl -s "localhost:8010/api/missions?limit=50&offset=0"
```

`POST /api/missions` returns `201` with `{"id"}`. Its body is `goal`, and optionally `dataset_ids` (up to 10), `model` (a catalogue id), `temporary` (kept out of history and search, deleted after it ends), `denied_tools` (tools turned off for this answer), `plan_first` and `approve_actions`. An unknown model or a missing dataset returns `422`; no usable planner returns `503`. It takes the same `Idempotency-Key` header as a turn (see [Send a turn](#send-a-turn)). Polling, answering, stopping and artifacts are the same as for turns.

`POST /api/quick-answers` and `POST /api/notebooks/{nid}/quick-answers` (one web search and one cited reply) return `201` with `{"id"}`. Their body is `goal`, and optionally `model` and `temporary` (quick forecasts only). They take the `Idempotency-Key` header in the same way. A retry after a timeout with the same key and body returns the first answer and runs no second search or model call; the same key with another body returns `409`. A request refused before a row exists does not use its key. A `503` after the answer was created still binds the key and returns the first id.

`PATCH /api/missions/{id}` changes `archived`, `title` (at most 60 characters) and `pinned`; only the fields you send change, and the reply is `{"id", ...the changed fields}`. A blank `title` returns `422` (it was `409` before 2026-12-23), the same class of error as a name over 60 characters.

In `GET /api/missions/{id}/artifacts`, `forecast` holds `config`, `point`, `q10`, `q50`, `q90`, `periods`, `history_note` and `provenance_label`, and is `null` for an analysis run. A panel run has `forecast: null` and `panel_series`, one `{name, history, point, q10, q90}` per series.

`GET /api/missions/{id}/suggestions` returns rules-only follow-ups, with `"pending": false` and no model call, when every model the planner could use is over its token budget (see Settings, usage and export). Otherwise a model's proposal may follow in a later read (`pending: true` first).

`GET /api/datasets` pages the uploaded and open-data files the same way (`limit`, `offset`, `X-Next-Offset`).

## Local inference (Ollama, vLLM, LLMFit)

Slow work answers `202` with a job; poll `GET /api/local/jobs/{id}` (status `queued`, `running`, `succeeded`, `failed` or
`cancelled`, `progress` 0..1 or null, `detail`, the last 120 `log` lines) and stop it with `POST /api/local/jobs/{id}/cancel`.
Model ids are checked against a strict pattern before they reach a command line.

| Route | What it does |
|---|---|
| `GET /api/local/status[?refresh=true]` | Device (OS, chip, memory, GPU backend), each runtime's install state, version, install plan and server state, recent jobs |
| `POST /api/local/install` `{runtime: ollama\|vllm\|llmfit}` | Runs the install plan for this device (409 with the reason when it cannot run here) |
| `POST /api/local/ollama/start` `{context_length?}` / `POST /api/local/ollama/stop` | Start `ollama serve` with that window; stop only a server Prophet started |
| `POST /api/local/ollama/pull` `{model}` | Download a tag or `hf.co/<user>/<repo>:<quant>`; switches the Ollama provider on when done |
| `POST /api/local/ollama/delete` `{model}` | Remove a downloaded model |
| `POST /api/local/vllm/download` `{model}` | Download a Hugging Face repo's weights into the HF cache |
| `POST /api/local/vllm/serve` `{model, max_model_len?}` | Download if needed, then serve it (stops the running model first); switches vLLM on |
| `POST /api/local/vllm/stop` / `POST /api/local/vllm/delete` `{model}` | Stop Prophet's vLLM server; delete a model's cached files |
| `GET /api/local/llmfit?use_case=&runtime=&min_fit=&capability=&known_only=&q=&limit=` | LLMFit's ranking for this machine, each row with `ollama_tag` and `vllm_id` resolved |

Local models appear in `GET /api/settings` under the `ollama` and `vllm` providers (`local: true`) with ids
`ollama/<tag>` and `vllm/<repo>`; each model has `servable` (its server offers it now). Pass that id as `model` when
starting a mission or a notebook turn.

## Search, notes, feedback and prompts

- `GET /api/search?q=&limit=` finds quick forecasts, notebooks and questions whose title, question, answer or instructions contain every word of `q`. `q` is at most 200 characters; `limit` is 1 to 100. Temporary chats are not searched.
- Notes, feedback, flags and prompts check the type of each field before anything is written. A text field must be a string, and `used` must be `true` or `false`. A wrong type is `422`, not coerced (`"false"` is not `false`).

## Impact map, scorecard and forecast watches

| Call | What it does |
|---|---|
| `GET /api/missions/{id}/impact-map` | The factors the run recorded: route to the outcome, direction, size, basis, confidence and source, with any measure given two values. `empty: true` when none were recorded |
| `GET /api/scorecard` | Past forecasts scored against the published figures and a "no change" guess, as the daily refresh last wrote them, with the state of that refresh. `outcomes` holds, per league, the match forecasts from season simulations: matches scored and still to play, their mean Brier score and that of the league's usual home/draw/away rates |
| `GET /api/forecast-watches` | Each watched forecast: `waiting`, `inside`, `outside` or `unavailable`, with a message and the next date |
| `POST /api/forecast-watches` `{"mission_id", "step"}` | Watch a stored forecast (`step` from `GET /api/missions/{id}/forecasts`). Watching it again returns the same watch |
| `DELETE /api/forecast-watches/{watch_id}` | Stop watching |

## Other routes, by area

These routes are served as well. Each line gives the method and path, what it does, and the status codes it can return beyond `200` (a read or an action that succeeds returns `200`; a create returns `201`, a start `202`, a delete with no body `204`).

### Notebooks, turns and rewinds

- `POST /api/notebooks/{nid}/turns/{turn_id}/rewind`: returns the notebook to the point before this question. Later questions are hidden, not deleted, and Undo restores them until a question is sent. The reply carries the text to put back in the message box. `404` no such question; `409` the checkpoint is busy or refused.
- `POST /api/notebooks/{nid}/turns/{turn_id}/fork` (`201`): a new notebook that starts from the point before this question. The original is not changed. `404`, `409` as for rewind. Body (optional): `{"title": "..."}`.
- `GET /api/notebooks/{nid}/rewinds`: the rewinds of a notebook that Undo can still restore.
- `GET /api/notebooks/{nid}/activity`: the panel for a notebook. This round is its newest question; files come from every question, grouped by it.
- `GET /api/notebooks/{nid}/export.md`: the notebook as Markdown. `404` no such notebook.
- `DELETE /api/notebooks/{nid}`: permanently removes the notebook, its kept tables, its turns' run folders and the files it added. A dataset a quick forecast still uses is kept. `409` while Prophet is still working in the notebook (stop it first) or still reading its files (try again in a moment).

### Quick forecasts and missions

- `POST /api/missions/{mission_id}/rewind`: hides a quick forecast and gives back its message, with Undo. For a notebook question use the notebook route. `404`, `409` as above.
- `POST /api/rewinds/{rewind_id}/undo`: restores a rewound question or forecast. `404`, `409`.
- `DELETE /api/missions/{mission_id}`: deletes a quick forecast. `404` no such quick forecast; `409` while it is running.
- `GET /api/missions/{mission_id}`: one mission's snapshot. `404` no such mission.
- `GET /api/missions/{mission_id}/export.md`: the run as Markdown. `404`.
- `GET /api/missions/{mission_id}/same-question`: other runs of the same question in the same place, newest first, each with its model and answer text. `404`.
- `GET /api/missions/{mission_id}/usage`: model calls and tokens this run used, its sub-agents included, as the providers reported them. `404`.
- `GET /api/missions/{mission_id}/activity`: the right-hand panel for one mission: main thread, code runs, sub-agents, files, tools and skills. `404`.
- `GET /api/missions/{mission_id}/artifacts`: the forecast and analysis runs that produced files, each with its forecast figures and, for a panel run, one chart-ready series per entity (`panel_series`).
- `GET /api/artifacts/{run_id}/{name}`: one produced file, by its run and its name (the name may contain slashes). `404` no such file.
- `GET /api/missions/{mission_id}/backtests`: the window rows of each single-series backtest the run ran, one block per series. `404`.
- `GET /api/missions/{mission_id}/drift/tracked`: each stored forecast, checked against the actuals that have arrived in its source run since it was made. `404`.
- `POST /api/missions/{mission_id}/drift`: whether the actuals since a stored forecast fell outside its 80 percent band more or less often than 20 percent. `404`, `422` invalid input.
- `POST /api/missions/{mission_id}/sides` (`202`): starts a `/btw` side request beside a full run. Body: `{"goal": "/btw ...", "request_key": "...", "model": "<catalogue id>"}`. `404` no such run; `409` the running-mission limit or the policy refuses it; `422` the goal is not a `/btw` request or is invalid; `503` the planner is not configured.
- `GET /api/missions/{mission_id}/sides`: the side requests started from this run. `404`.
- `GET /api/missions/{mission_id}/agents`: the sub-agent roster of a run. `404`, `422`.
- `GET /api/missions/{mission_id}/agents/{agent_id}`: one sub-agent's brief, status, report and whole session (plans, tool results, board reads, evaluations). `404`.
- `GET /api/missions/{mission_id}/agents/{agent_id}/transcript`: a sub-agent's transcript. `404`, `422`.
- `GET /api/needs-you`: runs waiting for the person's answer, quick forecasts and notebook questions alike.
- `GET /api/research/span?...`: the text a citation span names, read from the stored page. No network: a span that matches no stored text is reported as not found.

### Data, files and open data

- `GET /api/datasets/{dataset_id}`: one uploaded or open-data file's record. `404`.
- `GET /api/datasets/{dataset_id}/file`: the uploaded file itself, so it can be saved or shown. `404`.
- `POST /api/datasets/{dataset_id}/refresh` (`201`): fetches an open-data file again from its source as a new snapshot. The old file is kept as it was. `404` no such file; `409` an upload, which has no source to fetch from; `422` invalid input; `502` the source did not answer.

### Feedback, flags, notes and prompts

- `GET /api/feedback/summary`: counts of the current ratings across all answers, with the reasons given for a thumbs down.
- `GET /api/missions/{mission_id}/feedback`: the feedback given on one run. `404`.
- `POST /api/missions/{mission_id}/feedback` (`201`): records a rating (`rating`, `reason`, `note`, each a string). `404`, `409`, `422` a wrong type or value.
- `POST /api/missions/{mission_id}/flags` (`201`): flags a passage of an answer (`quote`, `note`). `404` no such answer; `409` refused for this run; `422` invalid input.
- `DELETE /api/missions/{mission_id}/flags/{flag_id}`: removes a flag. `404`.
- `GET /api/missions/{mission_id}/notes`: notes the person sent to this run while it worked, each with when the planner first read it (`null`: not yet).
- `POST /api/missions/{mission_id}/notes` (`201`): a note for a full run that is working, or paused at a checkpoint; the planner reads it at its next step. A quick answer has no next step, and a run that has ended has none either (`409`: ask a follow-up instead). `404`, `422`.
- `PATCH /api/missions/{mission_id}/notes/{note_id}`: changes the text of a note the planner has not read yet. `404`, `409` already read, `422`.
- `DELETE /api/missions/{mission_id}/notes/{note_id}`: withdraws a note the planner has not read yet. `404`, `409` already read.
- `GET /api/prompts`: saved prompts, most recently used first, each with the `{{placeholders}}` it asks for.
- `POST /api/prompts` (`201`): saves a prompt (`title`, `body`). `422` invalid input.
- `PATCH /api/prompts/{pid}`: changes a prompt, including `used` (`true` or `false`). `404`, `422`.
- `DELETE /api/prompts/{pid}` (`204`): deletes a prompt. `404`.

### Playbooks, statistics and history

- `GET /api/skills`: the analysis playbooks a person can invoke with `/`: name, title and a one-line summary.
- `GET /api/skills/{name}`: one playbook, with its body. `404`.
- `GET /api/stats/overview`: how Prophet has been used here: runs by outcome and kind, per day, run times, ratings and the commonest failures.
- `GET /api/track-record`: delivered forecasts recorded per target, with their latest scores against what was published since.

## Settings, usage and export

| route | what it does |
|---|---|
| `GET /api/settings` | Limits, the planner's provider and model choices, and each provider's keys as a masked form (`nvapi-...abcd`) with the last key check. Keys are never returned in full. `database_bytes` is the size on disk of the mission database file plus its write-ahead log (`prophet.sqlite-wal`), in bytes; `0` when neither exists. Nothing is trimmed for it: the ledger keeps all its detail |
| `PUT /api/settings` | A partial update. Send only what changes, for example `{"agent": {"part_steps": 200}}`, `{"llm": {...}}`, `{"nim": {"keys": [...]}}` or `{"providers": {"claude": {"keys": [...]}}}`. A masked key in a list keeps the stored key. Every value is checked before anything is saved, so a refused save changes nothing. A numeric limit outside its bounds (for example `part_steps` 5 to 1000) is refused, never clamped. A key list holds at most 16 keys of at most 256 characters |
| `POST /api/settings/test-keys?provider=nim` | Sends one 1-token request to the provider for each of its keys. **This is a real call to that provider.** The result for each key (`valid`, `invalid` or `untested`, with the HTTP code) is saved, so the planner stops using an invalid key. No key or generated text is returned. `503` when the provider is not configured |
| `GET /api/settings/export` | Everything the ledger holds as one JSON download: missions, steps, events, questions, notebooks, sources, the datasets listing and the settings. Keys and `.env` are not included. A table cut at 50,000 rows is named under `truncated` |
| `POST /api/settings/clear-data` `{"confirm": "delete all data"}` | Deletes missions, notebooks, uploads, kept tables and sandbox output. Settings, keys, usage records and model checks are kept. The exact phrase is required (`422` otherwise). `409` while a mission is running |
| `GET /api/usage` | Tokens used per model over the last 1, 7 and 30 days, with the ceilings set in Settings |
| `GET /api/usage/prices` · `PUT /api/usage/prices` `{"model", "currency", "input_per_million", "output_per_million"}` | The owner's price per million tokens for one model, used for the cost estimate. Both prices `null` clears the price |
| `GET /api/audit/events?since=&until=&mission_id=&kind=&format=json&limit=` | The event log between two Unix times as a JSON or CSV (`format=csv`) download, up to 50,000 rows (`limit` is capped there). `since` and `until` must be finite numbers (`nan` and `inf` return `422`). The JSON body has `count`, `events`, `truncated` (`true` when the row cap was reached, so more events may exist) and `limit`; the CSV carries `X-Truncated` and `X-Row-Limit` headers |

## Introspection

| route | purpose |
|---|---|
| `GET /api/health` | `{"ok":true,"nim_keys_configured":bool}` |
| `GET /api/tools` | what the agent can do: `name`, `id`, `title`, `activity`, `description`, `summary`, `group`, `usage`, `command`, `visibility` (`user` entries are the ones a picker shows) |

## Driving Prophet from another agent

Give your agent this brief and the routes above:

> You can use Prophet to analyse and forecast spreadsheets. Create a notebook, upload the user's files, wait until none is `profiling`, then send one turn per question in plain language. Poll the turn until it reaches a final status. If it is `waiting_user`, either answer from what the user already told you or relay the question to the user, then post the answer. Quote Prophet's `answer` faithfully, including its row counts and caveats, and offer the produced files. Never invent figures that are not in the answer. If a turn pauses as `iteration_budget`, continue it or ask for the answer now. If a turn ends `stalled` or `impossible`, tell the user why in plain words and suggest what to add (more history, a clearer column, a narrower question).

Practical advice for calling agents:

- **One question per turn** gives the cleanest answers and traceable steps. Chain turns for multi-part work; the notebook remembers.
- **Tell Prophet what the data means** (units, currency, fiscal calendar, holidays, known events) in the notebook `instructions` or in the turn. It does not guess business facts.
- **Do not paste data into the goal.** Upload it; the goal is for intent.
- **Treat numbers as grounded only when the answer cites them** (file, sheet, column, row counts). Ask a follow-up when it does not.
- Run long work asynchronously: send the turn, do other things, poll.

## MCP server (Claude, Cursor and other MCP clients)

The same capabilities are available as MCP tools, so a client can use Prophet without writing HTTP calls. The bridge holds no state and no keys; it talks to the running server.

```bash
PYTHONPATH=src .venv/bin/python -m prophet_agent.api          # terminal 1: Prophet itself
```

Add it to the client's MCP settings (Claude Desktop, Cursor and others use the same shape):

```json
{
  "mcpServers": {
    "prophet": {
      "command": "/absolute/path/to/prophet/.venv/bin/python",
      "args": ["-m", "prophet_agent.mcp_server"],
      "env": { "PYTHONPATH": "/absolute/path/to/prophet/src", "PROPHET_URL": "http://127.0.0.1:8010" }
    }
  }
}
```

Claude Code: `claude mcp add prophet -e PYTHONPATH=/absolute/path/to/prophet/src -- /absolute/path/to/prophet/.venv/bin/python -m prophet_agent.mcp_server`

| tool | what it does |
|---|---|
| `prophet_create_notebook` | New notebook, optional standing instructions |
| `prophet_add_file` | Upload a local file by path and wait until it has been checked |
| `prophet_notebook` | Files with status, kept tables, past questions |
| `prophet_ask` | Ask a question and wait for the answer (or for a question back) |
| `prophet_status` | Keep waiting on a turn that was still working |
| `prophet_answer` | Answer questions Prophet asked |
| `prophet_cancel` | Stop a turn |
| `prophet_continue` | Continue a turn paused at a checkpoint (`POST .../continue`) and wait for the next stop |
| `prophet_answer_now` | Write the answer for a turn paused at a checkpoint (`POST .../answer-now`) |
| `prophet_files` | Charts, workbooks and reports a turn produced, with URLs and sha256 |
| `prophet_quick_forecast` | One-off forecast, no notebook |
| `prophet_list_notebooks` | List notebooks |

`prophet_ask` waits up to `wait_seconds` (default 240) and returns either the answer, a `waiting_user` payload with the questions, or a note to call `prophet_status` to keep waiting. A partial answer comes back with `reasons` (plain words, a `next` step each) and the figures that could not be traced; the planner's own text is not returned. At a checkpoint it says to call `prophet_continue` or `prophet_answer_now`. Transport is stdio (newline-delimited JSON-RPC, protocol 2024-11-05, standard library only).

## Limits and guarantees

- 50 MB per file, up to 10 files per quick forecast, 2000 characters per goal, 1 MB per JSON body, 512 MB per zip download.
- At most `PROPHET_MAX_RUNNING` missions run at once (default 6). A start beyond that returns `429`.
- One active turn per notebook. Starting another returns `409`.
- A repeat of a turn or mission request with the same `Idempotency-Key` and body starts nothing and returns the first answer.
- A tool call that finished is never re-run, and a turn that was interrupted by a restart resumes from its ledger without asking the model again for completed work.
- A running turn renews its lease while a step runs (every third of the lease length), so a long model or sandbox call is not taken over by another process. The renewal stops when the run ends, and a run that has lost its lease never renews it again.
- A sandbox run folder is locked while its run is live. A second run with the same `run_id` while the first is still running is refused, and the first run's files are kept.
- The delegated and lead tool-call allowances hold when lanes start calls at the same time: a lane cannot start a call past its cap.
- A Python job past its deadline is reported `failed`, even when its body never checked the deadline.
- Every response carries `X-Content-Type-Options: nosniff`. Artifact files are served as attachments with their own type.
- Only `127.0.0.1` and `localhost` are accepted as the `Host` header. The name `testserver` is accepted only while the test suite runs.
- Analytics code runs in a restricted child process (read-only inputs, no network, no writes outside its run folder, time limit). It is a guardrail, not a security boundary: only point Prophet at files you trust.
- Prophet is a single-user local tool. There is no authentication; do not expose the port beyond loopback.
- Licensing notes for the forecasting model are in `docs/prophet/ARCHITECTURE.md`.
