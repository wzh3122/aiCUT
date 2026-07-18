import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def database_path() -> Path:
    configured = os.getenv("CLIPMATCH_DATABASE", "backend/data/clipmatch.db")
    path = Path(configured)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def connect():
    connection = sqlite3.connect(database_path(), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db() -> None:
    with connect() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                source_text TEXT NOT NULL,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                topic TEXT,
                error_code TEXT,
                error_message TEXT,
                retryable INTEGER NOT NULL DEFAULT 0,
                attempt INTEGER NOT NULL DEFAULT 1,
                idempotency_key TEXT UNIQUE,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS task_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                level TEXT NOT NULL,
                stage TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS assets (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('image', 'video')),
                description TEXT NOT NULL DEFAULT '',
                keywords TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT '#2563eb',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS media_files (
                id TEXT PRIMARY KEY,
                original_name TEXT NOT NULL,
                stored_path TEXT NOT NULL UNIQUE,
                media_type TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS task_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                attempt INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                error_code TEXT,
                UNIQUE(task_id, attempt)
            );
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'demo',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS segments (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                text TEXT NOT NULL,
                keywords TEXT NOT NULL,
                topic TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                UNIQUE(task_id, position)
            );
            CREATE TABLE IF NOT EXISTS matches (
                segment_id TEXT NOT NULL REFERENCES segments(id) ON DELETE CASCADE,
                asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                rank INTEGER NOT NULL,
                score REAL NOT NULL,
                matched_keywords TEXT NOT NULL,
                reason TEXT NOT NULL,
                PRIMARY KEY(segment_id, asset_id)
            );
            CREATE TABLE IF NOT EXISTS selections (
                segment_id TEXT PRIMARY KEY REFERENCES segments(id) ON DELETE CASCADE,
                asset_id TEXT NOT NULL REFERENCES assets(id),
                version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_segments_task ON segments(task_id, position);
            CREATE INDEX IF NOT EXISTS idx_logs_task ON task_logs(task_id, id);
            """
        )
        _ensure_columns(db, "tasks", {
            "input_type": "TEXT NOT NULL DEFAULT 'text'",
            "media_file_id": "TEXT REFERENCES media_files(id)",
            "cancel_requested": "INTEGER NOT NULL DEFAULT 0",
            "heartbeat_at": "TEXT",
            "deadline_at": "TEXT",
            "model_name": "TEXT NOT NULL DEFAULT 'rules'",
            "model_version": "TEXT NOT NULL DEFAULT '1.0'",
            "input_version": "INTEGER NOT NULL DEFAULT 1",
            "result_version": "INTEGER NOT NULL DEFAULT 1",
            "degraded": "INTEGER NOT NULL DEFAULT 0",
            "degradation_message": "TEXT",
        })
        _ensure_columns(db, "assets", {
            "tags": "TEXT NOT NULL DEFAULT '[]'",
            "file_path": "TEXT",
            "mime_type": "TEXT",
            "size_bytes": "INTEGER",
        })


def _ensure_columns(db: sqlite3.Connection, table: str, definitions: dict[str, str]) -> None:
    existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    for name, definition in definitions.items():
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def decode_json(value: str | None):
    return json.loads(value or "[]")
