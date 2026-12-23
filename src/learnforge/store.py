from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def identity(*parts: str) -> str:
    return hashlib.sha256(encode(parts).encode()).hexdigest()[:24]


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS projects (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, repo TEXT NOT NULL,
 commands TEXT NOT NULL, editable TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS bindings (
 owner TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id)
);
CREATE TABLE IF NOT EXISTS project_acceptance (
 project TEXT PRIMARY KEY REFERENCES projects(id), manifest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), owner TEXT NOT NULL,
 kind TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
 stage TEXT NOT NULL DEFAULT 'queued', created REAL NOT NULL, updated REAL NOT NULL,
 lease_until REAL, worker TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0,
 attempts INTEGER NOT NULL DEFAULT 0, result TEXT, error TEXT
);
CREATE INDEX IF NOT EXISTS task_queue ON tasks(status, created);
CREATE TABLE IF NOT EXISTS task_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, task TEXT NOT NULL REFERENCES tasks(id),
 stage TEXT NOT NULL, data TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS inbox (
 event_key TEXT PRIMARY KEY, owner TEXT NOT NULL, received REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS raw_events (
 event_key TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
 attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL, error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS outbox (
 id INTEGER PRIMARY KEY AUTOINCREMENT, task TEXT, channel TEXT NOT NULL, chat_id TEXT NOT NULL,
 content TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
 due REAL NOT NULL, metadata TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS chunks (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), source TEXT NOT NULL,
 kind TEXT NOT NULL, location TEXT NOT NULL, text TEXT NOT NULL, metadata TEXT NOT NULL,
 version TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, embedding TEXT
);
CREATE INDEX IF NOT EXISTS chunk_scope ON chunks(project, kind, active);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(id UNINDEXED, tokens);
CREATE TABLE IF NOT EXISTS links (
 id TEXT PRIMARY KEY, project TEXT NOT NULL, task TEXT NOT NULL,
 document_chunk TEXT NOT NULL, code_chunk TEXT NOT NULL, rationale TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'proposed', created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_turns (
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, project TEXT NOT NULL,
 task TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL, created REAL NOT NULL
);
"""


class Store:
    """Short SQLite transactions; a connection is never shared across threads."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def project(self, project_id: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown project: {project_id}")
        value = dict(row)
        value["commands"] = json.loads(value["commands"])
        value["editable"] = json.loads(value["editable"])
        with self.connect() as db:
            acceptance = db.execute(
                "SELECT manifest FROM project_acceptance WHERE project=?", (project_id,)
            ).fetchone()
        value["acceptance"] = json.loads(acceptance["manifest"]) if acceptance else None
        return value

    def add_project(
        self,
        project_id: str,
        repo: Path,
        commands: list[list[str]],
        editable: list[str],
        acceptance: dict | None = None,
    ) -> None:
        if not project_id or not project_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Project id must contain letters, digits, - or _")
        if not commands or any(not c or any(not isinstance(x, str) for x in c) for c in commands):
            raise ValueError("At least one operator-configured argv check is required")
        if acceptance is not None:
            from learnforge.acceptance import validate_acceptance

            acceptance = validate_acceptance(acceptance)
        with self.connect() as db:
            db.execute(
                "INSERT INTO projects VALUES(?,?,?,?,?,?)",
                (
                    project_id,
                    project_id,
                    str(repo.resolve()),
                    encode(commands),
                    encode(editable),
                    time.time(),
                ),
            )
            if acceptance is not None:
                db.execute("INSERT INTO project_acceptance VALUES(?,?)", (project_id, encode(acceptance)))

    def projects(self) -> list[dict]:
        with self.connect() as db:
            return [dict(x) for x in db.execute("SELECT id,name,repo FROM projects ORDER BY id")]

    def bind(self, owner: str, project: str) -> None:
        self.project(project)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO bindings VALUES(?,?)", (owner, project))

    def binding(self, owner: str) -> str | None:
        with self.connect() as db:
            row = db.execute("SELECT project FROM bindings WHERE owner=?", (owner,)).fetchone()
        return row[0] if row else None

    def enqueue(self, project: str, owner: str, kind: str, payload: dict) -> str:
        self.project(project)
        if kind not in {"ingest", "ask", "learn", "improve", "maintain"}:
            raise ValueError("Unknown task kind")
        task = uuid.uuid4().hex[:16]
        now = time.time()
        with self.connect() as db:
            db.execute(
                "INSERT INTO tasks(id,project,owner,kind,payload,created,updated) VALUES(?,?,?,?,?,?,?)",
                (task, project, owner, kind, encode(payload), now, now),
            )
        return task

    def get_task(self, task: str, owner: str | None = None) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task,)).fetchone()
        if row is None or (owner is not None and row["owner"] != owner):
            raise ValueError("Task not found for this user")
        return self._decode_task(row)

    @staticmethod
    def _decode_task(row: sqlite3.Row) -> dict:
        result = dict(row)
        for key in ("payload", "result"):
            result[key] = json.loads(result[key]) if result[key] else None
        return result

    def recent_tasks(self, owner: str, limit: int = 8) -> list[dict]:
        with self.connect() as db:
            return [
                dict(x)
                for x in db.execute(
                    "SELECT id,kind,status,stage FROM tasks WHERE owner=? ORDER BY created DESC LIMIT ?",
                    (owner, limit),
                )
            ]

    def claim(self, worker: str, lease: float = 60, *, task_id: str | None = None) -> dict | None:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            db.execute(
                "UPDATE tasks SET status='queued',worker=NULL,lease_until=NULL "
                "WHERE status='running' AND lease_until<=?",
                (now,),
            )
            for row in db.execute(
                "SELECT * FROM tasks WHERE status='queued' AND cancel_requested=1"
            ).fetchall():
                self._finish_in_transaction(db, row, "cancelled", None, "任务已取消。", now)
            row = db.execute(
                "SELECT q.id FROM tasks q WHERE q.status='queued' AND q.cancel_requested=0 "
                "AND (? IS NULL OR q.id=?) "
                "AND NOT EXISTS(SELECT 1 FROM tasks r WHERE r.project=q.project AND r.status='running') "
                "ORDER BY q.created LIMIT 1",
                (task_id, task_id),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE tasks SET status='running',worker=?,lease_until=?,updated=?,attempts=attempts+1 WHERE id=?",
                (worker, now + lease, now, row[0]),
            )
            return self._decode_task(db.execute("SELECT * FROM tasks WHERE id=?", (row[0],)).fetchone())

    def heartbeat(self, task: str, worker: str, lease: float = 60) -> bool:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            cursor = db.execute(
                "UPDATE tasks SET lease_until=?,updated=? WHERE id=? AND worker=? AND status='running' "
                "AND lease_until>? AND cancel_requested=0",
                (now + lease, now, task, worker, now),
            )
            return bool(cursor.rowcount)

    def event(self, task: str, stage: str, data: dict) -> None:
        with self.connect() as db:
            db.execute("UPDATE tasks SET stage=?,updated=? WHERE id=?", (stage, time.time(), task))
            db.execute(
                "INSERT INTO task_events(task,stage,data,created) VALUES(?,?,?,?)",
                (task, stage, encode(data), time.time()),
            )

    def events(self, task: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM task_events WHERE task=? ORDER BY seq", (task,)).fetchall()
        return [{**dict(x), "data": json.loads(x["data"])} for x in rows]

    def finish(
        self, task: str, worker: str, status: str, result: dict | None = None, error: str = ""
    ) -> bool:
        if status not in {"completed", "failed", "cancelled"}:
            raise ValueError("Invalid terminal task status")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            row = db.execute(
                "SELECT * FROM tasks WHERE id=? AND worker=? AND status='running' AND lease_until>?",
                (task, worker, now),
            ).fetchone()
            if row is None:
                return False
            if row["cancel_requested"]:
                status, result, error = "cancelled", None, "任务已取消。"
            self._finish_in_transaction(db, row, status, result, error, now)
            return True

    @staticmethod
    def _finish_in_transaction(db, row, status: str, result: dict | None, error: str, now: float) -> None:
        task = row["id"]
        db.execute(
            "UPDATE tasks SET status=?,result=?,error=?,updated=?,lease_until=NULL WHERE id=?",
            (status, encode(result) if result is not None else None, error, now, task),
        )
        if status == "completed" and row["kind"] == "improve" and result and result.get("verification"):
            db.execute(
                "UPDATE links SET status=? WHERE task=? AND status='proposed'",
                (result["verification"]["status"], task),
            )
        payload = json.loads(row["payload"])
        if payload.get("channel") and payload.get("chat_id"):
            body = result.get("summary", "") if result else error
            db.execute(
                "INSERT INTO outbox(task,channel,chat_id,content,due) VALUES(?,?,?,?,?)",
                (task, payload["channel"], payload["chat_id"], f"任务 {task} {status}\n{body}", now),
            )

    def cancel(self, task: str, owner: str) -> str:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self.request_cancel(db, task, owner)

    def request_cancel(self, db, task: str, owner: str) -> str:
        """Request cancellation within the caller's write transaction."""
        row = db.execute("SELECT * FROM tasks WHERE id=? AND owner=?", (task, owner)).fetchone()
        if row is None:
            raise ValueError("Task not found for this user")
        if row["status"] in {"queued", "running"}:
            now = time.time()
            db.execute("UPDATE tasks SET cancel_requested=1,updated=? WHERE id=?", (now, task))
            if row["status"] == "queued":
                self._finish_in_transaction(db, row, "cancelled", None, "任务已取消。", now)
                return "cancelled"
            return "cancellation_requested"
        return row["status"]

    def notify(
        self, task: str | None, channel: str, chat: str, content: str, metadata: dict | None = None
    ) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO outbox(task,channel,chat_id,content,due,metadata) VALUES(?,?,?,?,?,?)",
                (task, channel, chat, content, time.time(), encode(metadata or {})),
            )

    def put_chunks(
        self,
        chunks: list[dict],
        retire_code_project: str | None = None,
        retire_document: tuple[str, str, str] | None = None,
    ) -> None:
        from learnforge.retrieval import tokenize

        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if retire_document:
                db.execute(
                    "UPDATE chunks SET active=0 WHERE project=? AND source=? AND kind='document' AND version<>?",
                    retire_document,
                )
            if retire_code_project:
                current_ids = {
                    c["id"] for c in chunks if c["project"] == retire_code_project and c["kind"] == "code"
                }
                previous_ids = db.execute(
                    "SELECT id FROM chunks WHERE project=? AND kind='code' AND active=1",
                    (retire_code_project,),
                ).fetchall()
                db.executemany(
                    "UPDATE chunks SET active=0 WHERE id=?",
                    ((row[0],) for row in previous_ids if row[0] not in current_ids),
                )
            indexed = {row[0] for row in db.execute("SELECT id FROM chunk_fts")}
            for c in chunks:
                db.execute(
                    "INSERT INTO chunks(id,project,source,kind,location,text,metadata,version,active) "
                    "VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET active=1,metadata=excluded.metadata "
                    "WHERE chunks.active=0 OR chunks.metadata<>excluded.metadata",
                    (
                        c["id"],
                        c["project"],
                        c["source"],
                        c["kind"],
                        c["location"],
                        c["text"],
                        encode(c.get("metadata", {})),
                        c["version"],
                    ),
                )
                if c["id"] not in indexed:
                    persisted = db.execute("SELECT text FROM chunks WHERE id=?", (c["id"],)).fetchone()[0]
                    db.execute("INSERT INTO chunk_fts VALUES(?,?)", (c["id"], " ".join(tokenize(persisted))))
                    indexed.add(c["id"])
            db.execute(
                "UPDATE links SET status='stale' WHERE code_chunk IN (SELECT id FROM chunks WHERE active=0) "
                "OR document_chunk IN (SELECT id FROM chunks WHERE active=0)"
            )

    def chunks(self, project: str, kind: str | None = None) -> list[dict]:
        sql = "SELECT * FROM chunks WHERE project=? AND active=1"
        args = [project]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        with self.connect() as db:
            rows = db.execute(sql, args).fetchall()
        return [{**dict(x), "metadata": json.loads(x["metadata"])} for x in rows]

    def link(self, project: str, task: str, document: str, code: str, rationale: str) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO links VALUES(?,?,?,?,?,?,?,?)",
                (
                    identity(task, document, code),
                    project,
                    task,
                    document,
                    code,
                    rationale,
                    "proposed",
                    time.time(),
                ),
            )

    def links(self, project: str) -> list[dict]:
        with self.connect() as db:
            return [dict(x) for x in db.execute("SELECT * FROM links WHERE project=?", (project,))]
