from __future__ import annotations

import re

import pymysql

from .config import ConfigError, Settings


def create_database(settings: Settings) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_]+", settings.mysql_database):
        raise ValueError("MYSQL_DATABASE 只能包含字母、数字和下划线")
    connection = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=10,
        ssl={"check_hostname": False} if settings.mysql_ssl else None,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.mysql_database}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        create_database(Settings.load())
    except (ConfigError, ValueError, pymysql.MySQLError) as exc:
        raise SystemExit(f"MySQL 初始化失败：{exc}") from exc
    print("MySQL 数据库已就绪。")
