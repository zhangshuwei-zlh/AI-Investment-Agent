"""SQLite 连接的统一配置。"""

from __future__ import annotations

import sqlite3
from pathlib import Path


def connect_sqlite(
    db_path: str | Path,
    *,
    row_factory: sqlite3.Row | None = None,
) -> sqlite3.Connection:
    """创建一个适合多线程本地服务的 SQLite 连接。

    SQLite 的外键开关是“按连接”生效的，不能只在建表语句中声明。
    WAL、busy timeout 和外键约束统一在这里配置，避免各 Repository 行为不一致。
    """
    connection = sqlite3.connect(str(db_path), timeout=30)
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    if row_factory is not None:
        connection.row_factory = row_factory
    return connection
