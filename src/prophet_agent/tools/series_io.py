"""Where a tool's series comes from: numbers in the call, or a file an earlier analysis step wrote.

Motivation vs Logic
Motivation: a real series can have thousands of points. The planner should not have to copy them into a tool call, and a
copy can silently drop or alter values. Analysis code in the sandbox cleans and shapes the data, then hands the result
over by reference.
Logic: ``values`` is a list of numbers. ``source`` names a sandbox run and a file in its ``out/`` folder (written with
``prophet_lib.save_series``), and optionally one series inside it. The run id must be a hex id and the file must stay
inside ``out/``. Anything that is not a finite number is refused with a message that says what to fix.
Provenance: a series file may carry a ``provenance`` block (origin retrieved, user or synthetic). ``resolve_series`` refuses a
retrieved claim with no research fetch record, and a synthetic series that names a source. Motivation: SciRes run (2026-11-24)
generated numbers with numpy and labelled them as NOAA data.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any, Iterator

import numpy as np

from prophet_agent.sandbox.runner import OUT_DIR, SANDBOX_ROOT

MAX_SERIES = 100_000
MAX_NAMED = 100
RUN_ID = re.compile(r"^[0-9a-f]{32}$")

VALUES_HELP = "list of numbers, oldest first (give this or source, not both)"
SOURCE_HELP = ("object {run_id: id of the analysis run that wrote the file, file: 'out/series.json', name: optional "
               "series name} to read the series from that run instead of values")


def read_series_names(args: dict) -> dict:
    """Live GOLD f27de9ee sent series and period, the names backtest_series already reads. They name values and season."""
    out = dict(args)
    if "values" not in out and "series" in out:
        out["values"] = out.pop("series")
    else:
        out.pop("series", None)
    if "season" not in out and "period" in out:
        out["season"] = out.pop("period")
    else:
        out.pop("period", None)
    return out


def read_lab_names(args: dict) -> dict:
    """control_lab names the cycle length period. Live planners also send series and season."""
    out = dict(args)
    if "values" not in out and "series" in out:
        out["values"] = out.pop("series")
    else:
        out.pop("series", None)
    if "period" not in out and "season" in out:
        out["period"] = out.pop("season")
    else:
        out.pop("season", None)
    return out


def _clean(name: str, raw: Any) -> np.ndarray:
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"series {name!r} must be a non-empty list of numbers")
    if len(raw) > MAX_SERIES:
        raise ValueError(f"series {name!r} has {len(raw)} points; the limit is {MAX_SERIES}")
    # Round 6m: numpy turned a nested list into a two-dimensional array and text such as "1" into a number without a word.
    # Both are refused here, with the form the values must take.
    if any(isinstance(v, (list, tuple, dict)) for v in raw):
        raise ValueError(f"series {name!r} must be one flat list of numbers, not a list of lists or objects")
    if any(isinstance(v, (str, bool)) for v in raw):
        raise ValueError(f"series {name!r} contains values that are not numbers (text or true/false); give numbers only")
    try:
        arr = np.asarray(raw, dtype=np.float64)
    except (TypeError, ValueError):
        raise ValueError(f"series {name!r} contains values that are not numbers")
    bad = int((~np.isfinite(arr)).sum())
    if bad:
        raise ValueError(f"series {name!r} has {bad} missing or non-finite values; fill or drop them in the analysis "
                         "step and save again, so the choice is explicit")
    return arr


def missing_output(run_id: str, rel: str) -> str:
    """Why a named output is not there, with what would fix it: the run does not exist (an id that no tool returned), or
    it exists and these are the files it did write.

    Live electricity rep4 (2026-11-23): three calls named files their runs never wrote, one with a run id no tool had
    returned. "no file" alone left the planner guessing which run held the file.
    """
    base = SANDBOX_ROOT / run_id
    if not base.is_dir():
        return (f"no run {run_id} exists. A run id is the run_id a sandbox_python result returned; copy it from that "
                "result, or re-run the step that writes the file")
    out = base / OUT_DIR
    if rel.startswith("in/") and (base / rel).is_file():
        # Mission HOUSING (2026-12-22): a backtest was pointed at the downloaded table itself.
        return (f"{rel!r} is a table run {run_id} read, not a series it wrote. In a sandbox_python cell read the table, pick the rows and "
                "the value column, and save them with pl.save_series(..., path='out/series.json'); then pass that run's id and "
                "out/series.json")
    wrote = sorted(str(f.relative_to(base)) for f in out.rglob("*") if f.is_file())[:12] if out.is_dir() else []
    return (f"no file {rel!r} in the outputs of run {run_id}; that run wrote "
            + (", ".join(wrote) if wrote else "no files") + ". Name one of those, or the run that saved this file")


def _out_file(run_id: str, rel: str) -> Path:
    """The resolved path of ``rel`` inside the run's ``out/`` folder. Raises ValueError when it lies elsewhere. Every reader of
    a source file goes through here: an absolute or ``../`` name used to read any file on disk (round 6l, audit item 6)."""
    base = (SANDBOX_ROOT / run_id).resolve()
    target = (base / rel).resolve()
    if not str(target).startswith(str((base / OUT_DIR).resolve()) + "/"):
        raise ValueError(missing_output(run_id, rel))
    return target


def run_id_refusal(source: Any, label: str = "source") -> str:
    """The refusal for a ``source`` without a 32-character run id, saying how to pass one.

    Round 20261207-100906 (EPL, mission c598d2d2): simulate_season was refused five times with "source needs run_id (the
    32-character id of the analysis run that wrote the file)". The calls gave {"file": "in/epl-2026-GMTStandardTime.csv",
    "run_id": "2"}, a file a download landed with a run id the model made up, and football-data.co.uk addresses as {"file":
    <url>} with no run id; the refusal named neither the argument nor the form that works, and the lead re-sent the shape."""
    if not isinstance(source, dict):
        given = f"{label} is {type(source).__name__ if source is not None else 'missing'}"
    elif source.get("run_id") in (None, ""):
        given = f"{label} has no run_id"
    else:
        given = f"{label} has run_id {str(source.get('run_id'))[:40]!r}"
    return ("source needs run_id (the 32-character id of the analysis run that wrote the file). " + given + ". Pass "
            + label + ' as {"run_id": "<32 lowercase hex characters>", "file": "out/<name>"}: the run_id is the one a '
            "sandbox_python result returned for the run that wrote out/<name> (copy it from that result, never type a short "
            "number), and file is a path under that run's out/ folder. A file download_web_data or an upload put in the "
            "mission has no run: name it as plain text, the mission file name, and a football-data.co.uk season as its web "
            "address text, not as {run_id, file}")


def source_path(args: dict) -> Path:
    """The file a ``source`` argument names, after the same checks as resolve_series: a hex run id and a file inside the
    run's ``out/`` folder. Raises ValueError with the fix when either check fails."""
    source = args.get("source")
    if not isinstance(source, dict) or not RUN_ID.match(str(source.get("run_id", ""))):
        raise ValueError(run_id_refusal(source))
    rel = str(source.get("file", f"{OUT_DIR}/series.json"))
    target = _out_file(source["run_id"], rel)
    if not target.is_file():
        raise ValueError(missing_output(source["run_id"], rel))
    return target


PROVENANCE_ORIGINS = ("retrieved", "user", "synthetic")
RETRIEVED_SYNONYMS = frozenset({"market", "download", "downloaded", "official", "api", "open data", "open_data", "web",
                                "fetched", "measured", "observed", "primary"})
SOURCE_ID = re.compile(r"^S\d+$")          # the id web research gives each source it reads: S1, S2, ...
HTTP_URL = re.compile(r"^https?://\S+$")


def _fetch_record_exists(url: str) -> bool:
    """True when a fetch record with ok set exists for this URL: the entry research/fetch.py writes after it reads a page, or
    the one opendata/fetch.py writes after a download lands. A URL nothing fetched has no record, so a claim to it is refused."""
    from prophet_agent.opendata.fetch import download_record_path, endpoint_of
    from prophet_agent.research.search import cache_key, cache_root
    for path in (cache_root() / "pages" / f"{cache_key('page', url)}.json", download_record_path(url),
                 download_record_path(endpoint_of(url))):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and doc.get("ok") is True:
            return True               # a page research read, or a file a download tool landed (opendata/fetch.py)
    return _stored_download(url)


def _addresses(prov: Any) -> list[str]:
    """The addresses a dataset's provenance records. A market price file records ``endpoint`` and no ``url``, so until
    2026-12-22 no series built from one could be traced to its download, and a correct file was refused."""
    if not isinstance(prov, dict):
        return []
    return [prov[k] for k in ("url", "final_url", "endpoint") if isinstance(prov.get(k), str) and prov[k]]


_RECORDS: dict[Path, tuple[str, list[str]]] = {}      # a stored dataset never changes, so its record is read once per process


def _dataset_records(root: Path) -> Iterator[tuple[str, list[str]]]:
    """(sha256, addresses) of every stored dataset, newest first.

    The scan used to stop after 2,000 folders in whatever order the disk gave them. The store held 4,254 on 2026-12-22, so
    more than half of the real downloads could not be found and their series were refused as untraced."""
    folders = []
    for folder in root.iterdir():
        try:
            folders.append((folder.stat().st_mtime, folder))
        except OSError:
            continue
    for _when, folder in sorted(folders, key=lambda f: f[0], reverse=True):
        if folder not in _RECORDS:
            try:
                meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(meta, dict) or not meta.get("sha256"):
                continue
            _RECORDS[folder] = (str(meta["sha256"]), _addresses(meta.get("provenance")))
        yield _RECORDS[folder]


def _stored_download(url: str, datasets_root: Path | None = None) -> bool:
    """True when a stored dataset was downloaded from this address (its provenance url or final_url).

    Round 6 (GISTEMP): the .txt file was landed before download records existed, and download_web_data reused the stored
    copy without fetching again, so no record was ever written; backtest_series refused the series four times.
    """
    root = datasets_root or _datasets_root()
    if not root.is_dir():
        return False
    want = url.strip()
    return any(want in addresses for _sha, addresses in _dataset_records(root))


def check_provenance(raw: Any, name: str = "series") -> dict | None:
    """The provenance block a series file or call carries, checked. None when nothing is recorded. Raises ValueError with the fix.

    origin "retrieved": numbers copied from pages the research read. It names the source (source_name) and each page (sources:
    [{id: 'S2', url}]), and each URL must have a research fetch record. origin "user": the person's own file. origin
    "synthetic": generated for a test or a stand-in; it can never name a source, so it can never be read as one.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"provenance of {name!r} must be an object with origin, source_name and sources")
    origin = raw.get("origin")
    # Panel round 4 (NVDA): origin "market" for a download_market_prices file was refused five times. Words that mean "fetched
    # from a source" are read as retrieved, which still needs source_name and fetch-recorded urls below.
    if isinstance(origin, str) and origin.strip().lower() in RETRIEVED_SYNONYMS:
        origin = "retrieved"
    if origin not in PROVENANCE_ORIGINS:
        # Live, 30 December 2026: a cell named the person's own file as the origin and the run never found the fix.
        hint = (f". For the person's own file pass provenance={{'origin': 'user', 'source_name': '{origin}'}}"
                if isinstance(origin, str) and re.search(r"\.(csv|tsv|txt|xlsx|xlsm|xlsb|xls|ods|parquet|feather|json)$", origin, re.I)
                else "")
        raise ValueError(f"provenance of {name!r} needs origin: one of {', '.join(PROVENANCE_ORIGINS)}{hint}")
    source_name = raw.get("source_name")
    if source_name is not None and (not isinstance(source_name, str) or not source_name.strip()):
        raise ValueError(f"provenance of {name!r}: source_name is the source's name, as text")
    name_text = source_name.strip() if isinstance(source_name, str) else ""
    if origin == "synthetic":
        if name_text:
            raise ValueError(f"series {name!r} is synthetic, so it cannot be labelled with the source {name_text!r}. Label it "
                             "synthetic, or retrieve the source with web research and record its id and URL")
        return {"origin": "synthetic"}
    if origin == "user":
        return {"origin": "user", **({"source_name": name_text} if name_text else {})}
    sources = raw.get("sources")
    if not name_text or not isinstance(sources, list) or not sources:
        raise ValueError(f"series {name!r} claims a retrieved source, so it needs source_name and sources: a list of "
                         "{id: 'S<n>', url} taken from the research record")
    clean = []
    for src in sources:
        if not isinstance(src, dict):
            raise ValueError(f"each source of {name!r} is an object with id and url")
        sid, url = src.get("id"), src.get("url")
        if not isinstance(sid, str) or not SOURCE_ID.match(sid):
            # Round 20261207-012139 (SPX): a lane saved the official series with the source id "official_series" and the
            # Shiller address the harness had fetched and recorded; the lead changed the id in its own call six times (the
            # file's block is what is read) and the mission stalled. The id is a label; the address and its fetch record are
            # what trace the source. A page this mission has a record for keeps its address under the next free S<n>.
            # A missing id stays refused (test_provenance_guard); a label that names a tool or a dataset does not.
            if (isinstance(sid, str) and sid.strip() and isinstance(url, str) and HTTP_URL.match(url.strip())
                    and _fetch_record_exists(url.strip())):
                taken = {c["id"] for c in clean} | {x.get("id") for x in sources if isinstance(x, dict)}
                sid = next(f"S{n}" for n in range(1, 99) if f"S{n}" not in taken)
            else:
                raise ValueError(f"a source of {name!r} needs id: the research id, such as 'S2' (the id is written in the "
                                 "series file's own provenance block, not in this call; save the file again with it)")
        if not isinstance(url, str) or not HTTP_URL.match(url.strip()):
            raise ValueError(f"source {sid} of {name!r} needs a url that starts with http:// or https://")
        if not _fetch_record_exists(url.strip()):
            raise ValueError(f"source {sid} ({url.strip()}) has no fetch record, so the research did not read it. Fetch the page "
                             "with web research or download it with download_web_data first, or label the series synthetic or user-supplied")
        clean.append({"id": sid, "url": url.strip()})
    return {"origin": "retrieved", "source_name": name_text, "sources": clean}


def traced_provenance(raw: Any, rel: str, run_id: str) -> dict | None:
    """The checked provenance of a series file. A retrieved claim whose cited sources fail the check, from a series traced
    (through carried files) to downloads of this mission, is kept with those downloads as its sources.

    Motivation: panel rounds 4 to 6 (AUUNEMP, NEM, GISTEMP), the series came from download_open_data files, but the cell
    cited a page address, a made-up host, or a dataset id instead of 'S1', and backtest_series refused it until the run
    stalled; the hint naming the right address (round 4) was not always followed. Logic: the downloads are known from the
    sha256 of the run's inputs and each has a download record, so the claim is supported as well as a correct citation
    would be. Synthetic and user origins pass or fail as before; with nothing traced the refusal stands, naming the fix.
    """
    try:
        return check_provenance(raw, rel)
    except ValueError as exc:
        inherited = carried_provenance(run_id)
        if inherited is not None:
            return inherited
        urls = input_source_urls(run_id)
        # The downloads are proved by hash, so a block that names its source in another way ("source": "Yahoo Finance", an
        # origin of "FRED") is not sent back to be reworded (Gold and Bitcoin, 2026-12-22). A series that calls itself synthetic
        # or the person's own is not given a source it did not claim.
        origin = raw.get("origin") if isinstance(raw, dict) else None
        claimed = isinstance(raw, dict) and str(origin or "").strip().lower() not in ("synthetic", "user")
        if not urls or not claimed:
            if urls:
                listed = "; ".join(f"{name} came from {url}" for name, url in sorted(urls.items())[:6])
                raise ValueError(f"{exc}. The files behind this series were downloaded in this mission: {listed}. Use "
                                 "that address as the source url with origin retrieved, and save the series again") from None
            raise
        name = next((raw[k] for k in ("source_name", "source") if isinstance(raw.get(k), str) and raw[k].strip()), None)
        sources = [{"id": f"S{i}", "url": url} for i, url in enumerate(sorted(set(urls.values()))[:6], start=1)]
        return {"origin": "retrieved", "source_name": (name or urlsplit(sources[0]["url"]).hostname or "download").strip(),
                "sources": sources, "traced": True}


def carried_provenance(run_id: str) -> dict | None:
    """The provenance of a series file this run read from its carried inputs, when that provenance passes the check.

    Round 20261128-201606 (VNUNEMP): the lead loaded the official series (saved with its releases as sources), re-saved it
    with a dated index and a made-up source id, and backtest_series refused the new file four times. A series built from a
    carried series file with a checked source keeps that source."""
    if not RUN_ID.match(run_id or ""):
        return None
    carried = SANDBOX_ROOT / run_id / "in" / "carried"
    if not carried.is_dir():
        return None
    for f in sorted(carried.rglob("*.json"))[:40]:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        prov = doc.get("provenance") if isinstance(doc, dict) and "series" in doc else None
        if not isinstance(prov, dict) or prov.get("origin") != "retrieved":
            continue
        try:
            ok = check_provenance(prov, f.name)
        except ValueError:
            continue
        if ok:
            return {**ok, "inherited_from": f.name}
    return None


def series_provenance(args: dict) -> dict | None:
    """The checked provenance of the series a call names: the block in the source file, or one passed with values. Raises
    ValueError when the block is inconsistent (see check_provenance)."""
    source = args.get("source")
    if isinstance(source, dict) and RUN_ID.match(str(source.get("run_id", ""))):
        rel = str(source.get("file", f"{OUT_DIR}/series.json"))
        target = source_path(args)                        # a missing file or run raises, with the fix
        try:
            doc = json.loads(target.read_text(encoding="utf-8"))
        except ValueError:
            return None
        return traced_provenance(doc.get("provenance") if isinstance(doc, dict) else None, rel, source["run_id"])
    return check_provenance(args.get("provenance"), "series")


def provenance_label(prov: dict | None) -> str:
    """How an answer names where a series came from: the named source with its research ids and URLs, "user-supplied",
    "synthetic (generated, not observed)", or "source not recorded". Only a retrieved origin ever carries a source name."""
    if not prov or prov.get("origin") not in PROVENANCE_ORIGINS:
        return "source not recorded"
    if prov["origin"] == "synthetic":
        return "synthetic (generated, not observed)"
    if prov["origin"] == "user":
        return "user-supplied" + (f" ({prov['source_name']})" if prov.get("source_name") else "")
    refs = "; ".join(f"{s['id']} {s['url']}" for s in prov["sources"])
    return f"{prov['source_name']} ({refs})"


DATASETS_ROOT: Path | None = None   # None: the datasets folder beside the sandbox root in use


def _datasets_root() -> Path:
    """The dataset store beside the sandbox root in use, read at call time so a test that moves one moves both."""
    return DATASETS_ROOT if DATASETS_ROOT is not None else SANDBOX_ROOT.parent / "datasets"


def input_source_urls(run_id: str, datasets_root: Path | None = None) -> dict[str, str]:
    """The download address of each file the run read from in/ (not carried outputs), matched to the dataset records by sha256.

    Motivation: panel round 4 (AUUNEMP, 2026-11-27), a series built from an abs_sdmx download named its source as "ABS SDMX flow
    ABS,LF,1.0.0 key ..." and backtest_series refused it six times; the planner never had the address to copy. The refusal now
    names it. Logic: hash each file in the run's in/ folder and look it up among the dataset records' provenance.
    """
    import hashlib
    root = datasets_root or _datasets_root()
    if not RUN_ID.match(run_id) or not root.is_dir():
        return {}
    # Round 5 (AUUNEMP, NEM): the series was built from files carried from an earlier run, whose own in/ held the download.
    # The sandbox tool records where each carried file came from (carried_from.json); follow that chain a few runs back.
    wanted: dict[str, str] = {}
    queue, seen = [run_id], set()
    while queue and len(seen) < 12:
        rid = queue.pop(0)
        if rid in seen or not RUN_ID.match(rid):
            continue
        seen.add(rid)
        inbox = SANDBOX_ROOT / rid / "in"
        if inbox.is_dir():
            for f in inbox.iterdir():
                if f.is_file() and not f.is_symlink():
                    try:
                        wanted.setdefault(hashlib.sha256(f.read_bytes()).hexdigest(), f.name)
                    except OSError:
                        continue
        try:
            origin = json.loads((SANDBOX_ROOT / rid / "carried_from.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            origin = {}
        if isinstance(origin, dict):
            queue.extend(str(v) for v in origin.values())
    if not wanted:
        return {}
    out: dict[str, str] = {}
    for sha, addresses in _dataset_records(root):
        name = wanted.pop(sha, None)
        url = next((a for a in addresses if HTTP_URL.match(a)), None)
        if name and url:
            out[name] = url
        if not wanted:
            break
    return out


# Numbers of series whose provenance was refused, so the same numbers cannot come back typed into values. VN Unemployment
# (2026-11-27): backtest_series refused an interpolated file four times as "synthetic, cannot be labelled World Bank", then
# received the same 24 numbers as values and forecast them.
REFUSED_SERIES: dict[tuple, str] = {}
MIN_REFUSED_RUN = 8


def _fingerprint(arr: Any) -> tuple:
    return tuple(round(float(v), 3) for v in np.asarray(arr, dtype=float).ravel() if np.isfinite(v))


def _remember_refused(doc: Any, reason: str) -> None:
    body = series_body(doc)
    arrays = body.values() if isinstance(body, dict) else [body]
    for arr in arrays:
        try:
            fp = _fingerprint(arr)
        except (TypeError, ValueError):
            continue
        if len(fp) >= MIN_REFUSED_RUN:
            REFUSED_SERIES[fp] = reason


def _refused_copy(values: np.ndarray) -> str | None:
    fp = _fingerprint(values)
    if len(fp) < MIN_REFUSED_RUN:
        return None
    for known, reason in REFUSED_SERIES.items():
        if len(known) < len(fp):
            continue
        for i in range(len(known) - len(fp) + 1):
            if known[i:i + len(fp)] == fp:
                return reason
    return None


def series_body(doc: Any) -> Any:
    """The numbers in a series file: ``series`` as pl.save_series writes it, or ``values`` when a cell wrote the file by hand
    (the housing mission of 2026-12-22 saved {"name", "values", "dates"} and was refused twice for the key's name)."""
    if not isinstance(doc, dict):
        return doc
    if doc.get("series") is None and isinstance(doc.get("values"), (list, dict)):
        label = doc.get("name")
        return {label: doc["values"]} if isinstance(label, str) and label and isinstance(doc["values"], list) else doc["values"]
    return doc.get("series")


_QUARTER = re.compile(r"(\d{4})[- ]?Q([1-4])", re.I)


def iso_period(label: Any) -> str | None:
    """A date or a period label ("2026-Q3", "2026-07", "2026") as an ISO date, a period by its first day. None for anything else."""
    import datetime as _dt
    text = str(label).strip() if isinstance(label, str) else ""
    if m := _QUARTER.fullmatch(text):
        return f"{m.group(1)}-{3 * int(m.group(2)) - 2:02d}-01"
    if re.fullmatch(r"\d{4}-\d{2}", text):
        text += "-01"
    elif re.fullmatch(r"\d{4}", text):
        text += "-01-01"
    try:
        _dt.date.fromisoformat(text[:10])
    except ValueError:
        return None
    return text


def series_dates(doc: Any) -> Any:
    """The dates in a series file: ``dates`` as pl.save_series writes it, or the one other list of dates or periods as long as the
    values when a cell wrote the file by hand.

    Mission HOUSING (2026-12-22) saved 61 quarters under "periods" ("2011-Q3"). They were not read, so the forecast had no dates, the
    age of the data was never checked, and the answer told the person that "the series step is not recorded"."""
    if not isinstance(doc, dict):
        return None
    given = doc.get("dates")
    if isinstance(given, list):
        iso = [iso_period(d) for d in given]
        return iso if all(iso) else given
    body = doc.get("series") if doc.get("series") is not None else doc.get("values")
    if given is not None or not isinstance(body, list) or not body:
        return given
    found = [iso for k, v in doc.items() if k not in ("series", "values") and isinstance(v, list) and len(v) == len(body)
             and all(iso := [iso_period(d) for d in v])]
    return found[0] if len(found) == 1 else None


def series_digest(values: Any) -> str:
    """A short fingerprint of a series' values, so a forecast and a backtest of the same numbers are known to be of the same
    series whatever their files are called (panel round 20270101-123606, GOLD). Dates are left out: files write them differently."""
    return hashlib.sha256(np.asarray(values, dtype=np.float64).tobytes()).hexdigest()[:16]


def resolve_series(args: dict) -> list[tuple[str, np.ndarray]]:
    values, source = args.get("values"), args.get("source")
    if source is not None and isinstance(values, list) and len(values) <= 1:
        values = None      # one number is never a series: a live run sent the latest reading beside its source (2026-12-23)
    if (values is None) == (source is None):
        raise ValueError("give exactly one of values or source" + ("" if values is None else
                         ": both were given, so leave values out to read the file, or leave source out to use the list"))
    if values is not None:
        clean = _clean("series", values)
        reason = _refused_copy(clean)
        if reason:
            raise ValueError(f"these values are the numbers of a series already refused in this run ({reason}); passing "
                             "them as values does not change where they came from. Fix the series' provenance, or label it "
                             "synthetic and say so in the answer")
        return [("series", clean)]
    if not isinstance(source, dict) or not RUN_ID.match(str(source.get("run_id", ""))):
        raise ValueError(run_id_refusal(source))
    rel = str(source.get("file", f"{OUT_DIR}/series.json"))
    target = _out_file(source["run_id"], rel)
    if not target.is_file():
        raise ValueError(missing_output(source["run_id"], rel))
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError(f"{rel} is not valid JSON; write it with prophet_lib.save_series")
    if isinstance(doc, dict):
        try:
            traced_provenance(doc.get("provenance"), rel, source["run_id"])   # refuses an unsupported claim, with the fix
        except ValueError as exc:
            _remember_refused(doc, str(exc)[:200])
            raise
    body = series_body(doc)
    if isinstance(body, list):
        named = {"series": body}
    elif isinstance(body, dict):
        named = body
    else:
        raise ValueError(f"{rel} holds no series: write it with pl.save_series(series, {rel!r}, dates=dates), or as a list of "
                         "numbers or a dict of named lists under the key 'series'")
    want = source.get("name")
    if want is not None and not isinstance(want, (str, list)):
        # A dict is unhashable and raised a bare TypeError in the lookup below; a number is not a series name either (round 6m).
        raise ValueError("source.name is one series name (text), or a list of series names")
    if isinstance(want, list):
        # A subset of a panel (live electricity rep5: a list of ten names failed with "unhashable type: 'list'", three times).
        if not want or not all(isinstance(n, str) for n in want):
            raise ValueError("source.name is one series name, or a list of series names")
        absent = [n for n in want if n not in named]
        if absent:
            raise ValueError(f"series {absent[:10]} not in the file; available: {sorted(named)[:20]}")
        named, want = {n: named[n] for n in dict.fromkeys(want)}, None
    if want is not None:
        if want not in named and len(named) == 1:
            want = next(iter(named))          # one series in the file: no ambiguity, so a wrong name is not an error
        if want not in named:
            raise ValueError(f"series {want!r} not in the file; available: {sorted(named)[:20]}")
        named = {want: named[want]}
    if len(named) > MAX_NAMED:
        raise ValueError(f"{len(named)} series in the file; the limit per call is {MAX_NAMED}. Pick some with source.name")
    dates = series_dates(doc)
    for k in named:
        d = dates.get(k) if isinstance(dates, dict) else dates
        why = irregular_dates(d) if isinstance(d, list) else None
        if why:
            raise ValueError(f"{rel}: the dates of {k!r} are not evenly spaced ({why}), so a step is not a fixed span of "
                             "time and a forecast of h steps has no date. Put the series on a regular grid first (a rate "
                             "that holds between decisions: carry each value forward to every month end), or download the "
                             "source's own regular series")
    return [(str(k), _clean(str(k), v)) for k, v in named.items()]


MIN_DATED = 12            # fewer dated points than this are not judged
OFF_STEP = 0.4            # a gap this far from the typical gap (as a share of it) is off the grid
OFF_SHARE = 0.2           # more than this share of gaps off the grid: the dates are irregular


def irregular_dates(dates: list) -> str | None:
    """Why a series' dates are not on a regular grid, or None.

    Motivation vs Logic
    Motivation (round 20261129-111603, AURATE): the planner saved the RBA's decision table (100 decision dates, 1990 to
    2026) as "97 month-end observations" and forecast 55 steps of it as 55 months; the band ran to 15.8 per cent. Earlier
    rounds used the monthly series, 435 months over the same years.
    Logic: from at least MIN_DATED ISO dates, the gaps in days; when more than OFF_SHARE of them differ from the median gap by
    more than OFF_STEP of it, the dates are irregular. A business-day calendar (median gap one day, no gap over five) is
    regular. Dates that do not parse are not judged here."""
    import datetime as _dt
    try:
        days = [_dt.date.fromisoformat(str(x)[:10]).toordinal() for x in dates]
    except (TypeError, ValueError):
        return None
    if len(days) < MIN_DATED:
        return None
    gaps = np.diff(np.asarray(days, dtype=float))
    if (gaps <= 0).any():
        return None
    med = float(np.median(gaps))
    if med <= 1.0 and gaps.max() <= 5:
        return None
    off = np.abs(gaps - med) > OFF_STEP * med
    if off.mean() <= OFF_SHARE:
        return None
    return (f"{int(off.sum())} of {len(gaps)} gaps differ from the typical {med:g} days by more than {OFF_STEP:.0%}; gaps run "
            f"from {gaps.min():g} to {gaps.max():g} days")


def source_covariates(args: dict) -> dict[str, Any]:
    """Named covariates stored with a series file (``covariates`` key written by ``prophet_lib.save_series``). Empty when
    there is no source or the file holds none; lengths are checked later against the horizon."""
    source = args.get("source")
    if not isinstance(source, dict) or not RUN_ID.match(str(source.get("run_id", ""))):
        return {}
    try:
        target = _out_file(source["run_id"], str(source.get("file", f"{OUT_DIR}/series.json")))
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    cov = doc.get("covariates") if isinstance(doc, dict) else None
    return cov if isinstance(cov, dict) else {}


def run_open_period(args: dict, name: str) -> dict | None:
    """What the saved series says about its last period when it was built from finer rows (prophet_lib.save_series)."""
    source = args.get("source")
    if not isinstance(source, dict) or not RUN_ID.match(str(source.get("run_id", ""))):
        return None
    try:
        target = _out_file(source["run_id"], str(source.get("file", f"{OUT_DIR}/series.json")))
        found = json.loads(target.read_text(encoding="utf-8")).get("open_period")
    except (OSError, ValueError, AttributeError):
        return None
    got = found.get(name) if isinstance(found, dict) else None
    return got if isinstance(got, dict) else None


def run_dates(args: dict, name: str) -> list[str] | None:
    """Dates saved next to a series, if any, for chart axes."""
    source = args.get("source")
    if not isinstance(source, dict) or not RUN_ID.match(str(source.get("run_id", ""))):
        return None
    try:
        target = _out_file(source["run_id"], str(source.get("file", f"{OUT_DIR}/series.json")))
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    d = series_dates(doc)
    if isinstance(d, dict):
        d = d.get(name)
    return d if isinstance(d, list) else None
