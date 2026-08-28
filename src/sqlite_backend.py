from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime
from pathlib import Path


def _translate_sql(sql: str) -> str:
    translated = re.sub(r"\s+FOR\s+UPDATE\s*$", "", sql, flags=re.IGNORECASE)
    translated = re.sub(
        r"\bINSERT\s+IGNORE\s+INTO\b",
        "INSERT OR IGNORE INTO",
        translated,
        flags=re.IGNORECASE,
    )
    duplicate_marker = re.search(
        r"\bON\s+DUPLICATE\s+KEY\s+UPDATE\b",
        translated,
        flags=re.IGNORECASE,
    )
    if duplicate_marker is not None:
        insert_sql = translated[: duplicate_marker.start()].rstrip()
        update_sql = translated[duplicate_marker.end() :].strip()
        update_sql = re.sub(
            r"VALUES\(([`\w]+)\)",
            lambda match: f"excluded.{match.group(1).strip('`')}",
            update_sql,
            flags=re.IGNORECASE,
        )
        translated = f"{insert_sql} ON CONFLICT DO UPDATE SET {update_sql}"
    return translated.replace("%s", "?")


def _adapt_value(value):
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    return value


class SQLiteCursor:
    def __init__(self, cursor: sqlite3.Cursor) -> None:
        self._cursor = cursor

    def __enter__(self) -> "SQLiteCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    @property
    def lastrowid(self) -> int | None:
        return self._cursor.lastrowid

    def execute(self, sql: str, params=()) -> int:
        self._cursor.execute(
            _translate_sql(sql),
            tuple(_adapt_value(value) for value in (params or ())),
        )
        return max(0, int(self._cursor.rowcount))

    def executemany(self, sql: str, params) -> int:
        self._cursor.executemany(
            _translate_sql(sql),
            [tuple(_adapt_value(value) for value in row) for row in params],
        )
        return max(0, int(self._cursor.rowcount))

    def fetchone(self) -> dict | None:
        row = self._cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self) -> list[dict]:
        return [dict(row) for row in self._cursor.fetchall()]

    def close(self) -> None:
        self._cursor.close()


class SQLiteConnection:
    def __init__(self, raw: sqlite3.Connection) -> None:
        self.raw = raw

    def cursor(self) -> SQLiteCursor:
        return SQLiteCursor(self.raw.cursor())

    def begin(self) -> None:
        self.raw.execute("BEGIN IMMEDIATE")

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
        self.raw.rollback()

    def close(self) -> None:
        self.raw.close()

    def ping(self, reconnect: bool = False) -> None:
        self.raw.execute("SELECT 1")


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    open_id TEXT PRIMARY KEY,
    codename TEXT NOT NULL,
    consented INTEGER NOT NULL,
    joined_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    owner_open_id TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    game_plan TEXT NOT NULL,
    created_at TEXT NOT NULL,
    cleaned_at TEXT NULL
);
CREATE TABLE IF NOT EXISTS session_players (
    session_id TEXT NOT NULL,
    open_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    current_scene TEXT NOT NULL,
    status TEXT NOT NULL,
    assigned_at TEXT NOT NULL,
    PRIMARY KEY (session_id, open_id)
);
CREATE INDEX IF NOT EXISTS idx_player_session
    ON session_players (open_id, status, assigned_at);
CREATE TABLE IF NOT EXISTS session_runtime (
    session_id TEXT PRIMARY KEY,
    runtime_json TEXT NOT NULL,
    version INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    actor_open_id TEXT NOT NULL,
    action_token TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_session_events
    ON session_events (session_id, id);
CREATE TABLE IF NOT EXISTS scheduled_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    event_key TEXT NOT NULL,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (session_id, event_key)
);
CREATE INDEX IF NOT EXISTS idx_scheduled_due
    ON scheduled_events (status, due_at);
CREATE TABLE IF NOT EXISTS resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    metadata TEXT NOT NULL,
    cleanup_status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    UNIQUE (session_id, resource_type, resource_id)
);
CREATE TABLE IF NOT EXISTS world_drafts (
    draft_id TEXT PRIMARY KEY,
    owner_open_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    turn_count INTEGER NOT NULL,
    brief_json TEXT NOT NULL,
    conversation_json TEXT NOT NULL,
    last_question TEXT NULL,
    compiled_plan_json TEXT NULL,
    session_id TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_owner_status
    ON world_drafts (owner_open_id, status, updated_at);
CREATE TABLE IF NOT EXISTS llm_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_open_id TEXT NOT NULL,
    draft_id TEXT NULL,
    agent_name TEXT NOT NULL,
    purpose TEXT NOT NULL,
    model_name TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_owner_time
    ON llm_usage (owner_open_id, created_at);
CREATE INDEX IF NOT EXISTS idx_llm_draft ON llm_usage (draft_id);
CREATE TABLE IF NOT EXISTS incoming_messages (
    message_id TEXT PRIMARY KEY,
    sender_open_id TEXT NOT NULL,
    status TEXT NOT NULL,
    first_received_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_error TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_incoming_updated
    ON incoming_messages (updated_at);
CREATE TABLE IF NOT EXISTS system_roles (
    app_id TEXT NOT NULL,
    open_id TEXT NOT NULL,
    role TEXT NOT NULL,
    granted_at TEXT NOT NULL,
    PRIMARY KEY (app_id, open_id)
);
CREATE TABLE IF NOT EXISTS dialog_memory (
    app_id TEXT NOT NULL,
    open_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    messages_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT NULL,
    PRIMARY KEY (app_id, open_id, scope_key)
);
CREATE INDEX IF NOT EXISTS idx_dialog_updated ON dialog_memory (updated_at);
CREATE TABLE IF NOT EXISTS pending_interactions (
    app_id TEXT NOT NULL,
    open_id TEXT NOT NULL,
    interaction_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT NULL,
    PRIMARY KEY (app_id, open_id)
);
CREATE TABLE IF NOT EXISTS template_presets (
    preset_id TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    enabled INTEGER NOT NULL,
    catalog_json TEXT NOT NULL,
    brief_json TEXT NOT NULL,
    single_plan_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_template_catalog
    ON template_presets (enabled, deleted_at, sort_order);
"""


def create_sqlite_connection(path: str | Path) -> SQLiteConnection:
    database_path = Path(path).expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(
        database_path,
        timeout=15,
        isolation_level=None,
        check_same_thread=False,
    )
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA journal_mode=WAL")
    raw.execute("PRAGMA synchronous=NORMAL")
    raw.execute("PRAGMA foreign_keys=ON")
    raw.execute("PRAGMA busy_timeout=15000")
    raw.executescript(SQLITE_SCHEMA)
    return SQLiteConnection(raw)
