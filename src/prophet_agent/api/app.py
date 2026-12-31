"""HTTP API for the Prophet console. Bind to 127.0.0.1 only; this is a local R&D tool with no login.

Motivation vs Logic
Motivation: the console starts missions, follows their progress, answers questions and downloads the files they made.
Logic: thin routes over MissionService. Writes must come from the same origin (or no origin, for scripts), hosts are
restricted to loopback names, and artefact downloads are served only from a run's ``out/`` folder, after the run id is
checked to be a hex id and the file name is checked to stay inside that folder. Without NIM keys the planner cannot
run, so mission creation returns 503 rather than running a stub that would look like real output.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import unquote, urlsplit

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from prophet_agent import mentions
from prophet_agent.checkpoints import Busy as CheckpointBusy, Refused as CheckpointRefused
from prophet_agent.config import ROOT
from prophet_agent.datasets import MAX_BYTES
from prophet_agent.nim.errors import NotConfigured
from prophet_agent.nim.providers import CATALOG, PROVIDERS, planner_problem
from prophet_agent.nim.transport import probe_provider, shared_client
from prophet_agent.runtime.store import ACTIVE, LeaseHeld, NotebookBusy
from prophet_agent.settings import view as settings_view
from prophet_agent.sandbox.runner import SANDBOX_ROOT, OUT_DIR
from prophet_agent.usage import PRICE_CURRENCIES, ledger_for

from . import activity, idempotency
from .bundle import build_bundle
from .data_pack import build_mission_pack, build_notebook_pack, merge_output_files
from .backtest_windows import backtest_windows
from .stored_forecasts import own_forecasts, stored_forecasts
from ..forecast.data_quality import warnings_of
from ..forecast.drift import band_drift, checkability
from .forecast_tracking import track_forecast
from .panels import entity_page, panel_summary
from .service import MissionService
from .sharing import PolicyRefused, normalise_patch

ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
# The test client sends Host: testserver. That name is allowed only while pytest runs (audit F-10), so no production
# process accepts it.
if "pytest" in sys.modules:
    ALLOWED_HOSTS.append("testserver")
LOOPBACK_NAMES = {"127.0.0.1", "localhost"}
RUN_ID = re.compile(r"^[0-9a-f]{32}$")
log = logging.getLogger(__name__)


# The console's own origins may write: http on a loopback name on port 8010 (the API), the origin equal to the request's
# own Host, and any origin listed in PROPHET_ALLOWED_ORIGINS. Port 5173 (the Vite dev server) is accepted only when
# PROPHET_CONSOLE_DEV=1, because any local page on that port could otherwise wipe the data and start installs (audit F-01).
CONSOLE_PORTS = {8010}
CONSOLE_DEV_PORT = 5173


def _console_ports() -> set[int]:
    """Read at each request, so the dev flag can change without a restart of the tests."""
    if os.environ.get("PROPHET_CONSOLE_DEV", "").strip() == "1":
        return CONSOLE_PORTS | {CONSOLE_DEV_PORT}
    return set(CONSOLE_PORTS)


def _extra_origins() -> set[str]:
    raw = os.environ.get("PROPHET_ALLOWED_ORIGINS", "")
    return {item.strip().rstrip("/").lower() for item in raw.split(",") if item.strip()}


def _console_origin(origin: str, scheme: str, host: str | None) -> bool:
    """True when a browser write from this origin is one the console may make."""
    if host and origin.rstrip("/").lower() == f"{scheme}://{host}".lower():
        return True
    if origin.rstrip("/").lower() in _extra_origins():
        return True
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError:
        return False
    return parts.scheme == "http" and parts.hostname in LOOPBACK_NAMES and port in _console_ports()


def _has_body(request: Request) -> bool:
    length = request.headers.get("content-length", "").strip()
    return length not in ("", "0") or "transfer-encoding" in request.headers


def _is_json(request: Request) -> bool:
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return kind == "application/json" or kind.endswith("+json")


def _words(errors: list) -> str:
    """Validation errors as plain words, for example "limit: Input should be less than or equal to 200"."""
    parts = []
    for err in errors:
        field = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path", "header"))
        msg = str(err.get("msg", "is not valid"))
        parts.append(f"{field}: {msg}" if field else msg)
    return "; ".join(parts) or "the request is not valid"


WEB_DIST = ROOT / "web" / "dist"


# The message text the person sees is capped at 2000 characters. A skill, tool or file picked with / or @ is stored as a
# link (see prophet_agent.mentions), which is longer than the words it shows, so the stored text may be longer.
GOAL_VISIBLE_MAX = 2000
GOAL_STORED_MAX = 6000


# Every request body is capped by BodyLimit below. The two raw-bytes upload routes get the upload cap (MAX_BYTES); every
# other route gets JSON_BODY_MAX, which is far above any real JSON request (a mission goal is at most 6000 characters).
JSON_BODY_MAX = 1024 * 1024
RAW_UPLOAD_PATH = re.compile(r"^/api/(datasets|notebooks/[^/]+/sources)$")


def _body_limit(method: str, path: str) -> tuple[int, str]:
    """The cap in bytes for one request, and the noun used in its 413 message."""
    if method == "POST" and RAW_UPLOAD_PATH.match(path):
        return MAX_BYTES, "file"
    return JSON_BODY_MAX, "request"


def _size_words(n: int) -> str:
    return f"{n // (1024 * 1024)} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


class BodyLimit:
    """The one place a request body is size-capped, for every route (round 6m). Before a route runs, this reads the body up
    to its limit and counts bytes as they arrive, so a chunked body with no Content-Length is bounded too. A declared
    Content-Length over the limit is refused before any byte is read. A body within the limit is handed to the route whole,
    so a route reads it with request.body() as usual. Over the limit the answer is 413 and no route runs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit, noun = _body_limit(scope["method"], scope["path"])
        declared = dict(scope["headers"]).get(b"content-length", b"").decode("latin-1").strip()
        if declared.isdigit() and int(declared) > limit:
            return await _too_large(scope, receive, send, limit, noun)
        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":           # the client went away mid-body; there is no one to answer
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > limit:
                return await _too_large(scope, receive, send, limit, noun)
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()                          # then the usual receive, so disconnects are still seen

        await self.app(scope, replay, send)


async def _too_large(scope, receive, send, limit: int, noun: str) -> None:
    response = JSONResponse({"detail": f"the {noun} is larger than {_size_words(limit)}"}, status_code=413)
    await response(scope, receive, send)


KEY_CHARS_MAX = 256    # the longest provider key that is accepted; real keys are far shorter, and a longer string is written to .env


def _check_key_lengths(keys: object) -> None:
    """422 for a key string longer than KEY_CHARS_MAX. Keys are otherwise unbounded, and each one is written to .env."""
    for item in keys if isinstance(keys, list) else []:
        if isinstance(item, str) and len(item) > KEY_CHARS_MAX:
            raise HTTPException(422, f"a key is longer than {KEY_CHARS_MAX} characters; paste one key per entry")


def _checked_goal(goal: str) -> str:
    text = goal.strip()
    shown = mentions.plain(text).strip()
    if len(shown) < 3:
        raise HTTPException(422, "the message is too short")
    if len(shown) > GOAL_VISIBLE_MAX:
        raise HTTPException(422, f"the message is {len(shown)} characters; the limit is {GOAL_VISIBLE_MAX}")
    return text


class MissionIn(BaseModel):
    goal: str = Field(min_length=3, max_length=GOAL_STORED_MAX)
    dataset_ids: list[str] = Field(default_factory=list, max_length=10)
    model: str | None = Field(default=None, max_length=120)     # a catalog model id; omitted means the default chain
    temporary: bool = False      # kept out of the history and search, deleted TEMPORARY_HOURS after it ends
    denied_tools: list[str] = Field(default_factory=list, max_length=60)   # tools turned off for this answer
    plan_first: bool = False     # write a plan and wait for the person's approval before the first tool runs
    approve_actions: bool = False  # each tool that saves or sends waits for the person's approval before it runs


class MissionPatch(BaseModel):
    archived: bool | None = None
    title: str | None = Field(default=None, max_length=60)
    pinned: bool | None = None


class AnswerIn(BaseModel):
    answers: dict[str, Any]


class NotebookIn(BaseModel):
    title: str = Field(default="New notebook", max_length=120)


class NotebookPatch(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    instructions: str | None = Field(default=None, max_length=2000)
    archived: bool | None = None
    pinned: bool | None = None


class SourcePatch(BaseModel):
    included: bool | None = None
    removed: bool | None = None


class ForkIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


def _clean_actuals(raw: list[Any]) -> list[float | None]:
    """Each actual a finite number or blank. NaN and infinity mean unknown, which is not "not yet happened" (blank), so they
    are refused. The message names the step and does not echo the value: a NaN cannot be written back as JSON."""
    out: list[float | None] = []
    for i, x in enumerate(raw):
        if x is None:
            out.append(None)
        elif isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise HTTPException(422, f"actual {i + 1} must be a number or blank; NaN, infinity and text are not accepted")
        else:
            out.append(float(x))
    return out


class DriftIn(BaseModel):
    step: int = Field(ge=0, le=100000)                       # the step of the stored forecast to check (delivered first, TimesFM as fallback)
    actuals: list[Any] = Field(default_factory=list)        # what happened at each horizon step; null where it has not yet


class ContinueIn(BaseModel):
    model: str | None = Field(default=None, max_length=120)     # a catalog model id for the next part; omitted keeps the default


class TurnIn(BaseModel):
    goal: str = Field(min_length=3, max_length=GOAL_STORED_MAX)
    model: str | None = Field(default=None, max_length=120)     # a catalog model id; omitted means the default chain
    temporary: bool = False      # quick forecasts only (a notebook turn is part of the notebook); see MissionIn
    plan_first: bool = False     # write a plan and wait for the person's approval before the first tool runs
    approve_actions: bool = False  # each tool that saves or sends waits for the person's approval before it runs
    time_limit: bool = True      # false: the run keeps working until it finishes, with no 90-minute partial answer


class SideIn(BaseModel):
    goal: str = Field(min_length=3, max_length=GOAL_STORED_MAX)
    request_key: str = Field(min_length=8, max_length=120)
    model: str | None = Field(default=None, max_length=120)


DISPLAY_EXTS = (".png", ".svg", ".jpg", ".jpeg", ".gif", ".webp", ".xlsx", ".csv", ".docx", ".pdf")


def _history(args: dict) -> list[float]:
    """The series behind a forecast, for the chart: from the call's own numbers or from the analysis run it named."""
    from prophet_agent.tools.series_io import read_series_names, resolve_series
    try:
        named = read_series_names(args)
        _, arr = resolve_series({k: named[k] for k in ("values", "source") if k in named})[0]
    except (ValueError, KeyError, IndexError):
        return []
    return [float(v) for v in arr[-400:]]


def _provenance_label(args: dict) -> str:
    """Where the forecast series came from, for the chart caption. An unreadable block is named as unrecorded."""
    from prophet_agent.tools.series_io import provenance_label, read_series_names, series_provenance
    try:
        return provenance_label(series_provenance(read_series_names(args)))
    except (ValueError, OSError, KeyError, TypeError):
        return "source not recorded"


LIST_MAX = 200              # most quick forecasts one /api/missions page returns
PAGE_MAX = 200              # most rows one page of notebooks, datasets or turns returns (the default is 50)
ZIP_MAX_BYTES = 512 * 1024 * 1024   # a zip download larger than this is refused with 413
DEFAULT_MAX_RUNNING = 6     # missions that may run at once in this process (PROPHET_MAX_RUNNING)
RUN_RETRY_AFTER_S = 30      # the Retry-After sent with a 429 for a start beyond the limit


def _max_running() -> int:
    try:
        value = int(os.environ.get("PROPHET_MAX_RUNNING", "").strip() or DEFAULT_MAX_RUNNING)
    except ValueError:
        return DEFAULT_MAX_RUNNING
    return value if value >= 1 else DEFAULT_MAX_RUNNING


def _page_args(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(int(limit), PAGE_MAX)), max(0, int(offset))


def _paged(rows: list, limit: int, offset: int) -> JSONResponse:
    """One page of a bare list. The body stays a list; X-Next-Offset is sent only when another page exists."""
    headers = {"X-Next-Offset": str(offset + limit)} if len(rows) > offset + limit else {}
    return JSONResponse(jsonable_encoder(rows[offset:offset + limit]), headers=headers)


def _database_bytes(path) -> int:
    """Size of the database file and its -wal file, in bytes. A missing file counts as 0."""
    total = 0
    for name in (str(path), f"{path}-wal"):
        try:
            total += os.path.getsize(name)
        except OSError:
            pass
    return total


def _suggestions_may_spend() -> bool:
    """False when every model the planner could use is over its token budget, so a suggestion call would be refused by the
    budget gate. A GET must not start a paid call (audit F-03), so the suggestions stay rules-only then. An unreadable
    planner choice answers True: the call then fails on its own, as it always did."""
    from prophet_agent.nim import transport
    from prophet_agent.settings import Settings
    try:
        models = list(Settings().planner_choice()[1])
    except Exception:
        return True
    if not models:
        return True
    gate = transport._budget_gate()
    return any(gate(model) is None for model in models)


def _text_field(body: dict, key: str) -> str | None:
    value = body.get(key)
    if value is not None and not isinstance(value, str):
        raise HTTPException(422, f"{key} must be text")
    return value


def _bool_field(body: dict, key: str) -> bool:
    value = body.get(key)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise HTTPException(422, f"{key} must be true or false")
    return value


# Starlette's list (zip, images, audio, video, event streams) plus the document types Prophet serves.
GZIP_SKIP = DEFAULT_EXCLUDED_CONTENT_TYPES + (
    "application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation")


def _zip_file(data: bytes, filename: str) -> Response:
    """A zip download, written to a temporary file and streamed; the file is removed after the response. Over the cap: 413."""
    if len(data) > ZIP_MAX_BYTES:
        raise HTTPException(413, f"the download is larger than {ZIP_MAX_BYTES // (1024 * 1024)} MB")
    fd, path = tempfile.mkstemp(prefix="prophet-", suffix=".zip")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return FileResponse(path, media_type="application/zip", filename=filename, background=BackgroundTask(os.unlink, path))


def create_app(service: MissionService) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        from prophet_agent.runtime import scorecard_refresh
        refresher = scorecard_refresh.Refresher()   # once a day, in its own thread; off under tests or PROPHET_SCORECARD_REFRESH=0
        refresher.start()
        yield
        refresher.stop()
        service.close()                              # stop the orphan sweeper when the app shuts down

    app = FastAPI(title="Prophet", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    # Added first, so it is the innermost layer and sees whole bodies, which makes the size floor apply. A mission snapshot
    # can be tens of megabytes of repeated evidence and compresses to about a seventh; zip and image downloads are left as
    # they are, and so are PDF and Office files, which are compressed already.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5, exclude_content_types=GZIP_SKIP)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.state.service = service

    @app.middleware("http")
    async def no_sniff(request: Request, call_next):
        """Audit F-11: a served file (an artifact, a page) is never sniffed into another type by the browser."""
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        """Audit F-05: an error nobody planned for answers the same JSON shape as the rest, not a plain-text 500."""
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "something went wrong on the server; the log has the details"}, status_code=500)

    @app.exception_handler(RequestValidationError)
    async def validation_words(request: Request, exc: RequestValidationError):
        """A validation error answers {"detail": "<words>"}, as API.md says, not FastAPI's list of error objects."""
        return JSONResponse({"detail": _words(exc.errors())}, status_code=422)

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next):
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("origin")
            if origin is not None and not _console_origin(origin, request.url.scheme, request.headers.get("host")):
                return JSONResponse({"detail": "cross-origin write refused"}, status_code=403)
            if _has_body(request) and not RAW_UPLOAD_PATH.match(request.url.path) and not _is_json(request):
                return JSONResponse({"detail": "the request body must be JSON (Content-Type: application/json)"},
                                    status_code=415)
        return await call_next(request)

    idempotency.install(service.store)
    create_lock = threading.RLock()     # held by every route that starts a run: the limit check, the idempotency lookup and the create

    def _admit() -> None:
        """429 while the limit of running missions is reached. Called before a row is written, so a refusal leaves nothing."""
        if service.running_count() >= _max_running():
            raise HTTPException(429, "Prophet is already running its maximum number of missions; try again shortly",
                                headers={"Retry-After": str(RUN_RETRY_AFTER_S)})

    def _idempotent(request: Request, scope: str, body: BaseModel, make):
        """Runs make() once per (scope, Idempotency-Key). A repeat with the same body returns the first answer and starts
        nothing; the same key with another body is 409. Without the header, make() simply runs."""
        key = request.headers.get("idempotency-key")
        if key is None:
            return make()
        key = key.strip()
        if not 1 <= len(key) <= idempotency.KEY_MAX:
            raise HTTPException(422, f"Idempotency-Key must be 1 to {idempotency.KEY_MAX} characters")
        body_digest = idempotency.digest(body)
        with create_lock:
            prior = idempotency.lookup(service.store, scope, key)
            if prior is not None:
                if prior["digest"] != body_digest:
                    raise HTTPException(409, "this Idempotency-Key was already used for a different request")
                return prior["response"]
            try:
                response = make()
            except HTTPException as exc:
                created = getattr(exc, "mission_id", None)
                if created:
                    remembered = {"id": created}
                    try:
                        remembered["seq"] = service.store.mission(created)["seq"]
                    except KeyError:
                        pass
                    idempotency.remember(service.store, scope, key, body_digest, remembered)
                raise
            idempotency.remember(service.store, scope, key, body_digest, response)
            return response

    # Added last, so it is the outermost layer: no body is read by anything before its cap is checked.
    app.add_middleware(BodyLimit)

    @app.get("/api/research/span")
    def research_span(span: str = Query(..., max_length=64)) -> dict:
        """The text a citation span names, read from the stored page (roadmap item 8). No network: a span that matches no
        stored page is said so."""
        from prophet_agent.research.fetch import resolve_span
        return resolve_span(span)

    @app.get("/api/health")
    def health() -> dict:
        from prophet_agent.nim.transport import load_keys
        return {"ok": True, "nim_keys_configured": len(load_keys()) > 0}

    @app.get("/api/tools")
    def list_tools() -> list[dict]:
        """The capability catalogue, including explicit picker visibility and usage groups."""
        from prophet_agent.catalogue import tool_catalogue
        return tool_catalogue(service.tools.values())

    @app.get("/api/skills")
    def list_skill_playbooks() -> list[dict]:
        """The analysis playbooks a person can invoke with "/": name, a readable title and the one-line summary."""
        from prophet_agent.skills import list_skills
        from prophet_agent.catalogue import skill_catalogue
        return skill_catalogue(list_skills())

    @app.get("/api/skills/{name}")
    def get_skill_playbook(name: str) -> dict:
        from prophet_agent.skills import canonical, list_skills, read_skill

        key = canonical(name)
        if key is None:
            raise HTTPException(404, "no such skill")
        row = next(s for s in list_skills() if s["name"] == key)
        return {"name": key, "title": row["title"], "summary": row["summary"], "body": read_skill(key)}

    @app.post("/api/datasets", status_code=201)
    async def upload_dataset(request: Request, name: str = "data") -> dict:
        """Raw file bytes in the body; the name in the X-File-Name header (or ?name= for scripts). Parsing happens later."""
        from urllib.parse import unquote
        if request.headers.get("x-file-name"):
            name = unquote(request.headers["x-file-name"])
        data = await request.body()                         # capped by BodyLimit
        try:
            return service.datasets.add(name, data)
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.get("/api/datasets")
    def list_datasets(limit: int = 50, offset: int = 0) -> JSONResponse:
        """Uploaded and open-data files, newest first. Paged with limit (1 to 200, default 50) and offset; X-Next-Offset is
        sent when another page exists."""
        limit, offset = _page_args(limit, offset)
        return _paged(service.datasets.list(limit=offset + limit + 1), limit, offset)

    @app.get("/api/datasets/{dataset_id}")
    def get_dataset(dataset_id: str) -> dict:
        try:
            return service.datasets.get(dataset_id)
        except KeyError:
            raise HTTPException(404, "no such file")

    @app.post("/api/datasets/{dataset_id}/refresh", status_code=201)
    def refresh_dataset_route(dataset_id: str) -> dict:
        """Fetches an open-data file again from its source as a new snapshot; the old file is kept as it was (409 for an
        upload, which has no source to fetch from; 502 when the source did not answer)."""
        from prophet_agent.opendata import fetch, store as opendata_store
        try:
            return opendata_store.refresh_dataset(service.datasets, dataset_id)
        except KeyError:
            raise HTTPException(404, "no such file")
        except opendata_store.NotRefreshable as exc:
            raise HTTPException(409, str(exc))
        except fetch.DownloadError as exc:
            raise HTTPException(502, f"the source did not answer: {exc}")
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.get("/api/datasets/{dataset_id}/file")
    def download_dataset(dataset_id: str) -> FileResponse:
        """The uploaded file itself, so a chip on the page can be saved or shown."""
        try:
            path = service.datasets.path(dataset_id)
        except KeyError:
            raise HTTPException(404, "no such file")
        if not path.is_file():
            raise HTTPException(404, "no such file")
        return FileResponse(path, filename=path.name)

    @app.get("/api/missions")
    def list_missions(limit: int = 50, offset: int = 0) -> JSONResponse:
        # Temporary chats past their time are swept by the orphan sweeper (service.sweep); the list never shows them.
        # D11: the list was fixed at the newest 20, so older quick forecasts vanished from the sidebar; it now pages.
        # Audit F-02: it also says when another page exists (X-Next-Offset), as the notebook and dataset lists do.
        limit, offset = max(1, min(int(limit), LIST_MAX)), max(0, int(offset))
        rows = service.list(limit=limit + 1, offset=offset)
        headers = {"X-Next-Offset": str(offset + limit)} if len(rows) > limit else {}
        return JSONResponse(jsonable_encoder(rows[:limit]), headers=headers)

    @app.patch("/api/missions/{mission_id}")
    def patch_mission(mission_id: str, body: MissionPatch) -> dict:
        # Checked before anything is written: an unknown or notebook mission is 404 even when the patch changes nothing, and
        # a blank name is refused before the archive step, so a refused patch never leaves a field half applied.
        try:
            if service.store.mission(mission_id).get("notebook_id") is not None:
                raise KeyError(mission_id)
        except KeyError:
            raise HTTPException(404, "no such quick forecast")
        if body.title is not None and not " ".join(body.title.split()):
            raise HTTPException(422, "a name cannot be empty")          # audit F-13: was 409; now the same class as a too-long name
        try:
            if body.archived is not None:
                service.archive(mission_id, body.archived)
            if body.title is not None:
                service.set_title(mission_id, body.title)
            if body.pinned is not None:
                service.set_pinned(mission_id, body.pinned)
        except KeyError:
            raise HTTPException(404, "no such quick forecast")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        changed = body.model_dump(exclude_none=True)
        return {"id": mission_id, **changed}

    @app.delete("/api/missions/{mission_id}")
    def delete_mission(mission_id: str) -> dict:
        try:
            service.delete(mission_id)
        except KeyError:
            raise HTTPException(404, "no such quick forecast")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        from prophet_agent.runtime import forecast_watch
        forecast_watch.forget_mission(mission_id)
        return {"id": mission_id, "deleted": True}

    def _model_gate(model: str | None) -> None:
        """422 for a model id that is not in the catalog, or whose model or provider is switched off in Settings."""
        if model is None:
            return
        try:
            service.settings.check_model_choice(model)
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    def _planner_gate(model: str | None) -> None:
        """503 while the planner cannot run (no usable key, no endpoint). Checked before any row is written."""
        if service.brain_factory is default_brain_factory:
            problem = service.settings.planner_problem(model=model)
            if problem:
                raise HTTPException(503, problem)

    def _start_new(mission_id: str) -> None:
        """Start a mission whose row was just written. If the start fails, the row is marked failed at once. Left as
        "created" it would block the notebook's next turn and could not be deleted, until the orphan sweep found it."""
        try:
            service.start(mission_id)
        except NotConfigured:
            service.store.set_status(mission_id, "failed")
            err = HTTPException(503, planner_problem() or "the planner is not configured")
            err.mission_id = mission_id
            raise err
        except PolicyRefused as exc:
            service.store.set_status(mission_id, "failed")
            err = HTTPException(409, str(exc))
            err.mission_id = mission_id
            raise err
        except Exception:
            service.store.set_status(mission_id, "failed")
            raise

    @app.post("/api/missions", status_code=201)
    def create_mission(body: MissionIn, request: Request) -> dict:
        """Send an Idempotency-Key header with a key of your own: a retry with the same key and body returns the first mission."""
        def make() -> dict:
            with create_lock:
                _model_gate(body.model)
                _planner_gate(body.model)     # refused before a mission row exists, so no orphan "created" mission is left behind
                _admit()
                try:
                    mission_id = service.create(_checked_goal(body.goal), dataset_ids=body.dataset_ids, model=body.model,
                                                temporary=body.temporary, denied_tools=body.denied_tools,
                                                plan_first=body.plan_first, approve_actions=body.approve_actions)
                except KeyError:
                    raise HTTPException(422, "one of the uploaded files no longer exists; upload it again")
                except ValueError as exc:
                    raise HTTPException(422, str(exc))
                _start_new(mission_id)
            return {"id": mission_id}
        return _idempotent(request, "missions", body, make)

    @app.post("/api/quick-answers", status_code=201)
    def create_quick_answer(body: TurnIn, request: Request) -> dict:
        """One web search and one cited model reply, for a question that needs a current fact rather than a forecast.
        Send an Idempotency-Key header (audit F-04): a retry after a timeout returns the first answer and runs no second search."""
        def make() -> dict:
            with create_lock:
                _model_gate(body.model)
                _planner_gate(body.model)
                _admit()
                mission_id = service.create_quick(_checked_goal(body.goal), model=body.model, temporary=body.temporary)
                _start_new(mission_id)
            return {"id": mission_id}
        return _idempotent(request, "quick-answers", body, make)

    @app.get("/api/missions/{mission_id}")
    def get_mission(mission_id: str, after: int = 0, after_step: int | None = None) -> dict:
        try:
            snap = service.snapshot(mission_id, after, after_step)
        except KeyError:
            raise HTTPException(404, "no such mission")
        from prophet_agent.runtime import notes
        snap["notes"] = notes.for_run(service.store, mission_id)     # mid-run notes from the person, oldest first
        return snap

    @app.post("/api/questions/{question_id}/answer", status_code=202)
    def answer_question(question_id: str, body: AnswerIn) -> dict:
        if not body.answers or not all(isinstance(k, str) and len(k) <= 12 for k in body.answers):
            raise HTTPException(422, "answers must be a non-empty object keyed by question header")
        _admit()
        try:
            mission_id = service.answer(question_id, body.answers)
        except KeyError:
            raise HTTPException(404, "no such question")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        except LeaseHeld:
            raise HTTPException(409, "mission is already running")
        except NotConfigured:
            raise HTTPException(503, planner_problem() or "the planner is not configured")
        return {"mission_id": mission_id}

    @app.get("/api/missions/{mission_id}/activity")
    def mission_activity(mission_id: str) -> dict:
        """The right-hand panel for one mission: main thread, code runs, sub-agents, files, tools and skills."""
        try:
            service.store.mission(mission_id)
            return activity.mission_activity(service, [mission_id], SANDBOX_ROOT, merge_output_files)
        except KeyError:
            raise HTTPException(404, "no such mission")

    @app.get("/api/notebooks/{nid}/activity")
    def notebook_activity(nid: str) -> dict:
        """The panel for a notebook: this round is its newest question; files come from every question, grouped by it."""
        _nb(service.notebooks.get, nid)
        turns = [t["id"] for t in service.notebooks.turns(nid)]
        if not turns:
            return {"main": None, "code": [], "agents": [], "files": [], "tools": [], "skills": []}
        return activity.mission_activity(service, turns, SANDBOX_ROOT, merge_output_files)

    @app.get("/api/missions/{mission_id}/agents/{agent_id}")
    def agent_session(mission_id: str, agent_id: str) -> dict:
        """One sub-agent's brief, status, report and whole session (plans, tool results, board reads, evaluations)."""
        if not re.fullmatch(r"a\d{1,4}", agent_id):
            raise HTTPException(404, "no such sub-agent")
        try:
            return activity.agent_session(service, mission_id, agent_id)
        except KeyError:
            raise HTTPException(404, "no such sub-agent")

    @app.get("/api/missions/{mission_id}/agents")
    def agent_roster(mission_id: str, after_agent_id: str | None = None, limit: int = 100) -> dict:
        from prophet_agent.runtime.agent_sessions import AgentSessions
        from prophet_agent.tools.agent_messages_tool import agent_messages_tool
        try:
            service.store.mission(mission_id)
            return agent_messages_tool(AgentSessions(service.store), mission_id, "main").fn(
                {"action": "roster", "after_agent_id": after_agent_id, "limit": limit}, "api-roster")
        except KeyError:
            raise HTTPException(404, "no such mission")
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/api/missions/{mission_id}/sides", status_code=202)
    def start_side(mission_id: str, body: SideIn) -> dict:
        from prophet_agent.runtime.commands import parse_command
        _model_gate(body.model)
        _planner_gate(body.model)
        goal = _checked_goal(body.goal)
        command = parse_command(goal)
        if command and command.kind != "btw":
            raise HTTPException(422, "this endpoint starts /btw side requests")
        task = command.task if command else goal
        try:
            with create_lock:
                _admit()
                side_id = service.create_side_mission(mission_id, task, body.request_key, body.model)
            side = service.store.mission(side_id)
            if side["status"] == "created":
                try:
                    service.start(side_id)
                except LeaseHeld:
                    pass  # another retry of this same request already started the worker
            return {"id": side_id, "parent_mission_id": mission_id}
        except KeyError:
            raise HTTPException(404, "no such parent mission")
        except PolicyRefused as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except NotConfigured:
            raise HTTPException(503, "the planner is not configured")

    @app.get("/api/missions/{mission_id}/sides")
    def list_sides(mission_id: str) -> list[dict]:
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        link = service.store.side_link(mission_id)
        root_id = link["root_mission_id"] if link else mission_id
        with service.store.lock:
            rows = service.store.conn.execute(
                "SELECT m.id,m.goal,m.status,m.answer_json,m.created,s.parent_mission_id,s.root_mission_id,s.notified_at "
                "FROM side_missions s JOIN missions m ON m.id=s.side_mission_id WHERE s.root_mission_id=? "
                "ORDER BY s.created LIMIT 100", (root_id,)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            answer = json.loads(item.pop("answer_json") or "null")
            item["answer"] = str(answer.get("answer", answer.get("text", "")) if isinstance(answer, dict) else answer or "")[:24000]
            result.append(item)
        return result

    @app.get("/api/missions/{mission_id}/agents/{agent_id}/transcript")
    def child_transcript(mission_id: str, agent_id: str, after_seq: int = 0, limit: int = 100) -> dict:
        from prophet_agent.runtime.agent_sessions import AgentSessions
        from prophet_agent.tools.agent_messages_tool import agent_messages_tool
        try:
            service.store.mission(mission_id)
            return agent_messages_tool(AgentSessions(service.store), mission_id, "main").fn(
                {"action": "transcript", "agent_id": agent_id, "after_seq": after_seq, "limit": limit}, "api-transcript")
        except KeyError:
            raise HTTPException(404, "no such sub-agent")
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.get("/api/missions/{mission_id}/impact-map")
    def mission_impact_map(mission_id: str) -> dict:
        """The outside factors a finished mission recorded, each with its route, size and basis, and figures that disagree."""
        from prophet_agent.runtime.impact_map import impact_map_for
        try:
            mission = service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        answer = mission.get("answer")
        history = answer.get("evidence") if isinstance(answer, dict) else None
        return impact_map_for(history if isinstance(history, list) else [], mission.get("goal") or "")

    @app.get("/api/missions/{mission_id}/artifacts")
    def list_artifacts(mission_id: str) -> list[dict]:
        # Gap analysis 2026-12-11, D1: this read the shared connection without the store's lock (a running mission's write could
        # make it fail with a 500, as create_turn once did), and an unknown mission returned [] rather than 404.
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        with service.store.lock:
            rows = service.store.conn.execute(
                "SELECT tool, result_json, args_json FROM tool_calls WHERE mission_id=? AND tool IN "
                "('forecast_report','sandbox_python','backtest_series') AND status='done' ORDER BY step_idx",
                (mission_id,)).fetchall()
        from prophet_agent.tools.report_tool import band_config, panel_series, step_labels
        out = []
        for r in rows:
            res = json.loads(r["result_json"] or "null") or {}
            run_id = res.get("run_id")
            if not run_id:
                continue
            if r["tool"] in ("sandbox_python", "backtest_series"):
                # Analysis runs show up when they made a chart, a document, or a table. A backtest writes its window table.
                # Files on disk are merged in, so an image the result list missed is still shown.
                files = merge_output_files(res.get("outputs") or [], SANDBOX_ROOT, run_id)
                if any(str(f["path"]).lower().endswith(DISPLAY_EXTS) for f in files):
                    out.append({"run_id": run_id, "files": files, "history": [], "forecast": None})
                continue
            fc = res.get("forecast") or {}
            q = fc.get("quantiles") or {}
            args = json.loads(r["args_json"] or "null") or {}
            files = merge_output_files(res.get("files") or [], SANDBOX_ROOT, run_id)
            if "n_series" in res and isinstance(fc.get("series"), dict):
                # A panel run: one chart-ready series per entity, read from the pack's own input (the centre and band it drew).
                from prophet_agent.artifacts.report_content import _pack_input
                out.append({"run_id": run_id, "files": files, "history": [], "forecast": None,
                            "panel_series": panel_series(_pack_input(run_id, SANDBOX_ROOT))})
                continue
            out.append({"run_id": run_id, "files": files, "history": _history(args),
                        "forecast": {"config": band_config(fc), "point": fc.get("point"),
                                     "q10": q.get("0.1"), "q50": q.get("0.5"), "q90": q.get("0.9"),
                                     # What each step is for: a named quarter, else its date. The chart's table shows it.
                                     "periods": step_labels(fc),
                                     # Thin dated history still delivers a forecast; the chart says why it was not backtested.
                                     "history_note": fc.get("history_note"),
                                     "provenance_label": _provenance_label(args)}})
        return out

    def _panel_runs(mission_id: str) -> list[tuple[int, dict]]:
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        with service.store.lock:
            rows = service.store.conn.execute(
                "SELECT step_idx, result_json FROM tool_calls WHERE mission_id=? AND tool='panel_backtest' AND status='done' "
                "ORDER BY step_idx", (mission_id,)).fetchall()
        return [(int(r["step_idx"]), json.loads(r["result_json"] or "null") or {}) for r in rows]

    @app.get("/api/missions/{mission_id}/panels")
    def list_panels(mission_id: str) -> list[dict]:
        """The panel backtests a mission ran: size, models and overall scores. The entities are paged separately."""
        return [panel_summary(step, res) for step, res in _panel_runs(mission_id)]

    @app.get("/api/missions/{mission_id}/panels/{step}/entities")
    def panel_entities(mission_id: str, step: int, page: int = 1, page_size: int = 25, sort: str = "entity",
                       order: str = "asc") -> dict:
        """One page of a panel's entities: best model and MASE per model. Sort by entity, best, or mase:<model>."""
        match = [res for s_idx, res in _panel_runs(mission_id) if s_idx == step]
        if not match:
            raise HTTPException(404, "no such panel run in this mission")
        try:
            return entity_page(match[0], page=page, page_size=page_size, sort=sort, order=order)
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.get("/api/missions/{mission_id}/backtests")
    def list_backtest_windows(mission_id: str) -> list[dict]:
        """The window rows of each single-series backtest a mission ran: one block per series, with every window's origin,
        TimesFM's MASE, the best simple rule's MASE, the win and the share of points inside the 80 percent range."""
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        with service.store.lock:
            rows = service.store.conn.execute(
                "SELECT step_idx, result_json FROM tool_calls WHERE mission_id=? AND tool='backtest_series' AND status='done' "
                "ORDER BY step_idx", (mission_id,)).fetchall()
        out: list[dict] = []
        for step, r in own_forecasts({int(r["step_idx"]): r for r in rows}).items():
            out += backtest_windows(step, json.loads(r["result_json"] or "null"))
        return out

    @app.get("/api/missions/{mission_id}/forecasts")
    def list_stored_forecasts(mission_id: str) -> list[dict]:
        """Each stored forecast in the mission, by step: the delivered band first, TimesFM as a fallback. Says which source
        each is, and whether its band can be checked against actuals."""
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        with service.store.lock:
            chosen = own_forecasts(stored_forecasts(service.store.conn, mission_id))
        out: list[dict] = []
        for step in sorted(chosen):
            entry = chosen[step]
            res = entry["result"]
            ok, why = checkability(res)
            out.append({"step": step, "source": entry["source"], "horizon": len(res.get("point") or []), "checkable": ok,
                        "reason": why, "data_quality": warnings_of(res)})   # what is wrong with the history it was made from
        return out

    @app.get("/api/missions/{mission_id}/drift/tracked")
    def track_stored_forecasts(mission_id: str) -> list[dict]:
        """Each stored forecast, checked against the actuals that have arrived in its source run since it was made."""
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        with service.store.lock:
            chosen = own_forecasts(stored_forecasts(service.store.conn, mission_id))
        return [{**track_forecast(step, entry["args"], entry["result"]), "source": entry["source"]}
                for step, entry in sorted(chosen.items())]

    @app.post("/api/missions/{mission_id}/drift")
    def check_band_drift(mission_id: str, body: DriftIn) -> dict:
        """Whether the actuals since a stored forecast fell outside its 80 percent band more or less often than 20 percent."""
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        with service.store.lock:
            entry = stored_forecasts(service.store.conn, mission_id, body.step).get(body.step)
        if entry is None:
            raise HTTPException(404, "no stored forecast at that step in this mission")
        res = entry["result"]
        ok, why = checkability(res)
        if not ok:
            raise HTTPException(422, why)
        q = res["quantiles"]
        point = res["point"]
        if len(body.actuals) > len(point):
            raise HTTPException(422, f"{len(body.actuals)} actuals for a forecast of {len(point)} steps")
        actual = _clean_actuals(body.actuals) + [None] * (len(point) - len(body.actuals))
        try:
            return band_drift(actual, q["0.1"], q["0.9"])
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.get("/api/missions/{mission_id}/repro")
    def reproducibility_bundle(mission_id: str) -> Response:
        """A zip a person can keep and check: code cells, inputs and outputs (sha256), ledger, configuration and answer.
        Read-only. Never includes .env or key-shaped text."""
        try:
            data = build_bundle(service.store, mission_id, SANDBOX_ROOT)
        except KeyError:
            raise HTTPException(404, "no such mission")
        return _zip_file(data, f"prophet-{mission_id[:12]}-repro.zip")

    @app.get("/api/missions/{mission_id}/data")
    def mission_data(mission_id: str) -> Response:
        """Every file this session holds: uploads, kept tables, and each run's inputs and outputs, including images."""
        try:
            data, filename = build_mission_pack(service, mission_id, SANDBOX_ROOT)
        except KeyError:
            raise HTTPException(404, "no such mission")
        return _zip_file(data, filename)

    @app.get("/api/artifacts/{run_id}/{name:path}")
    def get_artifact(run_id: str, name: str) -> FileResponse:
        if not RUN_ID.match(run_id) or "\x00" in name:      # resolve() raises ValueError on a NUL byte (audit F-05)
            raise HTTPException(404)
        base = (SANDBOX_ROOT / run_id / OUT_DIR).resolve()
        target = (base / name).resolve()
        if not str(target).startswith(str(base) + "/") or not target.is_file():
            raise HTTPException(404)
        return FileResponse(target, filename=target.name)

    # -- notebooks ----------------------------------------------------------------------------------------------

    def _nb(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except KeyError:
            raise HTTPException(404, "no such notebook item")

    @app.get("/api/notebooks")
    def list_notebooks(limit: int = 50, offset: int = 0) -> JSONResponse:
        """Notebooks, pinned first. Paged with limit (1 to 200, default 50) and offset; X-Next-Offset is sent when another
        page exists."""
        limit, offset = _page_args(limit, offset)
        return _paged(service.notebooks.list(limit=offset + limit + 1), limit, offset)

    @app.post("/api/notebooks", status_code=201)
    def create_notebook(body: NotebookIn) -> dict:
        return service.notebooks.create(body.title.strip())

    @app.get("/api/notebooks/{nid}")
    def get_notebook(nid: str, since: str | None = Query(default=None, max_length=64)) -> dict:
        """The notebook with its sources, tables and turns, and a ``version`` digest of that body. A poll that sends the version
        back as ``since`` gets ``{"unchanged": true, "version": ...}`` instead of the body, so an idle poll costs no transfer and
        no re-render. The database reads are the same; a change feed would need a touch wherever a source or turn changes (audit
        D8)."""
        nb = _nb(service.notebooks.get, nid)
        body = {**nb, "sources": service.notebooks.sources(nid), "tables": service.notebooks.tables(nid),
                "turns": service.notebooks.turns(nid)}
        version = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
        if since == version:
            return {"unchanged": True, "version": version}
        return {**body, "version": version}

    @app.patch("/api/notebooks/{nid}")
    def patch_notebook(nid: str, body: NotebookPatch) -> dict:
        if body.pinned is not None:
            _nb(service.notebooks.set_pinned, nid, body.pinned)
        return _nb(service.notebooks.update, nid, title=body.title, instructions=body.instructions,
                   archived=body.archived)

    @app.delete("/api/notebooks/{nid}")
    def delete_notebook(nid: str) -> dict:
        try:
            _nb(service.notebooks.delete, nid)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return {"id": nid, "deleted": True}

    @app.post("/api/notebooks/{nid}/sources", status_code=201)
    async def add_source(nid: str, request: Request, name: str = "data") -> dict:
        """Raw file bytes in the body; the name in the X-File-Name header (or ?name= for scripts). Profiling runs in the
        background; poll the source."""
        data = await request.body()                         # capped by BodyLimit
        header_name = request.headers.get("x-file-name")
        if header_name:
            name = unquote(header_name)
        try:
            _nb(service.notebooks.get, nid)
            return service.notebooks.add_source(nid, name, data)
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.patch("/api/notebooks/{nid}/sources/{sid}")
    def patch_source(nid: str, sid: str, body: SourcePatch) -> dict:
        return _nb(service.notebooks.set_source, nid, sid, included=body.included, removed=body.removed)

    @app.get("/api/notebooks/{nid}/tables")
    def list_tables(nid: str) -> list[dict]:
        _nb(service.notebooks.get, nid)
        return service.notebooks.tables(nid)

    @app.get("/api/notebooks/{nid}/tables/{name}/versions")
    def table_versions(nid: str, name: str) -> list[dict]:
        _nb(service.notebooks.get, nid)
        return service.notebooks.table_versions(nid, name)

    @app.get("/api/notebooks/{nid}/data")
    def notebook_data(nid: str) -> Response:
        """Every file this notebook holds: uploads, kept tables, and each question's inputs and outputs."""
        try:
            data, filename = build_notebook_pack(service, nid, SANDBOX_ROOT)
        except KeyError:
            raise HTTPException(404, "no such notebook item")
        return _zip_file(data, filename)

    @app.get("/api/notebooks/{nid}/tables/{name}/download")
    def download_table(nid: str, name: str, version: int | None = None) -> FileResponse:
        # Versions start at 1. A 0 must not fall through to the latest version (the store tests the version for truth).
        if version is not None and version < 1:
            raise HTTPException(404, "no such table or version")
        try:
            path = service.notebooks.table_path(nid, name, version)
        except KeyError:
            raise HTTPException(404, "no such table or version")
        return FileResponse(path, media_type="text/csv", filename=f"{name}{'' if version is None else f'_v{version}'}.csv")

    def _provider_states() -> list[dict]:
        return [{"name": name, "label": p.label, "enabled": service.settings.provider_enabled(name),
                 "ready": service.settings.provider_ready(name)} for name, p in PROVIDERS.items()]

    @app.get("/api/notebooks/{nid}/sharing")
    def get_sharing(nid: str) -> dict:
        """What this notebook may share: web research on or off, and the providers that may receive its data (null: all).
        ``available`` lists every provider with whether it is turned on and ready. Defaults keep everything on."""
        try:
            sharing = service.get_sharing(nid)
        except KeyError:
            raise HTTPException(404, "no such notebook")
        return {**sharing, "available": _provider_states()}

    @app.put("/api/notebooks/{nid}/sharing")
    def put_sharing(nid: str, body: dict = Body(...)) -> dict:
        """A partial update of the notebook's sharing. Only the fields sent change; ``providers: null`` allows every provider."""
        try:
            patch = normalise_patch(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        try:
            sharing = service.set_sharing(nid, patch)
        except KeyError:
            raise HTTPException(404, "no such notebook")
        return {**sharing, "available": _provider_states()}

    @app.post("/api/notebooks/{nid}/turns", status_code=201)
    def create_turn(nid: str, body: TurnIn, request: Request) -> dict:
        """Send an Idempotency-Key header with a key of your own: a retry with the same key and body returns the first turn."""
        def make() -> dict:
            with create_lock:
                _model_gate(body.model)
                _planner_gate(body.model)
                _admit()
                try:
                    mission_id = service.create_turn(nid, _checked_goal(body.goal), model=body.model,
                                                    approve_actions=body.approve_actions,
                                                    plan_first=body.plan_first, time_limit=body.time_limit)
                except KeyError:
                    raise HTTPException(404, "no such notebook")
                except NotebookBusy as exc:
                    raise HTTPException(409, str(exc))
                except PolicyRefused as exc:
                    raise HTTPException(409, str(exc))
                except ValueError as exc:
                    raise HTTPException(422, str(exc))
                _start_new(mission_id)
                service.notebooks.touch(nid)
                return {"id": mission_id, "seq": service.store.mission(mission_id)["seq"]}
        return _idempotent(request, f"turns:{nid}", body, make)

    @app.post("/api/notebooks/{nid}/quick-answers", status_code=201)
    def create_notebook_quick_answer(nid: str, body: TurnIn, request: Request) -> dict:
        """A quick answer as the notebook's next turn, under the notebook's web research and provider rules.
        Send an Idempotency-Key header (audit F-04), as for a turn: a retry returns the first answer."""
        def make() -> dict:
            with create_lock:
                _model_gate(body.model)
                _planner_gate(body.model)
                _admit()
                try:
                    mission_id = service.create_quick(_checked_goal(body.goal), model=body.model, notebook_id=nid)
                except KeyError:
                    raise HTTPException(404, "no such notebook")
                except (NotebookBusy, PolicyRefused) as exc:
                    raise HTTPException(409, str(exc))
                _start_new(mission_id)
                service.notebooks.touch(nid)
                return {"id": mission_id, "seq": service.store.mission(mission_id)["seq"]}
        return _idempotent(request, f"quick-answers:{nid}", body, make)

    @app.get("/api/notebooks/{nid}/turns")
    def list_turns(nid: str, limit: int = 50, offset: int = 0) -> JSONResponse:
        """The notebook's questions, oldest first. Paged with limit (1 to 200, default 50) and offset; X-Next-Offset is sent
        when another page exists."""
        _nb(service.notebooks.get, nid)
        limit, offset = _page_args(limit, offset)
        return _paged(service.notebooks.turns(nid), limit, offset)

    # -- checkpoints: Fork, Rewind (docs/prophet/fork_rewind_copy.md) --------------------------------------------

    def _checkpoint(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except KeyError:
            raise HTTPException(404, "no such question")
        except (CheckpointBusy, CheckpointRefused) as exc:
            raise HTTPException(409, str(exc))

    @app.post("/api/notebooks/{nid}/turns/{turn_id}/rewind")
    def rewind_notebook(nid: str, turn_id: str) -> dict:
        """Return the notebook to the point before this question. Later questions are hidden, not deleted; Undo restores them
        until a question is sent. The reply carries the text to put back in the message box."""
        return _checkpoint(service.checkpoints.rewind_notebook, nid, turn_id)

    @app.post("/api/notebooks/{nid}/turns/{turn_id}/fork", status_code=201)
    def fork_notebook(nid: str, turn_id: str, body: ForkIn | None = None) -> dict:
        """A new notebook that starts from the point before this question. The original is not changed."""
        return _checkpoint(service.checkpoints.fork_notebook, nid, turn_id, body.title if body else None)

    @app.get("/api/notebooks/{nid}/rewinds")
    def list_rewinds(nid: str) -> list[dict]:
        return _nb(service.checkpoints.rewinds, nid)

    @app.post("/api/missions/{mission_id}/rewind")
    def rewind_forecast(mission_id: str) -> dict:
        """Hide a quick forecast and give back its message, with Undo. For a notebook question use the notebook route."""
        return _checkpoint(service.checkpoints.rewind_forecast, mission_id)

    @app.post("/api/rewinds/{rewind_id}/undo")
    def undo_rewind(rewind_id: str) -> dict:
        return _checkpoint(service.checkpoints.undo_rewind, rewind_id)

    @app.post("/api/missions/{mission_id}/cancel")
    def cancel_mission(mission_id: str) -> dict:
        try:
            return {"status": service.cancel(mission_id)}
        except KeyError:
            raise HTTPException(404, "no such mission")

    @app.post("/api/missions/{mission_id}/resume", status_code=202)
    def resume_mission(mission_id: str) -> dict:
        """Run an interrupted mission again. Completed steps and tool calls are read back from the ledger, not repeated;
        a side-effecting call left in progress still stops the mission for review rather than running twice."""
        try:
            mission = service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        if mission["status"] != "interrupted":
            raise HTTPException(409, "only an interrupted mission can be resumed")
        _admit()
        stop_pending = bool(mission.get("cancel_requested"))
        service.store.clear_cancel(mission_id)    # Resume is newer than a Stop the dead process never honoured
        resumed = False
        try:
            service.start(mission_id)
            resumed = True
        except KeyError:                       # deleted between the read above and the start (audit F-07)
            raise HTTPException(404, "no such mission")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        except LeaseHeld:
            raise HTTPException(409, "this mission is already running")
        except PolicyRefused as exc:
            raise HTTPException(409, str(exc))
        except NotConfigured:
            raise HTTPException(503, planner_problem() or "the planner is not configured")
        finally:
            if stop_pending and not resumed:
                service.store.request_cancel(mission_id)     # a refused resume leaves the Stop as it was
        return {"id": mission_id, "status": "running"}

    def _checkpoint_action(mission_id: str, action) -> dict:
        _admit()
        try:
            action(mission_id)
        except KeyError:
            raise HTTPException(404, "no such mission")
        except (ValueError, PolicyRefused) as exc:
            raise HTTPException(409, str(exc))
        except LeaseHeld:
            raise HTTPException(409, "this mission is already running")
        except NotConfigured:
            raise HTTPException(503, planner_problem() or "the planner is not configured")
        return {"id": mission_id, "status": "running"}

    @app.post("/api/missions/{mission_id}/continue", status_code=202)
    def continue_mission(mission_id: str, body: ContinueIn | None = Body(None)) -> dict:
        """Start the next part of a checkpointed mission with a fresh tool allowance. Completed steps replay from the ledger.
        An optional {"model": id} plans the next part on that catalogue model instead."""
        model = (body.model if body else None) or None
        if model is not None:
            _model_gate(model)
            _planner_gate(model)
        return _checkpoint_action(mission_id, lambda mid: service.continue_mission(mid, model=model))

    @app.post("/api/missions/{mission_id}/answer-now", status_code=202)
    def answer_now(mission_id: str) -> dict:
        """Write the best answer from the evidence gathered so far, labelled partial."""
        return _checkpoint_action(mission_id, service.answer_now)

    # -- settings ------------------------------------------------------------------------------------------------

    def _pool_status() -> dict | None:
        try:
            return shared_client().status()
        except NotConfigured:
            return None

    @app.get("/api/settings")
    def get_settings() -> dict:
        # database_bytes: the mission database file and its write-ahead log, as on disk (no rows are trimmed).
        return {**settings_view(service.settings, service.store, service.datasets, _pool_status()),
                "database_bytes": _database_bytes(service.store.path)}

    @app.put("/api/settings")
    def put_settings(body: dict = Body(...)) -> dict:
        """A partial update. ``nim.keys`` replaces the key list; a masked entry keeps its stored key. Limits are bounded."""
        patch = dict(body)
        nim = patch.pop("nim", None)
        providers = patch.pop("providers", None)
        if nim is not None and (not isinstance(nim, dict) or set(nim) - {"keys"}):
            raise HTTPException(422, "nim accepts only keys")
        if providers is not None and not isinstance(providers, dict):
            raise HTTPException(422, "providers must map a provider name to {keys: [...]}")
        # Every shape check runs before anything is saved. Settings.update() saves the limits first, so a shape error
        # found after it would leave the limits changed and the request refused.
        if isinstance(nim, dict) and "keys" in nim and not isinstance(nim["keys"], list):
            raise HTTPException(422, "nim.keys must be a list of keys")
        for name, entry in (providers or {}).items():
            if name not in PROVIDERS or not isinstance(entry, dict) or set(entry) - {"keys"}:
                raise HTTPException(422, f"providers.{name} accepts only keys for a known provider")
            if "keys" in entry and not isinstance(entry["keys"], list):
                raise HTTPException(422, f"providers.{name}.keys must be a list of keys")
        if isinstance(nim, dict):
            _check_key_lengths(nim.get("keys"))
        for entry in (providers or {}).values():
            _check_key_lengths(entry.get("keys"))
        try:
            # Dry run of the whole save (limits, llm, keys). A refused key after a valid limit must not leave the limit saved.
            service.settings.check_save(body)
            service.settings.update(patch)
            if nim is not None and "keys" in nim:
                service.settings.set_keys(nim["keys"])
            for name, entry in (providers or {}).items():
                if "keys" in entry:
                    service.settings.set_keys(entry["keys"], provider=name)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        return get_settings()

    @app.post("/api/settings/test-keys")
    def test_keys(provider: str = "nim") -> dict:
        """One 1-token call per key of one provider. Each key's status (valid, invalid or untested) and HTTP code are
        saved in settings.json, so the planner stops using an invalid key. No key material and no generated text."""
        if provider not in PROVIDERS:
            raise HTTPException(422, f"unknown provider {provider!r}")
        try:
            rows = probe_provider(provider)
        except NotConfigured as exc:
            raise HTTPException(503, str(exc))
        return {"provider": provider, "keys": service.settings.save_key_checks(provider, rows)}

    from .local_routes import register as register_local
    register_local(app)

    from . import chat_features as chat
    suggestions = getattr(service, "suggestions", None) or chat.Suggestions(may_ask=lambda: _suggestions_may_spend())

    @app.get("/api/search")
    def search_everything(q: str = Query(default="", max_length=200), limit: int = chat.SEARCH_LIMIT) -> dict:
        """Quick forecasts, notebooks and notebook questions whose title, question, answer or instructions contain q."""
        return {"q": q, "terms": chat.search_terms(q), "results": chat.search(service.store, q, max(1, min(int(limit), 100)))}

    @app.get("/api/missions/{mission_id}/feedback")
    def get_feedback(mission_id: str) -> dict:
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such answer")
        return {"feedback": chat.feedback(service.store, mission_id), "reasons": list(chat.FEEDBACK_REASONS),
                "flags": chat.flags(service.store, mission_id)}

    @app.post("/api/missions/{mission_id}/flags", status_code=201)
    def post_flag(mission_id: str, body: dict = Body(...)) -> dict:
        quote, note = _text_field(body, "quote") or "", _text_field(body, "note") or ""
        try:
            return chat.add_flag(service.store, mission_id, quote, note)
        except KeyError:
            raise HTTPException(404, "no such answer")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except PermissionError as exc:
            raise HTTPException(409, str(exc))

    @app.delete("/api/missions/{mission_id}/flags/{flag_id}")
    def delete_flag(mission_id: str, flag_id: int) -> dict:
        try:
            return chat.remove_flag(service.store, mission_id, flag_id)
        except KeyError:
            raise HTTPException(404, "no such flag")

    @app.post("/api/missions/{mission_id}/feedback", status_code=201)
    def post_feedback(mission_id: str, body: dict = Body(...)) -> dict:
        rating = _text_field(body, "rating") or ""
        reason, note = _text_field(body, "reason") or "", _text_field(body, "note") or ""
        try:
            return chat.record_feedback(service.store, mission_id, rating, reason, note)
        except KeyError:
            raise HTTPException(404, "no such answer")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except PermissionError as exc:
            raise HTTPException(409, str(exc))

    @app.get("/api/stats/run-time")
    def run_time() -> dict:
        """Median and 90th percentile run time over runs that ended in this database (measured, not a promise)."""
        return chat.run_time_stats(service.store)

    @app.get("/api/stats/overview")
    def stats_overview(days: int = 30) -> dict:
        """How Prophet has been used here: runs by outcome and kind, per day, run times, ratings, the commonest failure
        reasons and tokens per model, over the last ``days`` (1 to 365)."""
        days = max(1, min(int(days), 365))
        tokens = ledger_for(service.settings.data_root).totals_since(time.time() - days * 86_400)
        return chat.overview(service.store, days, tokens)

    @app.get("/api/needs-you")
    def needs_you() -> dict:
        """Runs waiting for the person's answer, quick forecasts and notebook questions alike."""
        return {"items": chat.needs_you(service.store)}

    @app.get("/api/track-record")
    def track_record_summary() -> dict:
        """Delivered forecasts recorded per target and their latest scores against what was since published (coverage of the
        10-90 range, error of the centre, by months ahead). Measured, from files; scoring runs in scripts/score_track_record.py."""
        from prophet_agent.runtime import track_record
        return track_record.summary()

    from .scorecard_routes import add_routes as add_scorecard_routes
    add_scorecard_routes(app, service)

    @app.get("/api/audit/events")
    def audit_export(since: float | None = None, until: float | None = None, mission_id: str | None = None,
                     kind: list[str] | None = Query(default=None), format: str = "json", limit: int = chat.AUDIT_MAX_ROWS):
        """The event log between two Unix times (since inclusive, until exclusive), as a JSON or CSV download."""
        if format not in ("json", "csv"):
            raise HTTPException(422, "format must be json or csv")
        for name, value in (("since", since), ("until", until)):
            if value is not None and not math.isfinite(value):   # audit F-06: nan and inf are not times
                raise HTTPException(422, f"{name} must be a Unix time in seconds")
        cap = max(1, min(int(limit), chat.AUDIT_MAX_ROWS))
        calls = ledger_for(service.settings.data_root).calls_between(since, until, mission_id, chat.AUDIT_MAX_ROWS)
        rows = chat.audit_events(service.store, since, until, mission_id, kind, cap, model_calls=calls)
        # Audit F-06: a full page may mean rows were cut at the cap, so the response says so (the cap is sent back too).
        truncated = len(rows) >= cap
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        if format == "csv":
            return Response(chat.audit_csv(rows), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="prophet-audit-{stamp}.csv"',
                                     "X-Truncated": "true" if truncated else "false", "X-Row-Limit": str(cap)})
        return Response(json.dumps({"count": len(rows), "events": rows, "truncated": truncated, "limit": cap},
                                   ensure_ascii=False), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="prophet-audit-{stamp}.json"'})

    @app.get("/api/missions/{mission_id}/same-question")
    def same_question(mission_id: str) -> dict:
        """Other runs of the same question in the same place, newest first, with their model and answer text."""
        try:
            return {"runs": chat.same_question(service.store, mission_id)}
        except KeyError:
            raise HTTPException(404, "no such run")

    @app.get("/api/prompts")
    def list_prompts() -> dict:
        """Saved prompts, most recently used first, each with the {{placeholders}} it asks for."""
        return {"prompts": chat.list_prompts(service.store)}

    @app.post("/api/prompts", status_code=201)
    def save_prompt(body: dict = Body(...)) -> dict:
        title, text = _text_field(body, "title"), _text_field(body, "body")
        try:
            return chat.save_prompt(service.store, title, text)
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.patch("/api/prompts/{pid}")
    def patch_prompt(pid: str, body: dict = Body(...)) -> dict:
        title, text = _text_field(body, "title"), _text_field(body, "body")
        used = _bool_field(body, "used")
        try:
            return chat.update_prompt(service.store, pid, title, text, used)
        except KeyError:
            raise HTTPException(404, "no such prompt")
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.delete("/api/prompts/{pid}", status_code=204)
    def delete_prompt(pid: str) -> Response:
        try:
            chat.delete_prompt(service.store, pid)
        except KeyError:
            raise HTTPException(404, "no such prompt")
        return Response(status_code=204)

    @app.get("/api/feedback/summary")
    def feedback_summary() -> dict:
        return chat.feedback_summary(service.store)

    @app.get("/api/missions/{mission_id}/notes")
    def list_notes(mission_id: str) -> dict:
        """Notes the person sent to this run while it worked, each with when the planner first read it (null: not yet)."""
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such answer")
        from prophet_agent.runtime import notes
        return {"notes": notes.for_run(service.store, mission_id)}

    @app.post("/api/missions/{mission_id}/notes", status_code=201)
    def add_note(mission_id: str, body: dict = Body(...)) -> dict:
        """A note for a full run that is working, or paused at a checkpoint; the planner reads it at its next step (for a
        paused run, the first step after Continue). A quick answer has no next step, and a run that ended has none either
        (409): ask a follow-up instead."""
        _text_field(body, "text")          # a wrong type is refused before the run is looked up
        try:
            mission = service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such answer")
        if (mission.get("budget") or {}).get("mode") == "quick":
            raise HTTPException(409, "A quick answer makes one reply and reads no notes. Ask a follow-up instead.")
        from prophet_agent.api.service import RESUMABLE_AT_CHECKPOINT
        from prophet_agent.runtime import notes
        # Audit F-08: the status is read and the note written under one lock, so a run cannot end between the two.
        with service.store.lock:
            mission = service.store.mission(mission_id)
            if mission["status"] not in ("running", "queued", "created", *RESUMABLE_AT_CHECKPOINT):
                raise HTTPException(409, "This run is not working any more, so it would not read the note. Ask a follow-up instead.")
            try:
                return notes.add(service.store, mission_id, body.get("text"))
            except ValueError as exc:
                raise HTTPException(422, str(exc))

    def _note_target(mission_id: str) -> dict:
        """The run, if it still reads notes: working, or paused where Continue reads them. Otherwise 409."""
        try:
            mission = service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such answer")
        from prophet_agent.api.service import RESUMABLE_AT_CHECKPOINT
        if mission["status"] not in ("running", "queued", "created", *RESUMABLE_AT_CHECKPOINT):
            raise HTTPException(409, "This run is not working any more, so a note cannot be changed.")
        return mission

    @app.patch("/api/missions/{mission_id}/notes/{note_id}")
    def edit_note(mission_id: str, note_id: int, body: dict = Body(...)) -> dict:
        """Changes the text of a note the planner has not read yet. A note already read is refused (409)."""
        _note_target(mission_id)
        from prophet_agent.runtime import notes
        try:
            return notes.update(service.store, mission_id, note_id, _text_field(body, "text"))
        except KeyError:
            raise HTTPException(404, "no such note")
        except notes.NoteRead as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.delete("/api/missions/{mission_id}/notes/{note_id}")
    def withdraw_note(mission_id: str, note_id: int) -> dict:
        """Withdraws a note the planner has not read yet. A note already read is refused (409)."""
        _note_target(mission_id)
        from prophet_agent.runtime import notes
        try:
            notes.withdraw(service.store, mission_id, note_id)
        except KeyError:
            raise HTTPException(404, "no such note")
        except notes.NoteRead as exc:
            raise HTTPException(409, str(exc))
        return {"withdrawn": note_id}

    @app.get("/api/missions/{mission_id}/fetched")
    def mission_fetched(mission_id: str) -> dict:
        """The files this run fetched from open-data, web and market sources, each with its source and whether Prophet can
        fetch it again (refreshable). An upload attached to the question is not here."""
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such answer")
        out: list[dict] = []
        seen: set[str] = set()
        for tool in ("download_open_data", "download_web_data", "download_market_prices"):
            for result in service.store.tool_results(mission_id, tool):
                did = result.get("dataset_id") if isinstance(result, dict) else None
                if not isinstance(did, str) or did in seen:
                    continue
                seen.add(did)
                try:
                    meta = service.datasets.get(did)
                except KeyError:
                    continue
                prov = meta.get("provenance") or {}
                out.append({"id": did, "name": meta["name"], "bytes": meta["bytes"], "created": meta["created"],
                            "source": prov.get("source"),
                            "refreshable": bool(prov.get("source") and isinstance(prov.get("params"), dict))})
        return {"fetched": out}

    @app.get("/api/missions/{mission_id}/usage")
    def mission_usage(mission_id: str) -> dict:
        """Model calls and tokens this run used, its sub-agents included, as the providers reported them. Runs from before
        calls were tagged with their run show none."""
        try:
            service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such answer")
        ledger = ledger_for(service.settings.data_root)
        # The cost is an estimate from the owner's prices; without a price for a model it says which models are unpriced.
        return {**ledger.for_run(mission_id), "cost": ledger.cost_for_run(mission_id)}

    @app.get("/api/missions/{mission_id}/suggestions")
    def mission_suggestions(mission_id: str) -> dict:
        try:
            mission = service.store.mission(mission_id)
        except KeyError:
            raise HTTPException(404, "no such answer")
        return suggestions.get(mission)

    def _markdown(name: str, text: str) -> Response:
        return Response(text, media_type="text/markdown; charset=utf-8",
                        headers={"content-disposition": f'attachment; filename="{name}"'})

    @app.get("/api/missions/{mission_id}/export.md")
    def export_mission_markdown(mission_id: str) -> Response:
        try:
            models = ledger_for(service.settings.data_root).for_run(mission_id)["by_model"]
            return _markdown(*chat.mission_markdown(service.store, mission_id, models))
        except KeyError:
            raise HTTPException(404, "no such answer")

    @app.get("/api/notebooks/{nid}/export.md")
    def export_notebook_markdown(nid: str) -> Response:
        try:
            nb = service.notebooks.get(nid)
        except KeyError:
            raise HTTPException(404, "no such notebook")

        class _View:
            def get(self, _nid):
                return {**nb, "sources": service.notebooks.sources(nid), "turns": service.notebooks.turns(nid)}
        return _markdown(*chat.notebook_markdown(service.store, _View(), nid))

    @app.get("/api/usage/prices")
    def get_usage_prices() -> dict:
        return {"prices": ledger_for(service.settings.data_root).prices(), "currencies": list(PRICE_CURRENCIES)}

    @app.put("/api/usage/prices")
    def put_usage_price(body: dict = Body(...)) -> dict:
        """Set or clear the owner's price for one model. Both prices null clears it. A price is per million tokens."""
        ledger = ledger_for(service.settings.data_root)
        model = body.get("model")
        if not isinstance(model, str):
            raise HTTPException(422, "model must be a model id")
        if body.get("input_per_million") is None and body.get("output_per_million") is None:
            ledger.clear_price(model)
            return get_usage_prices()
        try:
            ledger.set_price(model, body.get("currency"), body.get("input_per_million"), body.get("output_per_million"),
                             {m.id for m in CATALOG})
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        return get_usage_prices()

    @app.get("/api/usage")
    def get_usage() -> dict:
        """Tokens used per model over the last 1, 7 and 30 days, with the ceilings set in Settings and when each window
        frees up again. Every catalog model is listed, whether or not it is switched on."""
        ledger = ledger_for(service.settings.data_root)
        budgets = service.settings.budgets()
        return {"models": ledger.summary(CATALOG, budgets)}

    @app.get("/api/settings/export")
    def export_data() -> JSONResponse:
        data = service.settings.export(service.store, service.datasets)
        return JSONResponse(data, headers={"content-disposition": 'attachment; filename="prophet-export.json"'})

    @app.post("/api/settings/clear-data")
    def clear_data(body: dict = Body(...)) -> dict:
        """Delete missions, notebooks, uploads and sandbox output. Settings and keys are kept. Needs the exact phrase."""
        try:
            removed = service.settings.clear(service.store, ACTIVE, _text_field(body, "confirm") or "")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except RuntimeError as exc:
            raise HTTPException(409, str(exc))
        return {"removed": removed}

    if WEB_DIST.is_dir():
        from fastapi.staticfiles import StaticFiles
        from starlette.exceptions import HTTPException as StarletteHTTPException

        class _Pages(StaticFiles):
            """The built page, plus the app's own addresses: /n/<id> (notebook) and /c/<id> (quick forecast) are not files, so
            they get the page and the page opens the place. Any other missing path stays a 404."""

            async def get_response(self, path, scope):
                try:
                    response = await super().get_response(path, scope)
                except StarletteHTTPException as exc:
                    if exc.status_code != 404 or not re.fullmatch(r"(n|c)/[A-Za-z0-9_-]{1,64}/?", path):
                        raise
                    response = await super().get_response("index.html", scope)
                # The page names its scripts by version, so a kept copy of it would run the old console after an update. The
                # browser may keep the copy but asks first; the scripts themselves never change under one name.
                named = path.startswith("assets/") and response.status_code in (200, 304)
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if named else "no-cache"
                return response

        app.mount("/", _Pages(directory=WEB_DIST, html=True), name="web")

    return app


def default_brain_factory(model: str | None = None):
    """Build the planner for the chosen model, or for the default chain (the planner's provider and its enabled models).
    Raises NotConfigured when nothing can plan, and ValueError for an unknown or switched-off model."""
    from prophet_agent.nim.transport import shared_client
    from prophet_agent.runtime.goal import NimBrain
    from prophet_agent.settings import Settings
    provider, models = Settings().planner_choice(model=model)
    return NimBrain(shared_client(provider), models=list(models))


__all__ = ["create_app", "default_brain_factory"]
