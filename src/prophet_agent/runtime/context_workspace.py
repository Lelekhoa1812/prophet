"""Durable Markdown workspace with bounded reads, optimistic replay-safe edits, history, search and spaces.

Motivation vs Logic
Motivation (Mission 16, FEAT 3, audit 2026-12-06): files lived only for one mission, so nothing an agent wrote reached the next
notebook turn or session; edits were exact-replace only, search was substring only, and there was no delete, move, history,
folder convention or prompt-level index, so after compaction an agent did not know which files existed. Claude Code (auto memory:
an index file plus topic files, Edit with unique-match rules), Codex (apply_patch with exact, trailing-space, trimmed and
punctuation-normalised passes) and OpenCode (edit with normalised fallbacks and a closest-lines hint) set the bar.
Logic: rows are keyed by a *space* (column ``mission_id``): the mission id for mission files, ``nb:<notebook id>`` for a
notebook's knowledge that later turns reuse, and ``project`` for knowledge every session reuses. Writes are fenced by the
mission that makes them, not by the space key. Every replaced or deleted version is archived (last ``HISTORY_KEEP``), patches try
exact then normalised line matches, grep takes literal or regex patterns with path globs and context lines, and ``manifest``
renders a bounded index (``MEMORY.md`` head plus file list) that the planner sees on every turn, so it survives compaction.
"""
from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any


class StaleVersion(RuntimeError):
    """A file changed since the caller read its base version."""


PROJECT_SPACE = "project"
HISTORY_KEEP = 20
GREP_SECONDS = 2.0        # wall-clock budget for one grep over a space
GREP_LINE_CHARS = 1000    # characters of a line a regular expression is run over
_NESTED = re.compile(r"\([^()]*[+*][^()]*\)\s*[+*{]")      # (a+)+, (x*)*, (a|b+){2,}: catastrophic backtracking shapes


def _strict_bool(v: Any, name: str) -> bool:
    if type(v) is not bool:
        raise ValueError(f"{name} must be true or false, not {v!r}")
    return v


def _line_matcher(pattern: str, regex: bool, case_sensitive: bool):
    """A line test for grep. A regular expression comes from an agent, so it must not hang the runtime (Mission 17 review:
    ``(a+)+b`` over a long line ran for minutes). With the ``regex`` module each search has a timeout and the whole grep a
    deadline; without it, nested-quantifier shapes are refused. A literal pattern is plain, case-folded containment."""
    if not regex:
        needle=pattern if case_sensitive else pattern.casefold()
        return (lambda line,_d: needle in line) if case_sensitive else (lambda line,_d: needle in line.casefold())
    try:
        import regex as rx_mod  # type: ignore[import-untyped]
    except ImportError:
        rx_mod=None
    if rx_mod is None and _NESTED.search(pattern):
        raise ValueError("pattern nests repeats (such as (a+)+), which can run without end; write it without the nesting")
    mod=rx_mod or re
    try:
        rx=mod.compile(pattern,0 if case_sensitive else mod.IGNORECASE)
    except Exception as exc:  # noqa: BLE001 - re.error and regex.error differ
        raise ValueError(f"pattern is not a valid regular expression: {exc}") from None

    def search(line: str, deadline: float) -> bool:
        left=deadline-time.monotonic()
        if left<=0:raise ValueError(f"the regular expression took longer than {GREP_SECONDS:g} s; make it more specific")
        if rx_mod is None:
            return rx.search(line) is not None
        try:
            return rx.search(line,timeout=min(left,0.5)) is not None
        except TimeoutError:
            raise ValueError("the regular expression backtracks without end on this text; make it more specific") from None
    return search
INDEX_FILE = "MEMORY.md"

# Folder conventions and starting templates for the kinds of document agents keep. A doc_type puts the file in its folder and,
# when no content is given, starts it from the template; the folders are conventions, not limits.
DOC_TYPES: dict[str, tuple[str, str]] = {
    "research": ("research/", "# {title}\n\n## Question\n\n## Sources read\n- S-id, site, date: what it says\n\n## Findings\n\n"
                              "## Open questions\n"),
    "finding": ("findings/", "# {title}\n\n## Finding\n\n## Evidence\n- tool, step or source id, and the value it printed\n\n"
                             "## Confidence and limits\n"),
    "decision": ("decisions/", "# {title}\n\nStatus: proposed\nDate: \n\n## Context\n\n## Options considered\n\n## Decision\n\n"
                               "## Consequences\n\n## Evidence\n"),
    "plan": ("plans/", "# {title}\n\n## Goal\n\n## Done when\n- [ ] \n\n## Steps\n1. \n\n## Risks\n"),
    "mission": ("missions/", "# {title}\n\n## Objective\n\n## Why\n\n## Scope\nIn: \nOut: \n\n## Done when\n- [ ] \n\n"
                             "## Status log\n"),
    "learning": ("learnings/", "# {title}\n\n## What happened\n\n## What we learned\n\n## Apply next time\n"),
    "runbook": ("runbook/", "# {title}\n\n## Commands and tool calls that work\n- \n\n## Files to read first\n- \n\n"
                            "## Pitfalls\n"),
}


def space_key(kind: str, mission_id: str, notebook_id: str | None = None) -> str:
    """The storage key for a space: ``mission`` (this mission only), ``notebook`` (later turns of the same notebook) or
    ``project`` (every session)."""
    if kind == "mission":
        return mission_id
    if kind == "notebook":
        if not notebook_id:
            raise ValueError("this mission has no notebook; use space mission or project")
        return f"nb:{notebook_id}"
    if kind == "project":
        return PROJECT_SPACE
    raise ValueError("space must be mission, notebook or project")


def purge_space(c: sqlite3.Connection, key: str) -> None:
    """Delete every workspace row of one space. The caller holds the transaction (notebook delete, mission purge)."""
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in ("context_files_fts", "context_files_trigram", "context_files", "context_mutations", "context_file_versions"):
        if table in tables:
            c.execute(f"DELETE FROM {table} WHERE mission_id=?", (key,))


_PUNCT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                        "\u2212": "-", "\u00a0": " ", "\u2026": "..."})
# Line comparisons tried in order when old text has no exact match: Codex apply_patch and OpenCode edit use the same ladder.
_PASSES = (("trailing whitespace", lambda x: x.rstrip()), ("surrounding whitespace", lambda x: x.strip()),
           ("punctuation and whitespace", lambda x: " ".join(x.translate(_PUNCT).split())))


class ContextWorkspace:
    MAX_READ_LINES = 200
    MAX_READ_CHARS = 20_000
    MAX_METADATA_CHARS = 500
    MAX_RESULT_CHARS = 20_000

    def __init__(self, path: str | Path | Any):
        self.store = None
        self.bound_owner = None
        if hasattr(path, "conn") and hasattr(path, "lock"):
            self.store = path
            self.bound_owner = getattr(path, "_owner", None)
            self.db = getattr(path, "_store", path)
            self.conn, self.lock, self.path = self.db.conn, self.db.lock, self.db.path
        else:
            self.path = Path(path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS context_files (
                    mission_id TEXT NOT NULL, scope TEXT NOT NULL, path TEXT NOT NULL,
                    description TEXT NOT NULL, purpose TEXT NOT NULL, content TEXT NOT NULL,
                    version INTEGER NOT NULL, sha256 TEXT NOT NULL, updated REAL NOT NULL,
                    PRIMARY KEY(mission_id, scope, path));
                CREATE TABLE IF NOT EXISTS context_mutations (
                    mission_id TEXT NOT NULL, mutation_key TEXT NOT NULL, args_hash TEXT NOT NULL,
                    result_json TEXT NOT NULL, created REAL NOT NULL,
                    PRIMARY KEY(mission_id, mutation_key));
                CREATE TABLE IF NOT EXISTS context_workspace_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS context_file_versions (
                    mission_id TEXT NOT NULL, scope TEXT NOT NULL, path TEXT NOT NULL, version INTEGER NOT NULL,
                    description TEXT NOT NULL, purpose TEXT NOT NULL, content TEXT NOT NULL, sha256 TEXT NOT NULL,
                    updated REAL NOT NULL, retired REAL NOT NULL, reason TEXT NOT NULL,
                    PRIMARY KEY(mission_id, scope, path, version));
            """)
            self.conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS context_files_fts USING fts5(mission_id UNINDEXED, scope UNINDEXED, path UNINDEXED, content)")
            self.trigram_available = True
            try:
                self.conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS context_files_trigram USING fts5(mission_id UNINDEXED, scope UNINDEXED, path UNINDEXED, content, tokenize='trigram')")
            except sqlite3.OperationalError:
                self.trigram_available = False
            if self.trigram_available:
                marker = self.conn.execute("SELECT value FROM context_workspace_meta WHERE key='trigram_index'").fetchone()
                if marker is None or marker[0] != "1":
                    self.conn.execute("DELETE FROM context_files_trigram")
                    rows = self.conn.execute("SELECT rowid,mission_id,scope,path,content FROM context_files").fetchall()
                    self.conn.executemany("INSERT INTO context_files_trigram(rowid,mission_id,scope,path,content) VALUES(?,?,?,?,?)",
                        [(r["rowid"],r["mission_id"],r["scope"],r["path"],r["content"].casefold()) for r in rows])
                    self.conn.execute("INSERT OR REPLACE INTO context_workspace_meta VALUES('trigram_index','1')")

    @contextmanager
    def _transaction(self, mission_id: str, fence: str | None = None):
        """One write transaction on the space ``mission_id``, fenced by the mission that makes the write (``fence``, defaulting
        to the space key for mission files)."""
        with self.lock:
            previous = None
            if self.store is not None and self.bound_owner is not None:
                previous = self.db._caller
                self.db._caller = self.bound_owner
            began = False
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                began = True
                if self.store is not None:
                    self.db._fence(self.conn, fence or mission_id)
                yield
                self.conn.execute("COMMIT")
                began = False
            except BaseException:
                if began and self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                raise
            finally:
                if self.store is not None and self.bound_owner is not None:
                    self.db._caller = previous

    def close(self) -> None:
        if self.store is None:
            with self.lock: self.conn.close()

    @staticmethod
    def normalize_path(value: str) -> str:
        if not isinstance(value, str) or not value.strip() or "\\" in value or "\x00" in value:
            raise ValueError("path must be a relative Markdown path")
        p = PurePosixPath(value.strip())
        normalized = str(p)
        if p.is_absolute() or any(part in (".", "..") for part in p.parts) or not p.parts:
            raise ValueError("path must be normalized and cannot traverse folders")
        if not normalized.lower().endswith(".md"):
            raise ValueError("workspace files must use the .md extension")
        if normalized != value.strip() or len(normalized) > 240:
            raise ValueError("path must be normalized and at most 240 characters")
        return normalized

    @staticmethod
    def _digest(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @staticmethod
    def _args_hash(value: Any) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

    def list_files(self, mission_id: str, scope: str | None = None, query: str = "", limit: int = 100, cursor: str | None = None) -> dict:
        if type(limit) is not int or not 1 <= limit <= 100: raise ValueError("limit must be 1..100")
        if not isinstance(query, str): raise ValueError("query must be text")
        if cursor is not None and (not isinstance(cursor, str) or len(cursor) > 300): raise ValueError("cursor is invalid")
        sql = "SELECT scope,path,description,purpose,version,sha256,updated,length(content) AS chars FROM context_files WHERE mission_id=?"
        args: list[Any] = [mission_id]
        if scope is not None: sql += " AND scope=?"; args.append(scope)
        if query:
            sql += " AND (instr(lower(path),lower(?))>0 OR instr(lower(description),lower(?))>0 OR instr(lower(purpose),lower(?))>0)"
            args.extend([query, query, query])
        if cursor is not None:
            sql += " AND (scope || '/' || path) > ?"; args.append(cursor)
        sql += " ORDER BY scope,path LIMIT ?"; args.append(limit + 1)
        with self.lock: rows = self.conn.execute(sql, args).fetchall()
        more = len(rows) > limit
        rows=rows[:limit]
        files=[]; used=32
        for row in rows:
            item=dict(row)
            item["description"] = item["description"][:self.MAX_METADATA_CHARS]
            item["purpose"] = item["purpose"][:self.MAX_METADATA_CHARS]
            cost=len(json.dumps(item,ensure_ascii=False,separators=(",",":")))+1
            if files and used+cost>self.MAX_RESULT_CHARS:
                more=True
                break
            files.append(item); used+=cost
        cursor_out=(files[-1]["scope"]+"/"+files[-1]["path"] if more and files else None)
        return {"files":files,"next_cursor":cursor_out}

    def read(self, mission_id: str, path: str, scope: str = "main", start_line: int = 1,
             end_line: int | None = None, start_char: int = 0) -> dict:
        path=self.normalize_path(path)
        if (not isinstance(start_line,int) or start_line<1 or (end_line is not None and (not isinstance(end_line,int) or end_line<start_line))
                or not isinstance(start_char,int) or start_char<0):
            raise ValueError("line range and character offset must be positive inclusive positions")
        if end_line is not None and end_line-start_line+1 > self.MAX_READ_LINES: raise ValueError("read ranges are limited to 200 lines")
        with self.lock: row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
        if row is None: raise ValueError(f"no workspace file {path!r} in scope {scope!r}")
        lines=row["content"].splitlines(keepends=True)
        stop=min(end_line or start_line+self.MAX_READ_LINES-1,len(lines))
        selected=lines[start_line-1:stop]
        first=selected[0][start_char:] if selected and start_char else (selected[0] if selected else "")
        chunk=first+"".join(selected[1:])
        truncated=len(chunk)>self.MAX_READ_CHARS
        chunk=chunk[:self.MAX_READ_CHARS]
        # Return a precise cursor for continuation, including when a single line is longer than the result cap.
        consumed_lines=chunk.count("\n")
        next_line=start_line+consumed_lines
        next_char=0
        if truncated:
            if "\n" not in chunk:
                next_line=start_line; next_char=start_char+len(chunk)
            else:
                last_nl=chunk.rfind("\n")
                if last_nl < len(chunk)-1:
                    next_line=start_line+chunk.count("\n"); next_char=len(chunk)-last_nl-1
        end_report=start_line+chunk.count("\n")-(1 if chunk.endswith("\n") else 0)
        return {"scope":scope,"path":path,"description":row["description"],"purpose":row["purpose"],"version":row["version"],"sha256":row["sha256"],
                "start_line":start_line,"end_line":min(max(start_line,end_report),len(lines)),"total_lines":len(lines),"truncated":truncated or stop<len(lines),
                "next_line":next_line,"next_char":next_char,"content":chunk}

    def search(self, mission_id: str, query: str, scope: str | None = None, limit: int = 30, context_chars: int = 180) -> list[dict]:
        if not isinstance(query,str) or not query.strip(): raise ValueError("query must be non-empty text")
        if not isinstance(limit,int) or not 1<=limit<=100 or not isinstance(context_chars,int) or not 0<=context_chars<=1000: raise ValueError("limit must be 1..100 and context_chars 0..1000")
        where=["mission_id=?"]; args: list[Any]=[mission_id]
        if scope is not None: where.append("scope=?"); args.append(scope)
        query=query.casefold()
        # FTS5 trigram candidates preserve literal substring behavior, unlike token-prefix search.
        if self.trigram_available and len(query) >= 3:
            sql="SELECT f.scope,f.path,f.content,f.version FROM context_files f JOIN (SELECT rowid FROM context_files_trigram WHERE context_files_trigram MATCH ?) i ON i.rowid=f.rowid WHERE "+" AND ".join("f."+x for x in where)+" ORDER BY f.scope,f.path"
            args=['"'+query.replace('"','""')+'"']+args
        else:
            # Trigram indexes cannot represent one/two-character needles; scan only for this short-query case.
            sql="SELECT scope,path,content,version FROM context_files WHERE "+" AND ".join(where)+" ORDER BY scope,path"
        with self.lock: rows=self.conn.execute(sql,args).fetchall()
        hits=[]; used=32
        for row in rows:
            for n,line in enumerate(row["content"].splitlines(),1):
                folded=line.casefold()
                at=folded.find(query)
                if at>=0:
                    if len(folded)!=len(line):
                        at=0      # folding changed the length (ß -> ss), so the offset does not map back; show the line start
                    left=max(0,at-context_chars//2); right=min(len(line),at+len(query)+context_chars//2)
                    hit={"scope":row["scope"],"path":row["path"],"line":n,"version":row["version"],"text":line[left:right]}
                    cost=len(json.dumps(hit,ensure_ascii=False,separators=(",",":")))+1
                    if hits and used+cost>self.MAX_RESULT_CHARS:return hits
                    hits.append(hit); used+=cost
                    if len(hits)>=limit:return hits
        return hits

    def _receipt(self, mission_id: str, key: str | None, args: Any):
        if key is None: return False
        row=self.conn.execute("SELECT args_hash,result_json FROM context_mutations WHERE mission_id=? AND mutation_key=?",(mission_id,key)).fetchone()
        if row:
            if row["args_hash"] != self._args_hash(args): raise ValueError("idempotency key was already used for a different context mutation")
            return json.loads(row["result_json"])
        return False

    def _save_receipt(self, mission_id: str, key: str | None, args: Any, result: dict):
        if key is not None:self.conn.execute("INSERT INTO context_mutations VALUES(?,?,?,?,?)",(mission_id,key,self._args_hash(args),json.dumps(result,sort_keys=True),time.time()))

    def write(self, mission_id: str, scope: str, path: str, content: str, description: str, purpose: str,
              expected_version: int | None = None, expected_hash: str | None = None, mutation_key: str | None = None,
              fence: str | None = None, doc_type: str | None = None) -> dict:
        path=self.normalize_path(path)
        if doc_type is not None:
            if doc_type not in DOC_TYPES:raise ValueError(f"doc_type must be one of {', '.join(DOC_TYPES)}")
            folder, template = DOC_TYPES[doc_type]
            if not path.startswith(folder):raise ValueError(f"a {doc_type} file belongs under {folder} (for example {folder}{PurePosixPath(path).name})")
            if content is None or (isinstance(content,str) and not content.strip()):
                content = template.format(title=PurePosixPath(path).stem.replace("-"," ").replace("_"," ").strip().capitalize() or doc_type.capitalize())
        if not isinstance(content,str):raise ValueError("content must be text")
        if (not isinstance(description,str) or not description.strip() or not isinstance(purpose,str) or not purpose.strip()
                or len(description.strip()) > self.MAX_METADATA_CHARS or len(purpose.strip()) > self.MAX_METADATA_CHARS):
            raise ValueError(f"description and purpose are required and at most {self.MAX_METADATA_CHARS} characters each")
        args={"action":"write","scope":scope,"path":path,"content":content,"description":description,"purpose":purpose,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id, fence):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            result=self._update_locked(mission_id,scope,path,content,description.strip(),purpose.strip(),expected_version,expected_hash)
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def append(self, mission_id: str, scope: str, path: str, text: str, expected_version: int,
               expected_hash: str | None = None, mutation_key: str | None = None, fence: str | None = None) -> dict:
        path=self.normalize_path(path)
        if not isinstance(text,str) or not text:raise ValueError("text must be non-empty")
        args={"action":"append","scope":scope,"path":path,"text":text,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id, fence):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
            if row is None:raise ValueError(f"no workspace file {path!r} in scope {scope!r}")
            self._check_base(row,expected_version,expected_hash)
            result=self._put(row,row["content"]+text,row["description"],row["purpose"],"append")
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def patch(self, mission_id: str, scope: str, path: str, edits: list[dict], expected_version: int,
              expected_hash: str | None = None, mutation_key: str | None = None, fence: str | None = None) -> dict:
        """Apply text edits atomically. Each edit is ``{old, new}`` with optional ``replace_all``. ``old`` must match once: exactly,
        or else as whole lines under one normalisation pass (trailing whitespace, surrounding whitespace, punctuation). A miss
        names the closest lines so the caller can re-read and retry; nothing is written unless every edit applies."""
        path=self.normalize_path(path)
        if not isinstance(edits,list) or not edits:raise ValueError("edits must be a non-empty list")
        args={"action":"patch","scope":scope,"path":path,"edits":edits,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id, fence):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
            if row is None:raise ValueError(f"no workspace file {path!r} in scope {scope!r}")
            self._check_base(row,expected_version,expected_hash)
            updated=row["content"]; applied=[]
            for n,edit in enumerate(edits,1):
                if (not isinstance(edit,dict) or not {"old","new"} <= set(edit) or set(edit)-{"old","new","replace_all"}
                        or not isinstance(edit["old"],str) or not edit["old"] or not isinstance(edit["new"],str)
                        or not isinstance(edit.get("replace_all",False),bool)):
                    raise ValueError("each edit must contain non-empty old text, new text and optional replace_all true/false")
                updated, how = self._apply_edit(updated, edit["old"], edit["new"], _strict_bool(edit.get("replace_all", False), "replace_all"), n)
                applied.append(how)
            result=self._put(row,updated,row["description"],row["purpose"],"patch")
            result["matched"]=applied
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    @staticmethod
    def _apply_edit(text: str, old: str, new: str, replace_all: bool, n: int) -> tuple[str, str]:
        count = text.count(old)
        if replace_all:
            if count == 0:
                raise ValueError(f"edit {n}: old text not found; replace_all needs an exact match")
            return text.replace(old, new), f"exact x{count}"
        if count == 1:
            return text.replace(old, new, 1), "exact"
        if count > 1:
            raise ValueError(f"edit {n}: old text must match exactly once but matches {count} places; add surrounding lines to make it unique, or set replace_all")
        lines = text.splitlines(keepends=True)
        want = old.splitlines()
        if want:
            for label, norm in _PASSES:
                target = [norm(w) for w in want]
                hits = [i for i in range(len(lines) - len(want) + 1)
                        if [norm(x.rstrip("\r\n")) for x in lines[i:i + len(want)]] == target]
                if len(hits) == 1:
                    i = hits[0]
                    tail = "\n" if lines[i + len(want) - 1].endswith("\n") and not new.endswith("\n") else ""
                    return "".join(lines[:i]) + new + tail + "".join(lines[i + len(want):]), f"lines ignoring {label}"
                if len(hits) > 1:
                    raise ValueError(f"edit {n}: old text matches {len(hits)} places when ignoring {label}; add surrounding lines")
        first = next((w for w in want if w.strip()), old)
        close = difflib.get_close_matches(first.strip(), [x.strip() for x in lines if x.strip()], n=3, cutoff=0.5)
        hint = ("; closest lines: " + " | ".join(repr(c[:120]) for c in close)) if close else ""
        raise ValueError(f"edit {n}: old text not found; read the file again and copy the lines exactly{hint}")

    def delete(self, mission_id: str, scope: str, path: str, expected_version: int, expected_hash: str | None = None,
               mutation_key: str | None = None, fence: str | None = None) -> dict:
        """Remove a file. Its last version stays in history (``history``/``revert`` can bring it back)."""
        path=self.normalize_path(path)
        args={"action":"delete","scope":scope,"path":path,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id, fence):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
            if row is None:raise ValueError(f"no workspace file {path!r} in scope {scope!r}")
            self._check_base(row,expected_version,expected_hash)
            self._archive(row,"delete")
            self._unindex(row["rowid"])
            self.conn.execute("DELETE FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path))
            result={"scope":scope,"path":path,"deleted_version":row["version"]}
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def move(self, mission_id: str, scope: str, path: str, new_path: str, expected_version: int,
             expected_hash: str | None = None, mutation_key: str | None = None, fence: str | None = None) -> dict:
        """Rename a file within its scope. The target must not exist; content and version carry over (version + 1)."""
        path=self.normalize_path(path); new_path=self.normalize_path(new_path)
        if new_path==path:raise ValueError("new_path is the same as path")
        args={"action":"move","scope":scope,"path":path,"new_path":new_path,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id, fence):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
            if row is None:raise ValueError(f"no workspace file {path!r} in scope {scope!r}")
            self._check_base(row,expected_version,expected_hash)
            if self.conn.execute("SELECT 1 FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,new_path)).fetchone():
                raise ValueError(f"{new_path!r} already exists in scope {scope!r}; delete it first or choose another path")
            self._archive(row,f"move to {new_path}")
            # Mission 17 (review): the moved file took version + 1 even when the target path had archived versions from a
            # deleted file, and the archive's INSERT OR REPLACE then overwrote that history. Numbers continue past both.
            prior=self.conn.execute("SELECT max(version) FROM context_file_versions WHERE mission_id=? AND scope=? AND path=?",
                                    (mission_id,scope,new_path)).fetchone()[0]
            version=max(row["version"],prior or 0)+1
            self.conn.execute("UPDATE context_files SET path=?,version=?,updated=? WHERE mission_id=? AND scope=? AND path=?",
                              (new_path,version,time.time(),mission_id,scope,path))
            self._index(row["rowid"],mission_id,scope,new_path,row["content"])
            result={"scope":scope,"path":new_path,"moved_from":path,"version":version,"sha256":row["sha256"]}
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def history(self, mission_id: str, scope: str, path: str, limit: int = 20) -> dict:
        """Earlier versions of a path, newest first (content omitted; read one with ``read_version``)."""
        path=self.normalize_path(path)
        if type(limit) is not int or not 1<=limit<=HISTORY_KEEP:raise ValueError(f"limit must be 1..{HISTORY_KEEP}")
        with self.lock:
            rows=self.conn.execute("SELECT version,sha256,updated,retired,reason,length(content) AS chars FROM context_file_versions "
                                   "WHERE mission_id=? AND scope=? AND path=? ORDER BY version DESC LIMIT ?",(mission_id,scope,path,limit)).fetchall()
            cur=self.conn.execute("SELECT version,sha256 FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
        return {"scope":scope,"path":path,"current_version":cur["version"] if cur else None,"versions":[dict(r) for r in rows]}

    def read_version(self, mission_id: str, scope: str, path: str, version: int) -> dict:
        path=self.normalize_path(path)
        with self.lock:
            row=self.conn.execute("SELECT * FROM context_file_versions WHERE mission_id=? AND scope=? AND path=? AND version=?",
                                  (mission_id,scope,path,version)).fetchone()
        if row is None:raise ValueError(f"no archived version {version} of {path!r} in scope {scope!r}")
        content=row["content"]
        return {"scope":scope,"path":path,"version":version,"reason":row["reason"],"truncated":len(content)>self.MAX_READ_CHARS,
                "content":content[:self.MAX_READ_CHARS]}

    def revert(self, mission_id: str, scope: str, path: str, version: int, expected_version: int | None,
               mutation_key: str | None = None, fence: str | None = None) -> dict:
        """Make an archived version current again, as a new version (or recreate a deleted file)."""
        path=self.normalize_path(path)
        args={"action":"revert","scope":scope,"path":path,"version":version,"expected_version":expected_version}
        with self._transaction(mission_id, fence):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            old=self.conn.execute("SELECT * FROM context_file_versions WHERE mission_id=? AND scope=? AND path=? AND version=?",
                                  (mission_id,scope,path,version)).fetchone()
            if old is None:raise ValueError(f"no archived version {version} of {path!r} in scope {scope!r}")
            result=self._update_locked(mission_id,scope,path,old["content"],old["description"],old["purpose"],expected_version,None,
                                       reason=f"revert to {version}")
            result["reverted_to"]=version
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def glob(self, mission_id: str, pattern: str, scope: str | None = None, limit: int = 200) -> dict:
        """Paths matching a glob (``*`` and ``**`` match across folders, ``?`` one character), newest first."""
        if not isinstance(pattern,str) or not pattern.strip() or len(pattern)>240:raise ValueError("pattern must be a glob of at most 240 characters")
        if type(limit) is not int or not 1<=limit<=500:raise ValueError("limit must be 1..500")
        sql="SELECT scope,path,description,version,updated,length(content) AS chars FROM context_files WHERE mission_id=?"
        params: list[Any]=[mission_id]
        if scope is not None:sql+=" AND scope=?";params.append(scope)
        with self.lock:rows=self.conn.execute(sql+" ORDER BY updated DESC",params).fetchall()
        pat=pattern.strip().replace("**/","*").replace("**","*")
        hits=[dict(r) for r in rows if fnmatch.fnmatchcase(r["path"],pat) or fnmatch.fnmatchcase(r["path"],pattern.strip())]
        return {"files":hits[:limit],"total":len(hits),"truncated":len(hits)>limit}

    MANIFEST_INDEX_CHARS = 1200   # the MEMORY.md head may use at most this much of the manifest

    def grep(self, mission_id: str, pattern: str, scope: str | None = None, *, regex: bool = False, case_sensitive: bool = False,
             glob: str | None = None, context_lines: int = 0, output: str = "content", limit: int = 50) -> dict:
        """Search file contents line by line. ``pattern`` is literal unless ``regex``; ``glob`` limits the paths; ``output`` is
        ``content`` (matching lines with ``context_lines`` around them), ``files`` (paths only) or ``count`` (hits per path)."""
        if not isinstance(pattern,str) or not pattern or len(pattern)>500:raise ValueError("pattern must be 1..500 characters")
        if output not in ("content","files","count"):raise ValueError("output must be content, files or count")
        if type(limit) is not int or not 1<=limit<=200:raise ValueError("limit must be 1..200")
        if type(context_lines) is not int or not 0<=context_lines<=10:raise ValueError("context_lines must be 0..10")
        search=_line_matcher(pattern,regex,case_sensitive)
        where=["f.mission_id=?"]; params: list[Any]=[mission_id]
        if scope is not None:where.append("f.scope=?");params.append(scope)
        literal=None if regex else pattern.casefold()
        if literal and self.trigram_available and len(literal)>=3:
            sql=("SELECT f.scope,f.path,f.content,f.version FROM context_files f JOIN (SELECT rowid FROM context_files_trigram "
                 "WHERE context_files_trigram MATCH ?) i ON i.rowid=f.rowid WHERE "+" AND ".join(where)+" ORDER BY f.scope,f.path")
            params=['"'+literal.replace('"','""')+'"']+params
        else:
            sql="SELECT f.scope,f.path,f.content,f.version FROM context_files f WHERE "+" AND ".join(where)+" ORDER BY f.scope,f.path"
        with self.lock:rows=self.conn.execute(sql,params).fetchall()
        if glob:
            g=glob.replace("**/","*").replace("**","*")
            rows=[r for r in rows if fnmatch.fnmatchcase(r["path"],g) or fnmatch.fnmatchcase(r["path"],glob)]
        files: list[dict]=[]; hits: list[dict]=[]; used=64; truncated=False
        deadline=time.monotonic()+GREP_SECONDS
        for r in rows:
            lines=r["content"].splitlines()
            nums=[i for i,line in enumerate(lines) if search(line[:GREP_LINE_CHARS if regex else 4000],deadline)]
            if not nums:continue
            files.append({"scope":r["scope"],"path":r["path"],"version":r["version"],"count":len(nums)})
            if output!="content":continue
            for i in nums:
                lo=max(0,i-context_lines); hi=min(len(lines),i+context_lines+1)
                hit={"scope":r["scope"],"path":r["path"],"line":i+1,"version":r["version"],
                     "text":"\n".join(lines[lo:hi])[:1000] if context_lines else lines[i][:400]}
                cost=len(json.dumps(hit,ensure_ascii=False))+1
                if len(hits)>=limit or (hits and used+cost>self.MAX_RESULT_CHARS):truncated=True;break
                hits.append(hit);used+=cost
            if truncated:break
        if output=="files":return {"files":[{k:f[k] for k in ("scope","path","version")} for f in files[:limit]],"total":len(files)}
        if output=="count":return {"counts":files[:limit],"total_files":len(files),"total_hits":sum(f["count"] for f in files)}
        return {"matches":hits,"truncated":truncated}

    TAIL_RESERVE = 64  # room kept for the "... N more" line so a full index still says how to see the rest

    def manifest(self, spaces: list[tuple[str, str]], max_chars: int = 3500, index_lines: int = 40) -> str:
        """A bounded index of the workspace for the planner: each space's ``MEMORY.md`` head, then its files by folder with
        their descriptions, newest first, and a count of what was left out. Rebuilt from storage on every call, so it never
        depends on what compaction kept."""
        blocks=[]; used=0
        for key,label in spaces:
            with self.lock:
                rows=self.conn.execute("SELECT scope,path,description,version,CASE WHEN path=? THEN content END AS content FROM context_files "
                                       "WHERE mission_id=? ORDER BY (path=?) DESC,updated DESC",(INDEX_FILE,key,INDEX_FILE)).fetchall()
            if not rows:continue
            lines=[f"[{label}] {len(rows)} file(s)"]
            index=next((r for r in rows if r["path"]==INDEX_FILE),None)
            if index is not None:
                # Mission 17 (review): forty 200-character lines could pass the whole budget and push out the file list and
                # its overflow line. The head keeps to MANIFEST_INDEX_CHARS, so the list always has room.
                head=[]; spent=0
                for h in index["content"].splitlines()[:index_lines]:
                    piece="  "+h[:200]
                    if spent+len(piece)+1>min(self.MANIFEST_INDEX_CHARS,max_chars//3):break
                    head.append(piece); spent+=len(piece)+1
                lines.append(f"{index['scope']}/{INDEX_FILE} (first {len(head)} lines):")
                lines.extend(head)
            listed=0
            for r in rows:
                if r["path"]==INDEX_FILE:continue
                entry=f"- {r['scope']}/{r['path']} v{r['version']}: {' '.join(r['description'].split())[:140]}"
                if used+sum(len(x)+1 for x in lines)+len(entry)+self.TAIL_RESERVE>max_chars:break
                lines.append(entry);listed+=1
            left=len(rows)-listed-(1 if index is not None else 0)
            if left>0:lines.append(f"  ... {left} more; use context_files action=list or grep")
            text="\n".join(lines)
            if used+len(text)>max_chars and blocks:break
            blocks.append(text[:max_chars-used]);used+=len(blocks[-1])+1
        return "\n".join(blocks)

    def _check_base(self,row,expected_version,expected_hash):
        if not isinstance(expected_version,int) or expected_version!=row["version"] or (expected_hash is not None and expected_hash!=row["sha256"]):raise StaleVersion(f"stale workspace base: current version is {row['version']} with hash {row['sha256']}")

    def _update_locked(self,mid,scope,path,content,description,purpose,expected_version,expected_hash,reason="write"):
        row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mid,scope,path)).fetchone()
        if row is None:
            if expected_version not in (None,0):raise StaleVersion("file does not exist at requested base version")
            # A path recreated after a delete continues its numbering, so archived versions are never overwritten.
            prior=self.conn.execute("SELECT max(version) FROM context_file_versions WHERE mission_id=? AND scope=? AND path=?",(mid,scope,path)).fetchone()[0]
            version=(prior or 0)+1; digest=self._digest(content); now=time.time()
            self.conn.execute("INSERT INTO context_files VALUES(?,?,?,?,?,?,?,?,?)",(mid,scope,path,description,purpose,content,version,digest,now))
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mid,scope,path)).fetchone()
            result={"scope":scope,"path":path,"version":version,"sha256":digest,"chars":len(content)}
        else:
            if expected_version is None:raise ValueError("expected_version is required when replacing an existing file")
            self._check_base(row,expected_version,expected_hash)
            result=self._put(row,content,description,purpose,reason)
        self._index(row["rowid"],mid,scope,path,content)
        return result

    def _archive(self,row,reason):
        """Keep the version being replaced or removed, then trim the path's history to the newest ``HISTORY_KEEP``."""
        self.conn.execute("INSERT INTO context_file_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)",     # a collision fails loudly
                          (row["mission_id"],row["scope"],row["path"],row["version"],row["description"],row["purpose"],
                           row["content"],row["sha256"],row["updated"],time.time(),reason))
        self.conn.execute("DELETE FROM context_file_versions WHERE mission_id=? AND scope=? AND path=? AND version NOT IN "
                          "(SELECT version FROM context_file_versions WHERE mission_id=? AND scope=? AND path=? ORDER BY version DESC LIMIT ?)",
                          (row["mission_id"],row["scope"],row["path"],row["mission_id"],row["scope"],row["path"],HISTORY_KEEP))

    def _unindex(self,rowid):
        self.conn.execute("DELETE FROM context_files_fts WHERE rowid=?",(rowid,))
        if self.trigram_available:
            self.conn.execute("DELETE FROM context_files_trigram WHERE rowid=?",(rowid,))

    def _put(self,row,content,description,purpose,reason="write"):
        self._archive(row,reason)
        version=row["version"]+1; digest=self._digest(content)
        self.conn.execute("UPDATE context_files SET description=?,purpose=?,content=?,version=?,sha256=?,updated=? WHERE mission_id=? AND scope=? AND path=?",(description,purpose,content,version,digest,time.time(),row["mission_id"],row["scope"],row["path"]))
        self._index(row["rowid"],row["mission_id"],row["scope"],row["path"],content)
        return {"scope":row["scope"],"path":row["path"],"version":version,"sha256":digest,"chars":len(content)}

    def _index(self,rowid,mission_id,scope,path,content):
        self.conn.execute("DELETE FROM context_files_fts WHERE rowid=?",(rowid,))
        self.conn.execute("INSERT INTO context_files_fts(rowid,mission_id,scope,path,content) VALUES(?,?,?,?,?)",(rowid,mission_id,scope,path,content.casefold()))
        if self.trigram_available:
            self.conn.execute("DELETE FROM context_files_trigram WHERE rowid=?",(rowid,))
            self.conn.execute("INSERT INTO context_files_trigram(rowid,mission_id,scope,path,content) VALUES(?,?,?,?,?)",(rowid,mission_id,scope,path,content.casefold()))
