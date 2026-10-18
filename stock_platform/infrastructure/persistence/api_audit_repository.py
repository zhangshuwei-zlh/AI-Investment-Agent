"""API 写操作的本地审计存储。"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from typing import Any, Optional

from stock_platform.infrastructure.persistence.database_paths import resolve_database_path
from stock_platform.infrastructure.persistence.sqlite_connection import connect_sqlite


class ApiAuditRepository:
    """记录行为主体、操作、目标和结果；绝不记录 API Key 或请求敏感正文。"""

    def __init__(self, db_path: str = "api_audit.db") -> None:
        self.db_path = resolve_database_path(db_path)
        self._initialized = False

    def _initialize(self) -> None:
        if self._initialized:
            return
        directory = os.path.dirname(self.db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with connect_sqlite(self.db_path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS api_audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    occurred_at TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT,
                    outcome TEXT NOT NULL,
                    request_path TEXT NOT NULL,
                    metadata TEXT
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_api_audit_occurred ON api_audit_events(occurred_at DESC)"
            )
        self._initialized = True

    def record(
        self,
        *,
        actor: str,
        action: str,
        target: Optional[str],
        outcome: str,
        request_path: str,
        metadata: Optional[dict[str, Any]] = None,
    ) -> int:
        self._initialize()
        with connect_sqlite(self.db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO api_audit_events
                (occurred_at, actor, action, target, outcome, request_path, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(timespec="seconds"),
                    actor,
                    action,
                    target,
                    outcome,
                    request_path,
                    json.dumps(metadata or {}, ensure_ascii=False),
                ),
            )
            return int(cursor.lastrowid)
