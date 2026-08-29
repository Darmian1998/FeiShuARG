from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json

import pymysql
from pymysql.connections import Connection

from .config import Settings


@dataclass(frozen=True)
class Player:
    open_id: str
    codename: str
    consented: bool


class Store:
    def __init__(
        self,
        settings: Settings | None = None,
        connection: Connection | None = None,
    ) -> None:
        self._owns_connection = connection is None
        self._settings = settings
        self._is_sqlite = bool(
            connection is None
            and settings is not None
            and getattr(settings, "db_provider", "mysql") == "sqlite"
        )
        if self._is_sqlite:
            from .sqlite_backend import create_sqlite_connection

            self.connection = create_sqlite_connection(settings.sqlite_path)
            return
        if connection is None:
            if settings is None:
                raise ValueError("连接 MySQL 时必须提供 Settings")
            connection = pymysql.connect(
                host=settings.mysql_host,
                port=settings.mysql_port,
                user=settings.mysql_user,
                password=settings.mysql_password,
                database=settings.mysql_database,
                charset="utf8mb4",
                autocommit=True,
                connect_timeout=10,
                cursorclass=pymysql.cursors.DictCursor,
                ssl={"check_hostname": False} if settings.mysql_ssl else None,
            )
        self.connection = connection
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
            CREATE TABLE IF NOT EXISTS players (
                open_id VARCHAR(128) PRIMARY KEY,
                codename VARCHAR(32) NOT NULL,
                consented BOOLEAN NOT NULL,
                joined_at DATETIME(6) NOT NULL
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id VARCHAR(32) PRIMARY KEY,
                    owner_open_id VARCHAR(128) NOT NULL,
                    title VARCHAR(128) NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    game_plan JSON NOT NULL,
                    created_at DATETIME(6) NOT NULL,
                    cleaned_at DATETIME(6) NULL
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS session_players (
                    session_id VARCHAR(32) NOT NULL,
                    open_id VARCHAR(128) NOT NULL,
                    role_id VARCHAR(64) NOT NULL,
                    current_scene VARCHAR(64) NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    assigned_at DATETIME(6) NOT NULL,
                    PRIMARY KEY (session_id, open_id),
                    INDEX idx_player_session (open_id, status, assigned_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS session_runtime (
                    session_id VARCHAR(32) PRIMARY KEY,
                    runtime_json JSON NOT NULL,
                    version INT NOT NULL,
                    updated_at DATETIME(6) NOT NULL
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS session_events (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    session_id VARCHAR(32) NOT NULL,
                    actor_open_id VARCHAR(128) NOT NULL,
                    action_token VARCHAR(128) NOT NULL,
                    event_type VARCHAR(64) NOT NULL,
                    payload_json JSON NOT NULL,
                    created_at DATETIME(6) NOT NULL,
                    UNIQUE KEY uk_session_action_token (action_token),
                    INDEX idx_session_events (session_id, id)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS scheduled_events (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    session_id VARCHAR(32) NOT NULL,
                    event_key VARCHAR(64) NOT NULL,
                    due_at DATETIME(6) NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    payload_json JSON NOT NULL,
                    attempts INT NOT NULL DEFAULT 0,
                    last_error VARCHAR(500) NULL,
                    created_at DATETIME(6) NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    UNIQUE KEY uk_session_event_key (session_id, event_key),
                    INDEX idx_scheduled_due (status, due_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS resources (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    session_id VARCHAR(32) NOT NULL,
                    resource_type VARCHAR(32) NOT NULL,
                    resource_id VARCHAR(256) NOT NULL,
                    metadata JSON NOT NULL,
                    cleanup_status VARCHAR(32) NOT NULL DEFAULT 'pending',
                    created_at DATETIME(6) NOT NULL,
                    UNIQUE KEY uk_session_resource
                        (session_id, resource_type, resource_id)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS world_drafts (
                    draft_id VARCHAR(32) PRIMARY KEY,
                    owner_open_id VARCHAR(128) NOT NULL,
                    mode VARCHAR(32) NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    turn_count INT NOT NULL,
                    brief_json JSON NOT NULL,
                    conversation_json JSON NOT NULL,
                    last_question VARCHAR(500) NULL,
                    compiled_plan_json JSON NULL,
                    session_id VARCHAR(32) NULL,
                    created_at DATETIME(6) NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    deleted_at DATETIME(6) NULL,
                    INDEX idx_owner_status (owner_open_id, status, updated_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute("SHOW COLUMNS FROM world_drafts LIKE 'compiled_plan_json'")
            if not cursor.fetchone():
                cursor.execute(
                    "ALTER TABLE world_drafts ADD COLUMN compiled_plan_json JSON NULL"
                )
            cursor.execute("SHOW COLUMNS FROM world_drafts LIKE 'session_id'")
            if not cursor.fetchone():
                cursor.execute(
                    "ALTER TABLE world_drafts ADD COLUMN session_id VARCHAR(32) NULL"
                )
            cursor.execute("SHOW COLUMNS FROM world_drafts LIKE 'deleted_at'")
            if not cursor.fetchone():
                cursor.execute(
                    "ALTER TABLE world_drafts ADD COLUMN deleted_at DATETIME(6) NULL"
                )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_usage (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    owner_open_id VARCHAR(128) NOT NULL,
                    draft_id VARCHAR(32) NULL,
                    agent_name VARCHAR(64) NOT NULL,
                    purpose VARCHAR(64) NOT NULL,
                    model_name VARCHAR(128) NOT NULL,
                    input_tokens INT NOT NULL,
                    output_tokens INT NOT NULL,
                    total_tokens INT NOT NULL,
                    created_at DATETIME(6) NOT NULL,
                    INDEX idx_llm_owner_time (owner_open_id, created_at),
                    INDEX idx_llm_draft (draft_id)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS incoming_messages (
                    message_id VARCHAR(128) PRIMARY KEY,
                    sender_open_id VARCHAR(128) NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    first_received_at DATETIME(6) NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    last_error VARCHAR(500) NULL,
                    INDEX idx_incoming_updated (updated_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS system_roles (
                    app_id VARCHAR(64) NOT NULL,
                    open_id VARCHAR(128) NOT NULL,
                    role VARCHAR(32) NOT NULL,
                    granted_at DATETIME(6) NOT NULL,
                    PRIMARY KEY (app_id, open_id)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS dialog_memory (
                    app_id VARCHAR(64) NOT NULL,
                    open_id VARCHAR(128) NOT NULL,
                    scope_key VARCHAR(128) NOT NULL,
                    messages_json JSON NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    deleted_at DATETIME(6) NULL,
                    PRIMARY KEY (app_id, open_id, scope_key),
                    INDEX idx_dialog_updated (updated_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_interactions (
                    app_id VARCHAR(64) NOT NULL,
                    open_id VARCHAR(128) NOT NULL,
                    interaction_type VARCHAR(64) NOT NULL,
                    payload_json JSON NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    deleted_at DATETIME(6) NULL,
                    PRIMARY KEY (app_id, open_id)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS template_presets (
                    preset_id VARCHAR(64) PRIMARY KEY,
                    version VARCHAR(16) NOT NULL,
                    sort_order INT NOT NULL,
                    enabled BOOLEAN NOT NULL,
                    catalog_json JSON NOT NULL,
                    brief_json JSON NOT NULL,
                    single_plan_json JSON NOT NULL,
                    created_at DATETIME(6) NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    deleted_at DATETIME(6) NULL,
                    INDEX idx_template_catalog (enabled, deleted_at, sort_order)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                """
            )
            cursor.execute("SHOW COLUMNS FROM dialog_memory LIKE 'deleted_at'")
            if not cursor.fetchone():
                cursor.execute(
                    "ALTER TABLE dialog_memory ADD COLUMN deleted_at DATETIME(6) NULL"
                )
            cursor.execute("SHOW COLUMNS FROM pending_interactions LIKE 'deleted_at'")
            if not cursor.fetchone():
                cursor.execute(
                    "ALTER TABLE pending_interactions ADD COLUMN deleted_at DATETIME(6) NULL"
                )

    def ensure_connection(self) -> None:
        if getattr(self, "_is_sqlite", False):
            return
        if not self._owns_connection:
            return
        self.connection.ping(reconnect=True)

    def sync_template_presets(self, records: list[dict]) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.connection.cursor() as cursor:
            for record in records:
                cursor.execute(
                    """
                    INSERT INTO template_presets
                        (preset_id, version, sort_order, enabled, catalog_json,
                         brief_json, single_plan_json, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        version = VALUES(version),
                        sort_order = VALUES(sort_order),
                        enabled = VALUES(enabled),
                        catalog_json = VALUES(catalog_json),
                        brief_json = VALUES(brief_json),
                        single_plan_json = VALUES(single_plan_json),
                        updated_at = VALUES(updated_at),
                        deleted_at = NULL
                    """,
                    (
                        record["preset_id"],
                        record["version"],
                        record["sort_order"],
                        bool(record["enabled"]),
                        json.dumps(record["catalog_json"], ensure_ascii=False),
                        json.dumps(record["brief_json"], ensure_ascii=False),
                        json.dumps(record["single_plan_json"], ensure_ascii=False),
                        now,
                        now,
                    ),
                )

    def available_template_presets(self) -> list[dict]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT preset_id, version, sort_order, enabled, catalog_json,
                       brief_json, single_plan_json
                FROM template_presets
                WHERE enabled = 1 AND deleted_at IS NULL
                ORDER BY sort_order
                """
            )
            rows = list(cursor.fetchall())
        for row in rows:
            for field in ("catalog_json", "brief_json", "single_plan_json"):
                if isinstance(row[field], str):
                    row[field] = json.loads(row[field])
        return rows

    def template_preset(self, preset_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT preset_id, version, sort_order, enabled, catalog_json,
                       brief_json, single_plan_json
                FROM template_presets
                WHERE preset_id = %s AND enabled = 1 AND deleted_at IS NULL
                """,
                (preset_id,),
            )
            row = cursor.fetchone()
        if not row:
            return None
        for field in ("catalog_json", "brief_json", "single_plan_json"):
            if isinstance(row[field], str):
                row[field] = json.loads(row[field])
        return row

    def set_pending_interaction(
        self,
        app_id: str,
        open_id: str,
        interaction_type: str,
        payload: dict | None = None,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO pending_interactions
                    (app_id, open_id, interaction_type, payload_json, updated_at)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    interaction_type = VALUES(interaction_type),
                    payload_json = VALUES(payload_json),
                    updated_at = VALUES(updated_at),
                    deleted_at = NULL
                """,
                (
                    app_id,
                    open_id,
                    interaction_type,
                    json.dumps(payload or {}, ensure_ascii=False),
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )

    def pending_interaction(self, app_id: str, open_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT interaction_type, payload_json, updated_at
                FROM pending_interactions
                WHERE app_id = %s AND open_id = %s AND deleted_at IS NULL
                """,
                (app_id, open_id),
            )
            row = cursor.fetchone()
        if not row:
            return None
        if isinstance(row["payload_json"], str):
            row["payload_json"] = json.loads(row["payload_json"])
        return row

    def clear_pending_interaction(self, app_id: str, open_id: str) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE pending_interactions SET deleted_at = %s
                WHERE app_id = %s AND open_id = %s AND deleted_at IS NULL
                """,
                (datetime.now(UTC).replace(tzinfo=None), app_id, open_id),
            )

    def dialog_memory(
        self,
        app_id: str,
        open_id: str,
        scope_key: str,
        *,
        max_messages: int | None = None,
    ) -> list[dict[str, str]]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT messages_json FROM dialog_memory
                WHERE app_id = %s AND open_id = %s AND scope_key = %s
                  AND deleted_at IS NULL
                """,
                (app_id, open_id, scope_key),
            )
            row = cursor.fetchone()
        if not row:
            return []
        messages = row["messages_json"]
        if isinstance(messages, str):
            messages = json.loads(messages)
        return list(messages[-max_messages:] if max_messages else messages)

    def clear_dialog_memory(
        self,
        app_id: str,
        open_id: str,
        scope_key: str | None = None,
    ) -> int:
        now = datetime.now(UTC).replace(tzinfo=None)
        scope_clause = " AND scope_key = %s" if scope_key else ""
        params = (
            (now, app_id, open_id, scope_key)
            if scope_key
            else (now, app_id, open_id)
        )
        with self.connection.cursor() as cursor:
            count = cursor.execute(
                f"""
                UPDATE dialog_memory SET deleted_at = %s
                WHERE app_id = %s AND open_id = %s
                  AND deleted_at IS NULL{scope_clause}
                """,
                params,
            )
        return int(count)

    def append_dialog_turn(
        self,
        app_id: str,
        open_id: str,
        scope_key: str,
        user_text: str,
        assistant_text: str,
        *,
        intent: str | None = None,
        max_storage_chars: int = 64000,
    ) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        self.connection.begin()
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT messages_json FROM dialog_memory
                    WHERE app_id = %s AND open_id = %s AND scope_key = %s
                      AND deleted_at IS NULL
                    FOR UPDATE
                    """,
                    (app_id, open_id, scope_key),
                )
                row = cursor.fetchone()
                messages = row["messages_json"] if row else []
                if isinstance(messages, str):
                    messages = json.loads(messages)
                messages.extend(
                    [
                        {"role": "user", "content": user_text.strip()[:800]},
                        {
                            "role": "assistant",
                            "content": assistant_text.strip()[:800],
                            **({"intent": intent} if intent else {}),
                        },
                    ]
                )
                if sum(len(item.get("content", "")) for item in messages) > max_storage_chars:
                    pinned_indexes: set[int] = set()
                    for index, item in enumerate(messages):
                        if item.get("intent"):
                            pinned_indexes.add(index)
                            if index > 0:
                                pinned_indexes.add(index - 1)
                    kept_indexes = set(pinned_indexes)
                    used_chars = sum(
                        len(messages[index].get("content", ""))
                        for index in kept_indexes
                    )
                    for index in range(len(messages) - 1, -1, -1):
                        if index in kept_indexes:
                            continue
                        size = len(messages[index].get("content", ""))
                        if used_chars + size > max_storage_chars:
                            continue
                        kept_indexes.add(index)
                        used_chars += size
                    messages = [
                        item
                        for index, item in enumerate(messages)
                        if index in kept_indexes
                    ]
                cursor.execute(
                    """
                    INSERT INTO dialog_memory
                        (app_id, open_id, scope_key, messages_json, updated_at)
                    VALUES (%s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        messages_json = VALUES(messages_json),
                        updated_at = VALUES(updated_at),
                        deleted_at = NULL
                    """,
                    (
                        app_id,
                        open_id,
                        scope_key,
                        json.dumps(messages, ensure_ascii=False),
                        now,
                    ),
                )
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def grant_system_role(self, app_id: str, open_id: str, role: str) -> None:
        if role not in {"admin", "user"}:
            raise ValueError("不支持的系统角色")
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO system_roles (app_id, open_id, role, granted_at)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    role = VALUES(role), granted_at = VALUES(granted_at)
                """,
                (
                    app_id,
                    open_id,
                    role,
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )

    def system_role(self, app_id: str, open_id: str) -> str:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT role FROM system_roles
                WHERE app_id = %s AND open_id = %s
                """,
                (app_id, open_id),
            )
            row = cursor.fetchone()
        return row["role"] if row else "user"

    def system_status_summary(self) -> dict[str, int]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM sessions
                     WHERE status IN ('deploying', 'running', 'finished', 'cleanup_failed'))
                        AS active_sessions,
                    (SELECT COUNT(*) FROM world_drafts
                     WHERE status IN ('collecting', 'ready') AND deleted_at IS NULL) AS active_drafts,
                    (SELECT COUNT(*) FROM incoming_messages
                     WHERE status = 'failed') AS failed_messages,
                    (SELECT COUNT(*) FROM resources
                     WHERE cleanup_status = 'failed') AS failed_resources
                """
            )
            row = cursor.fetchone()
        return {key: int(value or 0) for key, value in row.items()}

    def claim_incoming_message(self, message_id: str, sender_open_id: str) -> bool:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.connection.cursor() as cursor:
            inserted = cursor.execute(
                """
                INSERT IGNORE INTO incoming_messages
                    (message_id, sender_open_id, status, first_received_at, updated_at)
                VALUES (%s, %s, 'processing', %s, %s)
                """,
                (message_id, sender_open_id, now, now),
            )
            if inserted:
                return True
            reclaimed = cursor.execute(
                """
                UPDATE incoming_messages
                SET status = 'processing', updated_at = %s, last_error = NULL
                WHERE message_id = %s
                  AND (
                      status = 'failed'
                      OR (status = 'processing' AND updated_at < %s)
                  )
                """,
                (now, message_id, now - timedelta(minutes=5)),
            )
        return bool(reclaimed)

    def complete_incoming_message(self, message_id: str) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE incoming_messages
                SET status = 'completed', updated_at = %s, last_error = NULL
                WHERE message_id = %s
                """,
                (datetime.now(UTC).replace(tzinfo=None), message_id),
            )

    def fail_incoming_message(self, message_id: str, error: str) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE incoming_messages
                SET status = 'failed', updated_at = %s, last_error = %s
                WHERE message_id = %s
                """,
                (
                    datetime.now(UTC).replace(tzinfo=None),
                    error[:500],
                    message_id,
                ),
            )

    def register_player(self, open_id: str, codename: str) -> Player:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
            INSERT INTO players (open_id, codename, consented, joined_at)
            VALUES (%s, %s, 1, %s)
            ON DUPLICATE KEY UPDATE
                codename = VALUES(codename),
                consented = 1,
                joined_at = VALUES(joined_at)
                """,
                (open_id, codename, datetime.now(UTC).replace(tzinfo=None)),
            )
        return Player(open_id=open_id, codename=codename, consented=True)

    def latest_consented_player(self) -> Player | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT open_id, codename, consented
                FROM players
                WHERE consented = 1
                ORDER BY joined_at DESC
                LIMIT 1
                """
            )
            row = cursor.fetchone()
        if not row:
            return None
        return Player(
            open_id=row["open_id"],
            codename=row["codename"],
            consented=bool(row["consented"]),
        )

    def consented_players(self, limit: int = 6) -> list[Player]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT open_id, codename, consented
                FROM players
                WHERE consented = 1
                ORDER BY joined_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = cursor.fetchall()
        return [
            Player(
                open_id=row["open_id"],
                codename=row["codename"],
                consented=bool(row["consented"]),
            )
            for row in rows
        ]

    def create_session(
        self, session_id: str, owner_open_id: str, title: str, game_plan: dict
    ) -> None:
        # The persisted owner is the human organizer and resource owner. They also
        # join session_players as a normal player; the AI Agent hosts the game.
        now = datetime.now(UTC).replace(tzinfo=None)
        runtime = self._initial_runtime_state(game_plan)
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO sessions
                    (session_id, owner_open_id, title, status, game_plan, created_at)
                VALUES (%s, %s, %s, 'deploying', %s, %s)
                """,
                (
                    session_id,
                    owner_open_id,
                    title,
                    json.dumps(game_plan, ensure_ascii=False),
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO session_runtime
                    (session_id, runtime_json, version, updated_at)
                VALUES (%s, %s, 0, %s)
                """,
                (
                    session_id,
                    json.dumps(runtime, ensure_ascii=False),
                    now,
                ),
            )

    @staticmethod
    def _initial_runtime_state(game_plan: dict) -> dict:
        roles = list(game_plan.get("roles") or [])
        known_by_role = {str(role["id"]): [] for role in roles}
        public_clues: list[str] = []
        for clue in game_plan.get("clues") or []:
            clue_id = str(clue["id"])
            if clue.get("public"):
                public_clues.append(clue_id)
            owner = clue.get("initial_owner_role")
            if owner:
                known_by_role.setdefault(str(owner), []).append(clue_id)
        return {
            "state_variables": dict(game_plan.get("state_variables") or {}),
            "known_clues_by_role": known_by_role,
            "committed_clue_ids": list(public_clues),
            "public_clue_ids": public_clues,
            "completed_timed_events": [],
        }

    def ensure_session_runtime(
        self,
        session_id: str,
        game_plan: dict,
    ) -> dict:
        snapshot = self.session_runtime_snapshot(session_id, create=False)
        if snapshot is not None:
            return snapshot
        now = datetime.now(UTC).replace(tzinfo=None)
        runtime = self._initial_runtime_state(game_plan)
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT IGNORE INTO session_runtime
                    (session_id, runtime_json, version, updated_at)
                VALUES (%s, %s, 0, %s)
                """,
                (session_id, json.dumps(runtime, ensure_ascii=False), now),
            )
        return self.session_runtime_snapshot(session_id, create=False) or {
            "session_id": session_id,
            "runtime_json": runtime,
            "version": 0,
        }

    def reset_session_for_replay(
        self,
        session_id: str,
        owner_open_id: str,
    ) -> dict:
        """Reset authoritative gameplay state without touching Feishu resources."""
        now = datetime.now(UTC).replace(tzinfo=None)
        self.connection.begin()
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT game_plan FROM sessions
                    WHERE session_id = %s AND owner_open_id = %s
                    FOR UPDATE
                    """,
                    (session_id, owner_open_id),
                )
                session = cursor.fetchone()
                if session is None:
                    raise RuntimeError("没有找到可以重新开始的单人游戏")
                game_plan = session["game_plan"]
                if isinstance(game_plan, str):
                    game_plan = json.loads(game_plan)
                runtime = self._initial_runtime_state(game_plan)
                cursor.execute(
                    """
                    SELECT version FROM session_runtime
                    WHERE session_id = %s FOR UPDATE
                    """,
                    (session_id,),
                )
                snapshot = cursor.fetchone()
                previous_version = int(snapshot["version"] if snapshot else 0)
                next_version = previous_version + 1
                if snapshot is None:
                    cursor.execute(
                        """
                        INSERT INTO session_runtime
                            (session_id, runtime_json, version, updated_at)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            session_id,
                            json.dumps(runtime, ensure_ascii=False),
                            next_version,
                            now,
                        ),
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE session_runtime
                        SET runtime_json = %s, version = %s, updated_at = %s
                        WHERE session_id = %s
                        """,
                        (
                            json.dumps(runtime, ensure_ascii=False),
                            next_version,
                            now,
                            session_id,
                        ),
                    )
                cursor.execute(
                    "DELETE FROM scheduled_events WHERE session_id = %s",
                    (session_id,),
                )
                opening_scene = str(game_plan["presentation"]["scene_id"])
                cursor.execute(
                    """
                    UPDATE session_players
                    SET current_scene = %s, status = 'active'
                    WHERE session_id = %s
                    """,
                    (opening_scene, session_id),
                )
                cursor.execute(
                    """
                    UPDATE sessions
                    SET status = 'running', cleaned_at = NULL
                    WHERE session_id = %s
                    """,
                    (session_id,),
                )
                cursor.execute(
                    """
                    INSERT INTO session_events
                        (session_id, actor_open_id, action_token,
                         event_type, payload_json, created_at)
                    VALUES (%s, %s, %s, 'session_restarted', %s, %s)
                    """,
                    (
                        session_id,
                        owner_open_id,
                        f"restart:{session_id}:{next_version}",
                        json.dumps(
                            {
                                "previous_version": previous_version,
                                "new_version": next_version,
                            },
                            ensure_ascii=False,
                        ),
                        now,
                    ),
                )
            self.connection.commit()
            return {
                "runtime_json": runtime,
                "version": next_version,
            }
        except Exception:
            self.connection.rollback()
            raise

    def session_runtime_snapshot(
        self,
        session_id: str,
        *,
        create: bool = True,
    ) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT session_id, runtime_json, version, updated_at
                FROM session_runtime
                WHERE session_id = %s
                """,
                (session_id,),
            )
            row = cursor.fetchone()
        if row is None and create:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    "SELECT game_plan FROM sessions WHERE session_id = %s",
                    (session_id,),
                )
                session = cursor.fetchone()
            if session is None:
                return None
            game_plan = session["game_plan"]
            if isinstance(game_plan, str):
                game_plan = json.loads(game_plan)
            return self.ensure_session_runtime(session_id, game_plan)
        if row and isinstance(row["runtime_json"], str):
            row["runtime_json"] = json.loads(row["runtime_json"])
        return row

    def commit_session_runtime_event(
        self,
        *,
        session_id: str,
        actor_open_id: str,
        action_token: str,
        event_type: str,
        payload: dict,
        runtime: dict,
        expected_version: int,
        schedules: list[dict] | None = None,
    ) -> bool:
        now = datetime.now(UTC).replace(tzinfo=None)
        self.connection.begin()
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id FROM session_events
                    WHERE action_token = %s
                    FOR UPDATE
                    """,
                    (action_token,),
                )
                if cursor.fetchone() is not None:
                    self.connection.rollback()
                    return False
                affected = cursor.execute(
                    """
                    UPDATE session_runtime
                    SET runtime_json = %s, version = version + 1, updated_at = %s
                    WHERE session_id = %s AND version = %s
                    """,
                    (
                        json.dumps(runtime, ensure_ascii=False),
                        now,
                        session_id,
                        expected_version,
                    ),
                )
                if affected != 1:
                    raise RuntimeError("游戏状态已经变化，请按最新状态重试动作")
                cursor.execute(
                    """
                    INSERT INTO session_events
                        (session_id, actor_open_id, action_token,
                         event_type, payload_json, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        session_id,
                        actor_open_id,
                        action_token,
                        event_type,
                        json.dumps(payload, ensure_ascii=False),
                        now,
                    ),
                )
                for schedule in schedules or []:
                    cursor.execute(
                        """
                        INSERT IGNORE INTO scheduled_events
                            (session_id, event_key, due_at, status,
                             payload_json, attempts, created_at, updated_at)
                        VALUES (%s, %s, %s, 'pending', %s, 0, %s, %s)
                        """,
                        (
                            session_id,
                            schedule["event_key"],
                            schedule["due_at"],
                            json.dumps(schedule.get("payload") or {}, ensure_ascii=False),
                            now,
                            now,
                        ),
                    )
            self.connection.commit()
            return True
        except Exception:
            self.connection.rollback()
            raise

    def claim_due_scheduled_event(self) -> dict | None:
        now = datetime.now(UTC).replace(tzinfo=None)
        self.connection.begin()
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, session_id, event_key, due_at, payload_json, attempts
                    FROM scheduled_events
                    WHERE status IN ('pending', 'retry') AND due_at <= %s
                    ORDER BY due_at, id
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (now,),
                )
                row = cursor.fetchone()
                if row is None:
                    self.connection.commit()
                    return None
                affected = cursor.execute(
                    """
                    UPDATE scheduled_events
                    SET status = 'processing', attempts = attempts + 1,
                        updated_at = %s, last_error = NULL
                    WHERE id = %s AND status IN ('pending', 'retry')
                    """,
                    (now, row["id"]),
                )
                if affected != 1:
                    self.connection.rollback()
                    return None
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise
        if isinstance(row["payload_json"], str):
            row["payload_json"] = json.loads(row["payload_json"])
        return row

    def postpone_pending_scheduled_events(
        self,
        session_id: str,
        *,
        idle_minutes: int = 3,
    ) -> int:
        """Re-arm pending story pulses from the player's latest activity."""
        now = datetime.now(UTC).replace(tzinfo=None)
        due_at = now + timedelta(minutes=max(1, idle_minutes))
        with self.connection.cursor() as cursor:
            return cursor.execute(
                """
                UPDATE scheduled_events
                SET due_at = %s, status = 'pending', updated_at = %s,
                    last_error = NULL
                WHERE session_id = %s
                  AND status IN ('pending', 'retry', 'processing')
                """,
                (due_at, now, session_id),
            )

    def cancel_pending_scheduled_events(self, session_id: str) -> int:
        """Cancel obsolete inactivity pulses after the story has advanced."""
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.connection.cursor() as cursor:
            return cursor.execute(
                """
                UPDATE scheduled_events
                SET status = 'cancelled', updated_at = %s, last_error = NULL
                WHERE session_id = %s
                  AND status IN ('pending', 'retry', 'processing')
                """,
                (now, session_id),
            )

    def scheduled_event_claim_is_current(self, event_id: int) -> bool:
        """Return false when player activity re-armed a claimed timer."""
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id FROM scheduled_events
                WHERE id = %s AND status = 'processing' AND due_at <= %s
                """,
                (event_id, now),
            )
            return cursor.fetchone() is not None

    def finish_scheduled_event(
        self,
        event_id: int,
        *,
        success: bool,
        error: str | None = None,
    ) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.connection.cursor() as cursor:
            if success:
                cursor.execute(
                    """
                    UPDATE scheduled_events
                    SET status = 'completed', last_error = NULL, updated_at = %s
                    WHERE id = %s
                    """,
                    (now, event_id),
                )
            else:
                cursor.execute(
                    """
                    UPDATE scheduled_events
                    SET status = 'retry', last_error = %s,
                        due_at = %s, updated_at = %s
                    WHERE id = %s
                    """,
                    (
                        (error or "")[:500] or None,
                        now + timedelta(seconds=30),
                        now,
                        event_id,
                    ),
                )

    def active_session_players(self, session_id: str) -> list[dict]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT open_id, role_id, current_scene, status
                FROM session_players
                WHERE session_id = %s AND status = 'active'
                ORDER BY assigned_at
                """,
                (session_id,),
            )
            return list(cursor.fetchall())

    def set_session_status(self, session_id: str, status: str) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE sessions SET status = %s WHERE session_id = %s",
                (status, session_id),
            )

    def session_by_id(self, session_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT session_id, owner_open_id, title, status, game_plan,
                       created_at, cleaned_at
                FROM sessions
                WHERE session_id = %s
                """,
                (session_id,),
            )
            row = cursor.fetchone()
        if row and isinstance(row["game_plan"], str):
            row["game_plan"] = json.loads(row["game_plan"])
        return row

    def assign_session_player(
        self,
        session_id: str,
        open_id: str,
        role_id: str,
        current_scene: str,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO session_players
                    (session_id, open_id, role_id, current_scene, status, assigned_at)
                VALUES (%s, %s, %s, %s, 'active', %s)
                ON DUPLICATE KEY UPDATE
                    role_id = VALUES(role_id),
                    current_scene = VALUES(current_scene),
                    status = 'active'
                """,
                (
                    session_id,
                    open_id,
                    role_id,
                    current_scene,
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )

    def update_player_scene(
        self,
        session_id: str,
        open_id: str,
        current_scene: str,
    ) -> None:
        with self.connection.cursor() as cursor:
            affected = cursor.execute(
                """
                UPDATE session_players
                SET current_scene = %s
                WHERE session_id = %s AND open_id = %s AND status = 'active'
                """,
                (current_scene, session_id, open_id),
            )
        if affected != 1:
            raise RuntimeError("更新玩家场景失败：玩家不在当前运行中的游戏")

    def private_scene_context(self, open_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT s.session_id, s.owner_open_id, s.title,
                       s.status AS session_status, s.game_plan,
                       sp.role_id, sp.current_scene
                FROM session_players sp
                JOIN sessions s ON s.session_id = sp.session_id
                WHERE sp.open_id = %s
                  AND sp.status = 'active'
                  AND s.status = 'running'
                ORDER BY sp.assigned_at DESC
                LIMIT 1
                """,
                (open_id,),
            )
            row = cursor.fetchone()
        if not row:
            return None
        if isinstance(row["game_plan"], str):
            row["game_plan"] = json.loads(row["game_plan"])
        runtime = self.ensure_session_runtime(
            row["session_id"],
            row["game_plan"],
        )
        row["runtime"] = runtime["runtime_json"]
        row["runtime_version"] = int(runtime["version"])
        return row

    def group_scene_context(self, chat_id: str, open_id: str) -> dict | None:
        """Return gameplay context only when this sender belongs to this game chat."""
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT s.session_id, s.owner_open_id, s.title,
                       s.status AS session_status, s.game_plan,
                       sp.role_id, sp.current_scene
                FROM resources r
                JOIN sessions s ON s.session_id = r.session_id
                JOIN session_players sp ON sp.session_id = s.session_id
                WHERE r.resource_type = 'chat'
                  AND r.resource_id = %s
                  AND r.cleanup_status != 'cleaned'
                  AND sp.open_id = %s
                  AND sp.status = 'active'
                  AND s.status = 'running'
                ORDER BY sp.assigned_at DESC
                LIMIT 1
                """,
                (chat_id, open_id),
            )
            row = cursor.fetchone()
        if not row:
            return None
        if isinstance(row["game_plan"], str):
            row["game_plan"] = json.loads(row["game_plan"])
        runtime = self.ensure_session_runtime(
            row["session_id"],
            row["game_plan"],
        )
        row["runtime"] = runtime["runtime_json"]
        row["runtime_version"] = int(runtime["version"])
        return row

    def finished_group_context(self, chat_id: str, open_id: str) -> dict | None:
        """Return minimal context for a finished game chat awaiting cleanup."""
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT s.session_id, s.title, s.status AS session_status
                FROM resources r
                JOIN sessions s ON s.session_id = r.session_id
                JOIN session_players sp ON sp.session_id = s.session_id
                WHERE r.resource_type = 'chat'
                  AND r.resource_id = %s
                  AND r.cleanup_status != 'cleaned'
                  AND sp.open_id = %s
                  AND s.status = 'finished'
                ORDER BY sp.assigned_at DESC
                LIMIT 1
                """,
                (chat_id, open_id),
            )
            return cursor.fetchone()

    def lifecycle_session_context(self, open_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT s.session_id, s.owner_open_id, s.title,
                       s.status AS session_status, s.game_plan,
                       sp.status AS participant_status
                FROM session_players sp
                JOIN sessions s ON s.session_id = sp.session_id
                WHERE sp.open_id = %s
                  AND sp.status IN ('active', 'leaving', 'agent_controlled')
                  AND s.status IN ('deploying', 'running', 'finished', 'cleanup_failed')
                ORDER BY sp.assigned_at DESC
                LIMIT 1
                """,
                (open_id,),
            )
            row = cursor.fetchone()
        return row

    def begin_player_exit(self, open_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT s.session_id, s.title, s.owner_open_id,
                       sp.role_id, sp.status AS player_status
                FROM session_players sp
                JOIN sessions s ON s.session_id = sp.session_id
                WHERE sp.open_id = %s
                  AND sp.status IN ('active', 'leaving')
                  AND s.status = 'running'
                ORDER BY sp.assigned_at DESC
                LIMIT 1
                """,
                (open_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            cursor.execute(
                """
                UPDATE session_players
                SET status = 'leaving'
                WHERE session_id = %s AND open_id = %s
                  AND status IN ('active', 'leaving')
                """,
                (row["session_id"], open_id),
            )
        return row

    def finish_player_exit(self, session_id: str, open_id: str) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE session_players
                SET status = 'agent_controlled'
                WHERE session_id = %s AND open_id = %s AND status = 'leaving'
                """,
                (session_id, open_id),
            )

    def record_resource(
        self,
        session_id: str,
        resource_type: str,
        resource_id: str,
        metadata: dict | None = None,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO resources
                    (session_id, resource_type, resource_id, metadata, created_at)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE metadata = VALUES(metadata)
                """,
                (
                    session_id,
                    resource_type,
                    resource_id,
                    json.dumps(metadata or {}, ensure_ascii=False),
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )

    def latest_running_session(self, owner_open_id: str | None = None) -> dict | None:
        owner_clause = " AND owner_open_id = %s" if owner_open_id else ""
        params = (owner_open_id,) if owner_open_id else ()
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT session_id, owner_open_id, title, status
                FROM sessions
                WHERE status IN ('deploying', 'running', 'finished', 'cleanup_failed')
                {owner_clause}
                ORDER BY created_at DESC
                LIMIT 1
                """,
                params,
            )
            return cursor.fetchone()

    def latest_creation_conflict(self, owner_open_id: str) -> dict | None:
        """Return only a session that makes a concurrent new deployment unsafe.

        Finished games may retain their groups and documents and therefore do not
        block creation. cleanup_failed remains a conflict until its partial cleanup
        is resolved.
        """
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT session_id, owner_open_id, title, status
                FROM sessions
                WHERE owner_open_id = %s
                  AND status IN ('deploying', 'running', 'cleanup_failed')
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (owner_open_id,),
            )
            return cursor.fetchone()

    def latest_session_for_owner(self, owner_open_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT session_id, owner_open_id, title, status, game_plan,
                       created_at, cleaned_at
                FROM sessions
                WHERE owner_open_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (owner_open_id,),
            )
            row = cursor.fetchone()
        if row and isinstance(row["game_plan"], str):
            row["game_plan"] = json.loads(row["game_plan"])
        return row

    def all_sessions_for_owner(
        self,
        owner_open_id: str,
        *,
        limit: int = 1000,
    ) -> list[dict]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT session_id, owner_open_id, title, status, game_plan,
                       created_at, cleaned_at
                FROM sessions
                WHERE owner_open_id = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (owner_open_id, limit),
            )
            rows = list(cursor.fetchall())
        for row in rows:
            if isinstance(row.get("game_plan"), str):
                row["game_plan"] = json.loads(row["game_plan"])
        return rows

    def finished_sessions_for_owner(
        self,
        owner_open_id: str,
        *,
        limit: int = 20,
    ) -> list[dict]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT session_id, owner_open_id, title, status, game_plan,
                       created_at, cleaned_at
                FROM sessions
                WHERE owner_open_id = %s AND status = 'finished'
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (owner_open_id, limit),
            )
            rows = list(cursor.fetchall())
        for row in rows:
            if isinstance(row.get("game_plan"), str):
                row["game_plan"] = json.loads(row["game_plan"])
        return rows

    def world_draft_for_session(self, session_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT draft_id, owner_open_id, mode, status, turn_count,
                       brief_json, conversation_json, last_question,
                       compiled_plan_json, session_id
                FROM world_drafts
                WHERE session_id = %s AND deleted_at IS NULL
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (session_id,),
            )
            row = cursor.fetchone()
        if not row:
            return None
        for field in ("brief_json", "conversation_json", "compiled_plan_json"):
            if isinstance(row.get(field), str):
                row[field] = json.loads(row[field])
        return row

    def session_resources(self, session_id: str) -> list[dict]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, resource_type, resource_id, metadata, cleanup_status
                FROM resources
                WHERE session_id = %s
                ORDER BY id DESC
                """,
                (session_id,),
            )
            return list(cursor.fetchall())

    def transfer_replay_resources(
        self,
        source_session_id: str,
        target_session_id: str,
    ) -> int:
        """Move reusable compiled assets to a fresh Session without recreating them."""
        with self.connection.cursor() as cursor:
            return cursor.execute(
                """
                UPDATE resources
                SET session_id = %s
                WHERE session_id = %s
                  AND cleanup_status = 'pending'
                  AND resource_type IN (
                      'scene_image_asset', 'npc_audio_asset',
                      'docx', 'doc_permission'
                  )
                """,
                (target_session_id, source_session_id),
            )

    def mark_session_restarted(self, session_id: str) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE sessions SET status = 'restarted', cleaned_at = %s
                WHERE session_id = %s
                """,
                (now, session_id),
            )
            cursor.execute(
                """
                UPDATE session_players SET status = 'inactive'
                WHERE session_id = %s
                """,
                (session_id,),
            )

    def mark_resource_cleaned(self, resource_id: int, status: str) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE resources SET cleanup_status = %s WHERE id = %s",
                (status, resource_id),
            )

    def mark_session_cleaned(self, session_id: str, status: str = "cleaned") -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE sessions SET status = %s, cleaned_at = %s
                WHERE session_id = %s
                """,
                (status, datetime.now(UTC).replace(tzinfo=None), session_id),
            )
            cursor.execute(
                "UPDATE session_players SET status = 'inactive' WHERE session_id = %s",
                (session_id,),
            )

    def create_world_draft(
        self,
        draft_id: str,
        owner_open_id: str,
        mode: str,
        brief: dict,
        conversation: list[dict] | None = None,
    ) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.connection.cursor() as cursor:
            cursor.execute(
                "UPDATE world_drafts SET status = 'cancelled', updated_at = %s "
                "WHERE owner_open_id = %s AND status IN ('collecting', 'ready') "
                "AND deleted_at IS NULL",
                (now, owner_open_id),
            )
            cursor.execute(
                """
                INSERT INTO world_drafts
                    (draft_id, owner_open_id, mode, status, turn_count,
                     brief_json, conversation_json, created_at, updated_at)
                VALUES (%s, %s, %s, 'collecting', 0, %s, %s, %s, %s)
                """,
                (
                    draft_id,
                    owner_open_id,
                    mode,
                    json.dumps(brief, ensure_ascii=False),
                    json.dumps(conversation or [], ensure_ascii=False),
                    now,
                    now,
                ),
            )

    def active_world_draft(self, owner_open_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT draft_id, owner_open_id, mode, status, turn_count,
                       brief_json, conversation_json, last_question
                FROM world_drafts
                WHERE owner_open_id = %s AND status IN ('collecting', 'ready')
                  AND deleted_at IS NULL
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (owner_open_id,),
            )
            row = cursor.fetchone()
        if not row:
            return None
        for field in ("brief_json", "conversation_json"):
            if isinstance(row[field], str):
                row[field] = json.loads(row[field])
        return row

    def ready_world_draft(self, owner_open_id: str) -> dict | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT draft_id, owner_open_id, mode, status, turn_count,
                       brief_json, conversation_json, compiled_plan_json, session_id
                FROM world_drafts
                WHERE owner_open_id = %s AND status = 'ready'
                  AND deleted_at IS NULL
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (owner_open_id,),
            )
            row = cursor.fetchone()
        if not row:
            return None
        for field in ("brief_json", "conversation_json", "compiled_plan_json"):
            if row.get(field) is not None and isinstance(row[field], str):
                row[field] = json.loads(row[field])
        return row

    def update_world_draft(
        self,
        draft_id: str,
        *,
        status: str,
        turn_count: int,
        brief: dict,
        conversation: list[dict],
        last_question: str | None,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE world_drafts
                SET status = %s,
                    turn_count = %s,
                    brief_json = %s,
                    conversation_json = %s,
                    last_question = %s,
                    updated_at = %s
                WHERE draft_id = %s AND deleted_at IS NULL
                """,
                (
                    status,
                    turn_count,
                    json.dumps(brief, ensure_ascii=False),
                    json.dumps(conversation, ensure_ascii=False),
                    last_question,
                    datetime.now(UTC).replace(tzinfo=None),
                    draft_id,
                ),
            )

    def cancel_world_drafts(self, owner_open_id: str) -> int:
        with self.connection.cursor() as cursor:
            affected = cursor.execute(
                """
                UPDATE world_drafts
                SET status = 'cancelled', updated_at = %s
                WHERE owner_open_id = %s AND status IN ('collecting', 'ready')
                  AND deleted_at IS NULL
                """,
                (datetime.now(UTC).replace(tzinfo=None), owner_open_id),
            )
        return int(affected)

    def record_llm_usage(
        self,
        *,
        owner_open_id: str,
        draft_id: str | None,
        agent_name: str,
        purpose: str,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO llm_usage
                    (owner_open_id, draft_id, agent_name, purpose, model_name,
                     input_tokens, output_tokens, total_tokens, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    owner_open_id,
                    draft_id,
                    agent_name,
                    purpose,
                    model_name,
                    input_tokens,
                    output_tokens,
                    total_tokens,
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )

    def draft_llm_tokens(self, draft_id: str) -> int:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COALESCE(SUM(total_tokens), 0) AS total
                FROM llm_usage
                WHERE draft_id = %s
                  AND purpose != 'external_lore_search'
                """,
                (draft_id,),
            )
            row = cursor.fetchone()
        return int(row["total"] if row else 0)

    def mark_world_draft_deployed(
        self, draft_id: str, plan: dict, session_id: str
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE world_drafts
                SET status = 'deployed',
                    compiled_plan_json = %s,
                    session_id = %s,
                    updated_at = %s
                WHERE draft_id = %s AND status = 'ready' AND deleted_at IS NULL
                """,
                (
                    json.dumps(plan, ensure_ascii=False),
                    session_id,
                    datetime.now(UTC).replace(tzinfo=None),
                    draft_id,
                ),
            )

    def logical_delete_user_history(
        self, app_id: str, open_id: str
    ) -> dict[str, int]:
        now = datetime.now(UTC).replace(tzinfo=None)
        self.connection.begin()
        try:
            with self.connection.cursor() as cursor:
                dialog_count = cursor.execute(
                    """
                    UPDATE dialog_memory SET deleted_at = %s
                    WHERE app_id = %s AND open_id = %s AND deleted_at IS NULL
                    """,
                    (now, app_id, open_id),
                )
                draft_count = cursor.execute(
                    """
                    UPDATE world_drafts
                    SET status = 'deleted', deleted_at = %s, updated_at = %s
                    WHERE owner_open_id = %s AND deleted_at IS NULL
                    """,
                    (now, now, open_id),
                )
                pending_count = cursor.execute(
                    """
                    UPDATE pending_interactions SET deleted_at = %s
                    WHERE app_id = %s AND open_id = %s AND deleted_at IS NULL
                    """,
                    (now, app_id, open_id),
                )
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise
        return {
            "dialog_memory": int(dialog_count),
            "world_drafts": int(draft_count),
            "pending_interactions": int(pending_count),
        }

    def close(self) -> None:
        self.connection.close()
