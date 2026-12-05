"""Durable mission Markdown workspace with bounded reads and optimistic, replay-safe edits."""
from __future__ import annotations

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
    def _transaction(self, mission_id: str):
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
                    self.db._fence(self.conn, mission_id)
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
                at=line.casefold().find(query)
                if at>=0:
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
              expected_version: int | None = None, expected_hash: str | None = None, mutation_key: str | None = None) -> dict:
        path=self.normalize_path(path)
        if not isinstance(content,str):raise ValueError("content must be text")
        if (not isinstance(description,str) or not description.strip() or not isinstance(purpose,str) or not purpose.strip()
                or len(description.strip()) > self.MAX_METADATA_CHARS or len(purpose.strip()) > self.MAX_METADATA_CHARS):
            raise ValueError(f"description and purpose are required and at most {self.MAX_METADATA_CHARS} characters each")
        args={"action":"write","scope":scope,"path":path,"content":content,"description":description,"purpose":purpose,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            result=self._update_locked(mission_id,scope,path,content,description.strip(),purpose.strip(),expected_version,expected_hash)
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def append(self, mission_id: str, scope: str, path: str, text: str, expected_version: int,
               expected_hash: str | None = None, mutation_key: str | None = None) -> dict:
        path=self.normalize_path(path)
        if not isinstance(text,str) or not text:raise ValueError("text must be non-empty")
        args={"action":"append","scope":scope,"path":path,"text":text,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
            if row is None:raise ValueError(f"no workspace file {path!r} in scope {scope!r}")
            self._check_base(row,expected_version,expected_hash)
            result=self._put(row,row["content"]+text,row["description"],row["purpose"])
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def patch(self, mission_id: str, scope: str, path: str, edits: list[dict], expected_version: int,
              expected_hash: str | None = None, mutation_key: str | None = None) -> dict:
        path=self.normalize_path(path)
        if not isinstance(edits,list) or not edits:raise ValueError("edits must be a non-empty list")
        args={"action":"patch","scope":scope,"path":path,"edits":edits,"expected_version":expected_version,"expected_hash":expected_hash}
        with self._transaction(mission_id):
            receipt=self._receipt(mission_id,mutation_key,args)
            if receipt is not False:return receipt
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mission_id,scope,path)).fetchone()
            if row is None:raise ValueError(f"no workspace file {path!r} in scope {scope!r}")
            self._check_base(row,expected_version,expected_hash)
            updated=row["content"]
            for edit in edits:
                if not isinstance(edit,dict) or set(edit)!={"old","new"} or not isinstance(edit["old"],str) or not edit["old"] or not isinstance(edit["new"],str):raise ValueError("each edit must contain non-empty old text and new text")
                if updated.count(edit["old"])!=1:raise ValueError("each old text must match exactly once")
                updated=updated.replace(edit["old"],edit["new"],1)
            result=self._put(row,updated,row["description"],row["purpose"])
            self._save_receipt(mission_id,mutation_key,args,result)
            return result

    def _check_base(self,row,expected_version,expected_hash):
        if not isinstance(expected_version,int) or expected_version!=row["version"] or (expected_hash is not None and expected_hash!=row["sha256"]):raise StaleVersion(f"stale workspace base: current version is {row['version']} with hash {row['sha256']}")

    def _update_locked(self,mid,scope,path,content,description,purpose,expected_version,expected_hash):
        row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mid,scope,path)).fetchone()
        if row is None:
            if expected_version not in (None,0):raise StaleVersion("file does not exist at requested base version")
            version=1; digest=self._digest(content); now=time.time()
            self.conn.execute("INSERT INTO context_files VALUES(?,?,?,?,?,?,?,?,?)",(mid,scope,path,description,purpose,content,version,digest,now))
            row=self.conn.execute("SELECT rowid,* FROM context_files WHERE mission_id=? AND scope=? AND path=?",(mid,scope,path)).fetchone()
            result={"scope":scope,"path":path,"version":version,"sha256":digest,"chars":len(content)}
        else:
            if expected_version is None:raise ValueError("expected_version is required when replacing an existing file")
            self._check_base(row,expected_version,expected_hash)
            result=self._put(row,content,description,purpose)
        self._index(row["rowid"],mid,scope,path,content)
        return result

    def _put(self,row,content,description,purpose):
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
