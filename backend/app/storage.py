"""SQLite WAL persistence layer for projects, sessions, diffs, and approvals."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return uuid.uuid4().hex


class Storage:
    """Almacenamiento SQLite seguro frente a concurrencia asyncio + hilos."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    root_path TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    reasoning_effort TEXT NOT NULL,
                    total_prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    total_completion_tokens INTEGER NOT NULL DEFAULT 0,
                    compacted_summary TEXT,
                    compacted_before_rowid INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT,
                    reasoning_content TEXT,
                    tool_calls_json TEXT,
                    tool_call_id TEXT,
                    attachments_json TEXT NOT NULL DEFAULT '[]',
                    usage_json TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS diffs (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    rel_path TEXT NOT NULL,
                    diff_text TEXT NOT NULL,
                    original_content TEXT NOT NULL,
                    new_content TEXT NOT NULL,
                    existed_before INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE TABLE IF NOT EXISTS command_approvals (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    command TEXT NOT NULL,
                    cwd_rel TEXT NOT NULL,
                    status TEXT NOT NULL,
                    exit_code INTEGER,
                    stdout TEXT,
                    stderr TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attachments (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL,
                    original_filename TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    processed_frames_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
            if "compacted_before_rowid" not in cols:
                conn.execute(
                    "ALTER TABLE sessions ADD COLUMN compacted_before_rowid INTEGER NOT NULL DEFAULT 0"
                )

    # --- Projects ---
    def create_or_get_project(self, root_path: str, name: str | None = None) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE root_path = ?", (root_path,)).fetchone()
            if row:
                conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, row["id"]))
                updated = conn.execute("SELECT * FROM projects WHERE id = ?", (row["id"],)).fetchone()
                return dict(updated)
            pid = new_id()
            proj_name = name or Path(root_path).name or root_path
            conn.execute(
                "INSERT INTO projects (id, name, root_path, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (pid, proj_name, root_path, now, now),
            )
            return dict(conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
            return [dict(r) for r in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return dict(row) if row else None

    # --- Sessions ---
    def create_session(self, project_id: str, title: str, mode: str, reasoning_effort: str) -> dict[str, Any]:
        sid = new_id()
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO sessions
                   (id, project_id, title, mode, reasoning_effort, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (sid, project_id, title, mode, reasoning_effort, now, now),
            )
            return dict(conn.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone())

    def list_sessions(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def update_session_settings(
        self,
        session_id: str,
        *,
        mode: str | None = None,
        reasoning_effort: str | None = None,
        compacted_summary: str | None = None,
        compacted_before_rowid: int | None = None,
        add_prompt_tokens: int = 0,
        add_completion_tokens: int = 0,
    ) -> None:
        now = utc_now()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not row:
                return
            conn.execute(
                """UPDATE sessions
                   SET mode = ?,
                       reasoning_effort = ?,
                       compacted_summary = ?,
                       compacted_before_rowid = ?,
                       total_prompt_tokens = total_prompt_tokens + ?,
                       total_completion_tokens = total_completion_tokens + ?,
                       updated_at = ?
                   WHERE id = ?""",
                (
                    mode or row["mode"],
                    reasoning_effort or row["reasoning_effort"],
                    compacted_summary if compacted_summary is not None else row["compacted_summary"],
                    compacted_before_rowid if compacted_before_rowid is not None else row["compacted_before_rowid"],
                    add_prompt_tokens,
                    add_completion_tokens,
                    now,
                    session_id,
                ),
            )

    # --- Messages ---
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str | None = None,
        *,
        reasoning_content: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        tool_call_id: str | None = None,
        attachments: list[str] | None = None,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        mid = new_id()
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO messages
                   (id, session_id, role, content, reasoning_content, tool_calls_json, tool_call_id, attachments_json, usage_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    mid,
                    session_id,
                    role,
                    content,
                    reasoning_content,
                    json.dumps(tool_calls, ensure_ascii=False) if tool_calls is not None else None,
                    tool_call_id,
                    json.dumps(attachments or [], ensure_ascii=False),
                    json.dumps(usage, ensure_ascii=False) if usage is not None else None,
                    now,
                ),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
        return self._decode_message(dict(row))

    def list_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT rowid AS _rowid, * FROM messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
                (session_id,),
            ).fetchall()
            return [self._decode_message(dict(r)) for r in rows]

    @staticmethod
    def _decode_message(row: dict[str, Any]) -> dict[str, Any]:
        row["tool_calls"] = json.loads(row.pop("tool_calls_json")) if row.get("tool_calls_json") else None
        row["attachments"] = json.loads(row.pop("attachments_json") or "[]")
        row["usage"] = json.loads(row.pop("usage_json")) if row.get("usage_json") else None
        return row

    # --- Attachments ---
    def add_attachment(
        self,
        project_id: str,
        kind: str,
        original_filename: str,
        stored_path: str,
        processed_frames: list[dict[str, Any]],
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        aid = new_id()
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO attachments
                   (id, project_id, kind, original_filename, stored_path, processed_frames_json, metadata_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    aid,
                    project_id,
                    kind,
                    original_filename,
                    stored_path,
                    json.dumps(processed_frames, ensure_ascii=False),
                    json.dumps(metadata, ensure_ascii=False),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM attachments WHERE id = ?", (aid,)).fetchone()
        return self._decode_attachment(dict(row))

    def get_attachment(self, attachment_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM attachments WHERE id = ?", (attachment_id,)).fetchone()
            return self._decode_attachment(dict(row)) if row else None

    @staticmethod
    def _decode_attachment(row: dict[str, Any]) -> dict[str, Any]:
        row["frames"] = json.loads(row.pop("processed_frames_json"))
        row["metadata"] = json.loads(row.pop("metadata_json"))
        row["frame_count"] = len(row["frames"])
        return row

    # --- Diffs ---
    def create_diff(
        self,
        *,
        session_id: str,
        project_id: str,
        rel_path: str,
        diff_text: str,
        original_content: str,
        new_content: str,
        existed_before: bool,
        status: str = "pending",
    ) -> dict[str, Any]:
        did = new_id()
        now = utc_now()
        resolved = now if status != "pending" else None
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO diffs
                   (id, session_id, project_id, rel_path, diff_text, original_content, new_content, existed_before, status, created_at, resolved_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    did,
                    session_id,
                    project_id,
                    rel_path,
                    diff_text,
                    original_content,
                    new_content,
                    1 if existed_before else 0,
                    status,
                    now,
                    resolved,
                ),
            )
            row = dict(conn.execute("SELECT * FROM diffs WHERE id = ?", (did,)).fetchone())
        row["existed_before"] = bool(row["existed_before"])
        return row

    def get_diff(self, diff_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM diffs WHERE id = ?", (diff_id,)).fetchone()
            if not row:
                return None
            data = dict(row)
            data["existed_before"] = bool(data["existed_before"])
            return data

    def list_diffs(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM diffs WHERE session_id = ? ORDER BY created_at DESC",
                (session_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["existed_before"] = bool(d["existed_before"])
                out.append(d)
            return out

    def update_diff_status(self, diff_id: str, status: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE diffs SET status = ?, resolved_at = ? WHERE id = ?",
                (status, now, diff_id),
            )
        return self.get_diff(diff_id)

    # --- Command Approvals ---
    def create_command_approval(
        self,
        *,
        session_id: str,
        project_id: str,
        command: str,
        cwd_rel: str,
        status: str = "pending",
    ) -> dict[str, Any]:
        cid = new_id()
        now = utc_now()
        resolved = now if status != "pending" else None
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO command_approvals
                   (id, session_id, project_id, command, cwd_rel, status, created_at, resolved_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (cid, session_id, project_id, command, cwd_rel, status, now, resolved),
            )
            return dict(conn.execute("SELECT * FROM command_approvals WHERE id = ?", (cid,)).fetchone())

    def get_command_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM command_approvals WHERE id = ?", (approval_id,)).fetchone()
            return dict(row) if row else None

    def list_command_approvals(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM command_approvals WHERE session_id = ? ORDER BY created_at DESC",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_command_approval(
        self,
        approval_id: str,
        *,
        status: str,
        exit_code: int | None = None,
        stdout: str | None = None,
        stderr: str | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """UPDATE command_approvals
                   SET status = ?, exit_code = ?, stdout = ?, stderr = ?, resolved_at = ?
                   WHERE id = ?""",
                (status, exit_code, stdout, stderr, now, approval_id),
            )
        return self.get_command_approval(approval_id)

    # --- Artifacts ---
    def save_artifact(
        self,
        *,
        session_id: str,
        project_id: str,
        filename: str,
        title: str,
        content: str,
    ) -> dict[str, Any]:
        aid = new_id()
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO artifacts (id, session_id, project_id, filename, title, content, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (aid, session_id, project_id, filename, title, content, now),
            )
            return dict(conn.execute("SELECT * FROM artifacts WHERE id = ?", (aid,)).fetchone())

    def list_artifacts(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE session_id = ? ORDER BY created_at DESC",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]
