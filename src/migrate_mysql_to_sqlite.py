from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pymysql

from .config import Settings
from .store import Store


MIGRATION_TABLES = (
    "players",
    "sessions",
    "session_players",
    "resources",
    "world_drafts",
    "llm_usage",
    "incoming_messages",
    "system_roles",
    "dialog_memory",
    "pending_interactions",
    "template_presets",
)


def _convert_value(value):
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral() else float(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bytes):
        return value.decode("utf-8")
    if isinstance(value, bool):
        return int(value)
    return value


def _connect_mysql(settings: Settings):
    missing = [
        name
        for name, value in (
            ("MYSQL_HOST", settings.mysql_host),
            ("MYSQL_USER", settings.mysql_user),
            ("MYSQL_PASSWORD", settings.mysql_password),
            ("MYSQL_DATABASE", settings.mysql_database),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(f"迁移缺少 MySQL 配置：{', '.join(missing)}")
    return pymysql.connect(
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


def migrate_mysql_to_sqlite(settings: Settings) -> dict[str, dict[str, int]]:
    sqlite_path = Path(settings.sqlite_path).expanduser().resolve()
    if sqlite_path.exists():
        backup = sqlite_path.with_suffix(
            sqlite_path.suffix + datetime.now().strftime(".%Y%m%d-%H%M%S.bak")
        )
        shutil.copy2(sqlite_path, backup)

    mysql = _connect_mysql(settings)
    sqlite_store = Store(settings)
    sqlite = sqlite_store.connection.raw
    results: dict[str, dict[str, int]] = {}
    try:
        sqlite.execute("PRAGMA foreign_keys=OFF")
        sqlite.execute("BEGIN IMMEDIATE")
        for table in reversed(MIGRATION_TABLES):
            sqlite.execute(f'DELETE FROM "{table}"')

        with mysql.cursor() as source_cursor:
            for table in MIGRATION_TABLES:
                source_cursor.execute(f"SELECT * FROM `{table}`")
                rows = list(source_cursor.fetchall())
                target_columns = {
                    row["name"]
                    for row in sqlite.execute(
                        f'PRAGMA table_info("{table}")'
                    ).fetchall()
                }
                source_columns = list(rows[0].keys()) if rows else []
                columns = [
                    column for column in source_columns if column in target_columns
                ]
                if rows and not columns:
                    raise RuntimeError(f"表 {table} 没有可迁移字段")
                if rows:
                    placeholders = ", ".join("?" for _ in columns)
                    column_sql = ", ".join(f'"{column}"' for column in columns)
                    sqlite.executemany(
                        f'INSERT OR REPLACE INTO "{table}" '
                        f"({column_sql}) VALUES ({placeholders})",
                        [
                            tuple(_convert_value(row[column]) for column in columns)
                            for row in rows
                        ],
                    )
                target_count = int(
                    sqlite.execute(
                        f'SELECT COUNT(*) FROM "{table}"'
                    ).fetchone()[0]
                )
                source_count = len(rows)
                if target_count != source_count:
                    raise RuntimeError(
                        f"表 {table} 行数不一致：MySQL={source_count}, "
                        f"SQLite={target_count}"
                    )
                results[table] = {
                    "mysql": source_count,
                    "sqlite": target_count,
                }
        sqlite.commit()
        sqlite.execute("PRAGMA foreign_keys=ON")
    except Exception:
        sqlite.rollback()
        raise
    finally:
        mysql.close()
        sqlite_store.close()
    return results


def main() -> None:
    settings = Settings.load()
    results = migrate_mysql_to_sqlite(settings)
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
