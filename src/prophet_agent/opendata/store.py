"""Download one open-data source into the dataset store, with its provenance and a preview.

Motivation vs Logic
Motivation: a forecast is only as good as the record of where its series came from. Each stored download must say which
source, URL, parameters, time and bytes it came from, and asking for the same download again should return the stored
copy, not fetch it a second time.
Logic: the parameters are checked first (sources.normalise), the bytes come from fetch.download, and the preview is parsed
before anything is written, so a body that is not a table is never stored. The store is searched by source key and a
digest of the canonical parameters, which makes a repeat call idempotent.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import time
from typing import Any

from prophet_agent.datasets import DatasetStore
from prophet_agent.opendata import containers, fetch, sources
from prophet_agent.opendata.csvlines import comment_flags, table_lines

PREVIEW_ROWS = 5


def params_digest(canonical: dict) -> str:
    """sha256 of the canonical parameters, the same whatever order or spelling the caller used for equal values."""
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _format_of(source_key: str, canonical: dict) -> str:
    source = sources.get(source_key)
    if canonical.get("format") in ("json", "csv"):
        return canonical["format"]
    if source.body_kind == "json":
        return "json"
    if source.body_kind == "text":
        return "text"
    return "csv"


def _is_column_block(value: Any) -> bool:
    if not isinstance(value, dict) or not value:
        return False
    if not all(isinstance(column, list) for column in value.values()):
        return False
    return len({len(column) for column in value.values()}) == 1


def _flatten_record(record: dict) -> dict:
    flat = {}
    for key, value in record.items():
        if isinstance(value, dict):
            flat[key] = value.get("id", value.get("value"))
        elif isinstance(value, (str, int, float)) or value is None:
            flat[key] = value
    return flat


def _is_match_list(value) -> bool:
    return (isinstance(value, list) and bool(value)
            and all(isinstance(m, dict) and isinstance(m.get("team1"), str) and isinstance(m.get("team2"), str) for m in value))


def _match_record(match: dict) -> dict:
    """One football.json match as a flat record. The score is {"ft": [h, a]} or a bare [h, a]; a fixture has none."""
    score = match.get("score")
    ft = score.get("ft") if isinstance(score, dict) else (score if isinstance(score, list) else None)
    played = isinstance(ft, list) and len(ft) == 2
    return {"date": match.get("date"), "round": match.get("round"), "team1": match["team1"], "team2": match["team2"],
            "home_goals": ft[0] if played else None, "away_goals": ft[1] if played else None}


def _json_table(text: str) -> tuple[list, int, list]:
    data = json.loads(text)
    # The World Bank indicator call returns [page metadata, list of observations].
    if (isinstance(data, list) and len(data) == 2 and isinstance(data[0], dict) and "page" in data[0]
            and isinstance(data[1], list)):
        data = [_flatten_record(record) for record in data[1] if isinstance(record, dict)]
    if isinstance(data, list) and data and all(isinstance(record, dict) for record in data):
        columns = list(dict.fromkeys(key for record in data for key in record))
        rows = [[record.get(column) for column in columns] for record in data]
        return columns, len(rows), rows[:PREVIEW_ROWS]
    if isinstance(data, dict) and _is_match_list(data.get("matches")):
        # openfootball football.json: one record per match, the full-time score split into two columns.
        records = [_match_record(match) for match in data["matches"]]
        columns = list(records[0])
        rows = [[record[column] for column in columns] for record in records]
        return columns, len(rows), rows[:PREVIEW_ROWS]
    if isinstance(data, dict):
        # Open-Meteo nests its table under "daily" or "hourly"; other blocks of equal-length lists are taken in order.
        blocks = sorted(((key, value) for key, value in data.items() if _is_column_block(value)),
                        key=lambda item: item[0] not in ("daily", "hourly"))
        block = blocks[0][1] if blocks else (data if _is_column_block(data) else None)
        if block is not None:
            columns = list(block)
            count = len(next(iter(block.values())))
            rows = [[block[column][i] for column in columns] for i in range(min(count, PREVIEW_ROWS))]
            return columns, count, rows
    raise ValueError("the JSON does not hold a table of equal-length columns or a list of records")


MIN_JSON_VALUES = 10          # fewer values than this is an error message or a status reply, not data
OUTLINE_LINES = 12


def nested_json(body: bytes) -> dict:
    """The preview of a JSON body that is not one flat table: where its records are, and an outline of the rest.

    Motivation (mission BTC, 2026-12-22): a file with every day of a fund's flows was refused seven times because the days sat
    under a key beside a description, and three researchers went without it. Sandbox code reads any JSON; what it needs is to be
    told the shape. Logic: the longest list of records is previewed and its place is given as the subscript to write in Python;
    the other lists and mappings are listed by place and size. A body with next to no values is refused with its text shown."""
    data = json.loads(body.decode("utf-8-sig"))
    outline, records, values = [], [], 0
    queue = [("", data)]
    while queue:
        place, node = queue.pop(0)
        children = node.items() if isinstance(node, dict) else enumerate(node)
        values += sum(1 for _, v in children if not isinstance(v, (dict, list)))
        if isinstance(node, list):
            if node and all(isinstance(r, dict) for r in node):
                records.append((place, node))
                values += sum(len(r) for r in node)
                outline.append(f"{place or 'top level'}: list of {len(node)} records")
                continue
            outline.append(f"{place or 'top level'}: list of {len(node)}")
            queue += [(f"{place}[{i}]", v) for i, v in enumerate(node[:3]) if isinstance(v, (dict, list))]
            values += sum(len(v) for v in node[3:] if isinstance(v, (dict, list)))
        else:
            outline.append(f"{place or 'top level'}: mapping of {len(node)}, keys {', '.join(map(str, list(node)[:6]))}"
                           + (" ..." if len(node) > 6 else ""))
            nested = [(f"{place}[{k!r}]", v) for k, v in node.items() if isinstance(v, (dict, list))]
            queue += nested[:25]
            values += sum(len(v) for _, v in nested[25:])
    if values < MIN_JSON_VALUES:
        raise ValueError(f"the JSON holds almost no data: {body.decode('utf-8-sig')[:200]}")
    out: dict = {"columns": [], "rows": [], "row_count": 0, "outline": outline[:OUTLINE_LINES]}
    if records:
        place, rows = max(records, key=lambda item: len(item[1]))
        columns = list(dict.fromkeys(k for r in rows for k in r))
        out.update(columns=columns, row_count=len(rows), records_at=f"json.load(open(path)){place}",
                   rows=[[r.get(c) for c in columns] for r in rows[:PREVIEW_ROWS]])
    return out


def _filled(row: list) -> list:
    return [cell for cell in row if str(cell).strip()]


def _table_start(rows: list) -> int:
    """The header row. A title block of single-cell rows is skipped. An Open-Meteo location block starts at latitude
    and the table then starts at the first time or date row."""
    start = 0
    while start < len(rows) and len(_filled(rows[start])) < 2:
        start += 1
    if start >= len(rows):
        raise ValueError("the CSV has no header row")
    if rows[start][0].strip().lower() == "latitude":
        headers = [index for index, row in enumerate(rows) if row and row[0].strip().lower() in ("time", "date")]
        if not headers:
            raise ValueError("no time or date header follows the location block")
        return headers[0]
    return start


def _csv_table(text: str) -> tuple[list, int, list]:
    if text.lstrip()[:1] in ("{", "["):
        # Without this, a JSON body parses as a one-column CSV and is stored as a table. Live, 2026-11-24: a request with
        # no format came back as JSON.
        raise ValueError("the body is JSON, not CSV")
    # A '#' line is a comment unless it is the header (csvlines). Open-Meteo prints a location block before its table,
    # marked by a 'latitude' first cell; the table then starts at the first row whose first cell is 'time' or 'date'.
    lines = table_lines(text)
    rows = [row for row in csv.reader(lines) if any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError("the CSV has no rows")
    start = _table_start(rows)
    columns = [cell.strip() for cell in rows[start]]
    if not any(columns):
        raise ValueError("the CSV header row is empty")
    data = rows[start + 1:]
    return columns, len(data), [list(row) for row in data[:PREVIEW_ROWS]]


def split_csv(text: str) -> tuple[str, str]:
    """Split a CSV text into (preamble, table). A title of single-cell rows, and an Open-Meteo 'latitude' block, stay in
    the preamble. The table starts at the header row. A text that already starts at the header is returned whole."""
    lines = text.splitlines(keepends=True)
    flags = comment_flags(text.splitlines())
    kept = []
    for index, line in enumerate(lines):
        if flags[index] or not line.strip():
            continue
        try:
            row = next(csv.reader([line]))
        except csv.Error:
            row = [line]
        kept.append((index, row))
    if not kept:
        return "", text
    start = _table_start([row for _, row in kept])
    cut = kept[start][0]
    if cut == 0:
        return "", text
    return "".join(lines[:cut]), "".join(lines[cut:])


def _numeric_cell(cell: str) -> bool:
    try:
        float(cell)
    except ValueError:
        return False
    return True


def _mostly_numeric(rows: list) -> bool:
    cells = [cell for row in rows for cell in row]
    if not cells:
        return False
    return sum(_numeric_cell(cell) for cell in cells) / len(cells) >= 0.7


def _whitespace_table(text: str) -> tuple[list, int, list, list]:
    """A plain-text table: '#' lines are comments, columns are split on whitespace.

    The NOAA daily CO2 file is this shape (text/plain, about 580,000 bytes). A comma reader sees each row as one
    field, so this parser is the one that counts its rows. A row whose width is not the common width is left out.
    Raises ValueError when the rows are not a numeric table."""
    candidates = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        cells = stripped.split()
        if len(cells) >= 2:
            candidates.append(cells)
    if not candidates:
        raise ValueError("the text has no data rows")
    width = max(set(len(row) for row in candidates), key=lambda n: sum(len(row) == n for row in candidates))
    if width < 2:
        raise ValueError("a table needs at least two columns")
    rows = [row for row in candidates if len(row) == width]
    if _mostly_numeric(rows[0]):
        columns = [f"column_{i + 1}" for i in range(width)]
        data = rows
    else:
        columns = [cell.strip() for cell in rows[0]]
        data = rows[1:]
    if not data or not _mostly_numeric(data):
        raise ValueError("the text is not a numeric table")
    return columns, len(data), [list(row) for row in data[:PREVIEW_ROWS]], list(data[-1])


def preview(body: bytes, fmt: str) -> dict:
    """columns, the first five rows and the total row count of a CSV, JSON or plain-text body.

    ``fmt`` is ``json``, ``csv`` or ``text``. Raises ValueError if it is not a table of that kind."""
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("the body is not UTF-8 text") from None
    label = {"json": "JSON", "text": "plain-text"}.get(fmt, "CSV")
    try:
        last = None
        if fmt == "json":
            columns, count, rows = _json_table(text)
        elif fmt == "text":
            columns, count, rows, last = _whitespace_table(text)
        else:
            columns, count, rows = _csv_table(text)
    except (json.JSONDecodeError, csv.Error, RecursionError) as exc:
        raise ValueError(f"the body does not parse as a {label} table ({type(exc).__name__})") from None
    out = {"columns": columns, "rows": rows, "row_count": count}
    if last:
        out["last_row"] = last
    return out


# Round 20261128-125459 (GOLD): a Pink Sheet stored days earlier, landed before the units row was joined to the names and
# with 64 columns kept, was reused, so the gold column could not be found and a fertiliser column ($/mt) was forecast as
# gold; it also ended in July 2026 while the live workbook runs to October. A stored download is reused only while it is
# younger than REUSE_S and was landed by the current LANDING_VERSION (raise it whenever a landing changes).
REUSE_S = float(os.environ.get("PROPHET_DATASET_REUSE_S", str(12 * 3600)))
LANDING_VERSION = 5


class NotRefreshable(ValueError):
    """A stored file with no source to fetch it from again (an upload, or a file from before provenance was kept)."""


def refresh_dataset(datasets: DatasetStore, dataset_id: str) -> dict:
    """Fetch a stored open-data file again from its source and parameters, as a new snapshot.

    The old file is not changed, so an answer that used it still shows the figures it used. The new file is returned with
    refreshed_from set to the old id. Raises KeyError for an unknown file and NotRefreshable for one with no source."""
    meta = datasets.get(dataset_id)
    provenance = meta.get("provenance") or {}
    source_key, params = provenance.get("source"), provenance.get("params")
    if not isinstance(source_key, str) or not source_key or not isinstance(params, dict):
        raise NotRefreshable("this file was uploaded, so Prophet has no address to fetch it from; upload a new copy")
    fresh = download_to_dataset(source_key, params, datasets, reuse=False)
    return dict(fresh, refreshed_from=dataset_id)


def _find_existing(datasets: DatasetStore, source_key: str, digest: str) -> dict | None:
    if not datasets.root.is_dir():
        return None
    now = time.time()
    matches = []
    for folder in datasets.root.iterdir():
        try:
            meta = datasets.get(folder.name)
        except KeyError:
            continue
        provenance = meta.get("provenance") or {}
        if provenance.get("source") == source_key and provenance.get("params_sha256") == digest \
                and provenance.get("landing") == LANDING_VERSION and now - float(meta.get("created") or 0) <= REUSE_S:
            matches.append(meta)
    return max(matches, key=lambda meta: meta["created"]) if matches else None


RBA_META = ("Title", "Description", "Frequency", "Type", "Units", "Source", "Publication date")
RBA_DATE_FORMATS = ("%d/%m/%Y", "%d-%b-%Y")


def _rba_day(cell: str) -> str | None:
    """An RBA date cell as ISO: DD/MM/YYYY and DD-Mon-YYYY as given, Mon-YYYY (monthly tables such as F13) as the month's
    last day, like the other monthly tables."""
    import calendar
    from datetime import date, datetime

    for fmt in RBA_DATE_FORMATS:
        try:
            return datetime.strptime(cell, fmt).date().isoformat()
        except ValueError:
            continue
    try:
        month = datetime.strptime(cell, "%b-%Y")
    except ValueError:
        return None
    return date(month.year, month.month, calendar.monthrange(month.year, month.month)[1]).isoformat()


def rba_csv(raw: bytes, series: str | None = None) -> tuple[bytes, dict]:
    """A Reserve Bank of Australia statistics table as a CSV of date (ISO) and one column per series ID, with each series'
    title, description, frequency, units, source and publication date kept in provenance.

    Motivation: round 21 (AURATE, 2026-11-27) forecast the cash rate from a DBnomics copy that ended in January 2024 while
    the RBA's own table F1.1 ran to October 2026. That table was listed as a source but never downloaded: its first line is a
    one-cell title and the series codes sit nine lines down, under rows of metadata.
    Logic: the rows before "Series ID" are metadata; the rows after it whose first cell is a date are observations (dates
    are DD/MM/YYYY, DD-Mon-YYYY or Mon-YYYY). Rows with no value at all are dropped. ``series`` keeps one series. Raises ValueError
    when the table has no Series ID row, no dated rows, or not the asked series."""
    import io

    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    rows = list(csv.reader(io.StringIO(text)))
    head = next((k for k, r in enumerate(rows) if r and r[0].strip() == "Series ID"), None)
    if head is None:
        raise ValueError("this RBA table has no Series ID row; check the table code on rba.gov.au/statistics/tables")
    ids = [c.strip() for c in rows[head][1:]]
    meta = {r[0].strip(): r[1:] for r in rows[:head] if r and r[0].strip() in RBA_META}
    keep = [k for k, i in enumerate(ids) if i]
    if series:
        if series not in ids:
            raise ValueError(f"this RBA table has no series {series!r}; its series are: {', '.join(i for i in ids if i)}")
        keep = [ids.index(series)]
    out = []
    last: dict[str, str] = {}
    for r in rows[head + 1:]:
        if not r or not r[0].strip():
            continue
        day = _rba_day(r[0].strip())
        if day is None:
            continue
        cells = [(r[k + 1].strip() if k + 1 < len(r) else "") for k in keep]
        if not any(cells):
            continue
        for k, cell in zip(keep, cells):
            if cell:
                last[ids[k]] = day
        out.append([day, *cells])
    if not out:
        raise ValueError("this RBA table has no dated observations")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["date", *[ids[k] for k in keep]])
    w.writerows(out)

    def field(name: str, k: int) -> str:
        values = meta.get(name) or []
        return values[k].strip()[:300] if k < len(values) else ""

    info = {ids[k]: {"title": field("Title", k), "description": field("Description", k), "frequency": field("Frequency", k),
                     "units": field("Units", k), "source": field("Source", k), "published": field("Publication date", k),
                     "last_date": last.get(ids[k], "")} for k in keep}
    return buf.getvalue().encode("utf-8"), {"rba": {"series": info}}


RBA_DAILY_TARGET = ("f1", "FIRMMCRTD")      # F1: the cash rate target, daily (business days)


def rba_months_from_daily(monthly: bytes, daily_raw: bytes, today: str) -> tuple[bytes, list[dict]]:
    """The F1.1 monthly cash rate target (a CSV of date and FIRMMCRT) with the months after its last one added from F1 daily.

    Motivation (round 20261129-150148, AURATE): on 29 November the monthly table ended at October (4.60) while the RBA had
    raised the target to 4.85 on 4 November; the forecast's first month was 4.68, below a rate already in force, and the
    market's own figures said 4.85. Measured on the RBA's tables (2022 to 2026, ten months with and without decisions): the
    F1.1 value is the mean of the daily target over the month's business days, rounded to two decimals, in every case.
    Logic: each month after the monthly table's last, up to the daily table's last date, gets that mean. A month the daily
    table covers in full is complete. The current month is added only when the target already changed in it: the Board
    meets eight times a year, never twice in a month, so the target in force is then known to the month's end, and it is
    carried over the remaining weekdays. Each added month is listed with how it was obtained. Unchanged when the daily table
    has no newer month."""
    import calendar
    import io
    from datetime import date, timedelta

    rows = list(csv.reader(io.StringIO(monthly.decode("utf-8"))))
    if len(rows) < 2 or rows[0][:2] != ["date", "FIRMMCRT"] or len(rows[0]) != 2:
        return monthly, []
    last_month = rows[-1][0][:7]
    daily_csv, _ = rba_csv(daily_raw, RBA_DAILY_TARGET[1])
    days = []
    for r in list(csv.reader(io.StringIO(daily_csv.decode("utf-8"))))[1:]:
        if len(r) >= 2 and r[1].strip():
            days.append((date.fromisoformat(r[0]), float(r[1])))
    if not days:
        return monthly, []
    days.sort()
    end_day = days[-1][0]
    added: list[dict] = []
    y, m = int(last_month[:4]), int(last_month[5:7])
    while True:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        first = date(y, m, 1)
        if first > end_day:
            break
        month_end = date(y, m, calendar.monthrange(y, m)[1])
        inside = [(d, v) for d, v in days if first <= d <= month_end]
        if not inside:
            break
        before = [v for d, v in days if d < first]
        complete = end_day >= month_end or date.fromisoformat(str(today)[:10]) > month_end
        changed = (bool(before) and any(v != before[-1] for _, v in inside)) or len({v for _, v in inside}) > 1
        info = {"date": month_end.isoformat(), "business_days_read": len(inside), "last_daily": inside[-1][0].isoformat()}
        values = [v for _, v in inside]
        if not complete:
            if not changed:
                break
            carried, d = 0, inside[-1][0] + timedelta(days=1)
            while d <= month_end:
                if d.weekday() < 5:
                    values.append(inside[-1][1])
                    carried += 1
                d += timedelta(days=1)
            info["weekdays_carried"] = carried
            info["how"] = (f"mean of the daily target (F1, {RBA_DAILY_TARGET[1]}) over {len(inside)} business days to "
                           f"{inside[-1][0].isoformat()}, with the target in force ({inside[-1][1]}) carried over the "
                           f"{carried} weekdays left in the month: the target changed this month, and the Board does not "
                           "meet twice in a month")
        else:
            info["how"] = f"mean of the daily target (F1, {RBA_DAILY_TARGET[1]}) over the month's {len(inside)} business days"
        value = round(sum(values) / len(values) + 1e-9, 2)
        info["value"] = value
        rows.append([month_end.isoformat(), f"{value:.2f}"])
        added.append(info)
        if not complete:
            break
    if not added:
        return monthly, []
    # Round 20261129-185831 (AURATE): the answer called November's mean (4.83, three days at 4.60 before the rise to 4.85
    # on 4 November) "the cash rate target" and the evaluator refused it for the RBA's 4.85. The month's figure is a mean;
    # the target in force, and the day it took effect, are stated beside it.
    in_force = days[-1][1]
    since = days[-1][0]
    for d, v in reversed(days):
        if v != in_force:
            break
        since = d
    added[-1]["target_in_force"] = {"value": in_force, "since": since.isoformat(), "as_of": days[-1][0].isoformat()}
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode("utf-8"), added


def dbnomics_csv(raw: bytes) -> tuple[bytes, dict]:
    """A DBnomics series document as a CSV of period, period_start_day and value, with what the mirror says about itself
    (series name, frequency, when it indexed the provider). Raises ValueError when the document holds no series."""
    data = json.loads(raw.decode("utf-8"))
    docs = ((data.get("series") or {}).get("docs") or []) if isinstance(data, dict) else []
    if not docs or not isinstance(docs[0], dict):
        message = data.get("message") if isinstance(data, dict) else None
        raise ValueError(f"DBnomics returned no series{': ' + str(message)[:200] if message else ''}; find the exact "
                         "provider, dataset and series codes with search_open_data")
    doc = docs[0]
    periods, values = doc.get("period") or [], doc.get("value") or []
    starts = doc.get("period_start_day") or [""] * len(periods)
    if not periods or len(periods) != len(values):
        raise ValueError("DBnomics returned a series without matching periods and values")
    lines = ["period,period_start_day,value"]
    for period, start, value in zip(periods, starts, values):
        cell = "" if value in (None, "NA") else str(value)
        lines.append(f"{period},{start},{cell}")
    info = {"series_name": str(doc.get("series_name", ""))[:300], "frequency": doc.get("@frequency"),
            "mirror_indexed_at": doc.get("indexed_at"), "last_period": periods[-1]}
    return ("\n".join(lines) + "\n").encode("utf-8"), {"dbnomics": info}


def _with_daily_months(table_bytes: bytes, provenance: dict) -> tuple[bytes, dict]:
    """F1.1 with the months F1 daily already settles (rba_months_from_daily), and how they were obtained in provenance. A
    daily table that cannot be read leaves the monthly table as published, and says so."""
    from datetime import date
    url = sources.build_url("rba_cash_rate", {"table": RBA_DAILY_TARGET[0]})
    try:
        daily = fetch.download(url)["bytes"]
        body, added = rba_months_from_daily(table_bytes, daily, date.today().isoformat())
    except Exception as exc:                    # the monthly table stands on its own
        return table_bytes, {**provenance, "daily_months": {"url": url, "error": str(exc)[:200], "added": []}}
    if not added:
        return table_bytes, provenance
    info = (provenance.get("rba") or {}).get("series", {}).get("FIRMMCRT")
    if isinstance(info, dict):
        info["last_date"] = added[-1]["date"]
    return body, {**provenance, "daily_months": {"url": url, "added": added}}


NAMING_PARAMS = ("country", "id", "column", "series", "series_id", "SeriesCodes", "indicator", "dataflow", "flow", "key", "uri")


def _file_stem(source_key: str, params: dict) -> str:
    """fred_CPIAUCSL, not fred_7: a mission's files say which series they hold. The gold mission of 2026-12-22 held fred.csv to
    fred_9.csv and its researchers could not tell them apart."""
    parts = [str(params[name]) for name in NAMING_PARAMS if params.get(name)]
    said = re.sub(r"[^A-Za-z0-9]+", "-", "_".join(parts)).strip("-")
    return f"{source_key}_{said[:48].rstrip('-')}" if said else source_key


def named_codes(raw: bytes) -> tuple[bytes, dict]:
    """An SDMX "CSV with labels" table with a <CODE>_NAME column beside each coded column, and the names that hold for every row.

    Motivation: HOUSING (2026-12-22). The ABS search named series 4 "Median Price of Attached Dwelling Transfers"; the
    download held a bare 4, a later step called it "detached", and the answer gave the price of units as the price of houses.
    Logic: the labelled format is STRUCTURE, STRUCTURE_ID, STRUCTURE_NAME, ACTION and then each code followed by its label. The
    code columns keep the names and values of the plain format, so whatever reads that format reads this one. A label that is
    empty on every row (the period, the value) gets no column. Raises ValueError when the table is not in that form."""
    import io

    rows = [r for r in csv.reader(io.StringIO(raw.decode("utf-8-sig"))) if r]
    if len(rows) < 2 or rows[0][:4] != ["STRUCTURE", "STRUCTURE_ID", "STRUCTURE_NAME", "ACTION"] or len(rows[0]) % 2:
        raise ValueError("not an SDMX table with labels")
    head, body = rows[0], [r for r in rows[1:] if len(r) == len(rows[0])]
    codes = range(4, len(head), 2)
    named = [k for k in codes if any(r[k + 1].strip() for r in body)]
    out = io.StringIO()
    write = csv.writer(out, lineterminator="\n")
    write.writerow(["DATAFLOW", *(c for k in codes for c in ([head[k], f"{head[k]}_NAME"] if k in named else [head[k]]))])
    for r in body:
        write.writerow([r[1], *(c for k in codes for c in (r[k:k + 2] if k in named else r[k:k + 1]))])
    same = {head[k]: body[0][k + 1] for k in named if len({r[k + 1] for r in body}) == 1 and body[0][k + 1].strip()}
    return out.getvalue().encode("utf-8"), {"names": {"DATAFLOW": body[0][2], **same}}


def _download(source: "sources.Source", url: str) -> tuple[dict, bytes, dict]:
    """The download, its table and what the names add. The format with names is tried first; the plain one still serves a
    table that is too large with them, or a server that refuses the format."""
    if source.named_format:
        plain = "format=" + dict(source.fixed_query)["format"]
        try:
            got = fetch.download(url.replace(plain, "format=" + source.named_format, 1))
            return got, *named_codes(got["bytes"])
        except ValueError:          # a DownloadError is one
            pass
    got = fetch.download(url)
    return got, got["bytes"], {}


def download_to_dataset(source_key: str, params: dict, datasets: DatasetStore, *, name: str | None = None,
                        reuse: bool = True) -> dict:
    """Download one source and store it with its provenance. Returns the stored meta plus a 'preview' of columns, the
    first five rows and row_count. If the same source and parameters are already stored, returns that dataset without
    downloading again, unless reuse is False (a refresh)."""
    url = sources.build_url(source_key, params)          # validates every parameter first
    canonical = sources.normalise(source_key, params)
    digest = params_digest(canonical)
    source = sources.get(source_key)
    fmt = _format_of(source_key, canonical)
    existing = _find_existing(datasets, source_key, digest) if reuse else None
    if existing is not None:
        body = datasets.path(existing["id"]).read_bytes()
        return dict(existing, preview=preview(body, fmt))
    fetched, table_bytes, extra_provenance = _download(source, url)
    downloaded = fetched["bytes"]
    if source.body_kind in ("zip", "xlsx"):
        table_bytes = containers.to_csv(downloaded, source.body_kind, canonical.get("series_id"))
        if canonical.get("column"):
            table_bytes = containers.select_column(table_bytes, canonical["column"])
        fmt = "csv"
    elif source.body_kind == "dbnomics":
        table_bytes, extra_provenance = dbnomics_csv(downloaded)
        fmt = "csv"
    elif source.body_kind == "rba":
        table_bytes, extra_provenance = rba_csv(downloaded, canonical.get("series"))
        fmt = "csv"
        if source_key == "rba_cash_rate" and canonical.get("table", "f1.1") == "f1.1" and canonical.get("series") == "FIRMMCRT":
            table_bytes, extra_provenance = _with_daily_months(table_bytes, extra_provenance)
    table = preview(table_bytes, fmt)     # nothing is stored unless the body parses as the table it claims to be
    # The stored file is the table alone, so a reader of the file sees the header first. The location block that came
    # before it is kept as text in provenance, and the hash of the raw download is kept too.
    preamble, body = "", table_bytes
    if fmt == "csv":
        preamble, table_text = split_csv(table_bytes.decode("utf-8-sig"))
        body = table_text.encode("utf-8")
    provenance = {
        "source": source_key,
        "url": url,
        "params": canonical,
        "params_sha256": digest,
        "retrieved_at": fetched["retrieved_at"],
        "final_url": fetched["final_url"],
        "content_type": fetched["content_type"],
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "raw_sha256": hashlib.sha256(downloaded).hexdigest(),
        "raw_bytes": len(downloaded),
        "preamble": preamble,
        "licence_key": sources.get(source_key).licence_key,
        "landing": LANDING_VERSION,
        **extra_provenance,
    }
    suffix = {"json": "json", "csv": "csv", "text": "txt"}[fmt]
    meta = datasets.add(name or f"{_file_stem(source_key, canonical)}.{suffix}", body, provenance=provenance)
    return dict(meta, preview=table)
