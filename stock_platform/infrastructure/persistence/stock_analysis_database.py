import sqlite3
import json
from datetime import datetime
import os
from uuid import uuid4
from stock_platform.infrastructure.persistence.database_paths import resolve_database_path
from stock_platform.infrastructure.persistence.sqlite_connection import connect_sqlite

class StockAnalysisDatabase:
    def __init__(self, db_path="stock_analysis.db"):
        """初始化数据库连接"""
        self.db_path = resolve_database_path(db_path)
        # 确保数据库所在目录存在
        db_dir = os.path.dirname(self.db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)
        self.init_database()
    
    def init_database(self):
        """初始化数据库表结构"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        
        # 创建分析记录表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS analysis_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                stock_name TEXT,
                analysis_date TEXT NOT NULL,
                period TEXT NOT NULL,
                stock_info TEXT,
                agents_results TEXT,
                discussion_result TEXT,
                final_decision TEXT,
                data_snapshot TEXT,
                created_at TEXT NOT NULL,
                is_saved INTEGER NOT NULL DEFAULT 0
            )
        ''')

        # 旧版本没有显式的“用户保存”状态。已有记录本来就已经出现在历史页，
        # 迁移时保留为已保存；新分析则默认是临时报告。
        try:
            cursor.execute("SELECT is_saved FROM analysis_records LIMIT 1")
        except sqlite3.OperationalError:
            cursor.execute(
                "ALTER TABLE analysis_records ADD COLUMN is_saved INTEGER NOT NULL DEFAULT 0"
            )
            cursor.execute("UPDATE analysis_records SET is_saved = 1")

        # 数据看板必须读取本次任务实际使用的快照，不能事后重新拉行情。
        try:
            cursor.execute("SELECT data_snapshot FROM analysis_records LIMIT 1")
        except sqlite3.OperationalError:
            cursor.execute("ALTER TABLE analysis_records ADD COLUMN data_snapshot TEXT")

        # 分析任务与分析结果分开保存：任务开始时立即落库，页面刷新后
        # 仍可从数据库恢复“进行中/已完成/失败”的状态，而不依赖浏览器会话。
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS analysis_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                period TEXT NOT NULL,
                research_mode TEXT NOT NULL DEFAULT 'standard',
                research_context TEXT NOT NULL DEFAULT '{}',
                model TEXT,
                enabled_analysts TEXT NOT NULL,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                analysis_record_id INTEGER,
                session_id TEXT,
                origin_message_id INTEGER,
                delivery_status TEXT NOT NULL DEFAULT 'not_applicable',
                delivered_at TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                updated_at TEXT NOT NULL
            )
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_analysis_tasks_status_updated
            ON analysis_tasks(status, updated_at DESC)
        ''')

        # 研究运行后台使用的可回放事件流。它独立于最终报告：任务即使中途失败，
        # 已产生的数据、模型输入输出和规则命中也必须保留以便定位 Badcase。
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS analysis_trace_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                phase TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor TEXT,
                status TEXT NOT NULL DEFAULT 'completed',
                title TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES analysis_tasks(id) ON DELETE CASCADE
            )
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_analysis_trace_events_task_id
            ON analysis_trace_events(task_id, id ASC)
        ''')

        # Research Memory 只承担“找回哪一次历史研究”的索引职责。完整的
        # Agent 输出和数据快照仍保存在 analysis_records，并通过 task_id /
        # analysis_record_id 关联，避免把大体积原始数据复制到长期记忆中。
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS research_memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id TEXT NOT NULL,
                task_id INTEGER NOT NULL UNIQUE,
                analysis_record_id INTEGER NOT NULL,
                symbol TEXT NOT NULL,
                stock_name TEXT NOT NULL DEFAULT '',
                workflow_key TEXT NOT NULL,
                sub_intents TEXT NOT NULL DEFAULT '[]',
                tags TEXT NOT NULL DEFAULT '[]',
                summary TEXT NOT NULL DEFAULT '',
                event_times TEXT NOT NULL DEFAULT '[]',
                data_as_of TEXT,
                analysis_completed_at TEXT NOT NULL,
                evidence_ids TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'active',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES analysis_tasks(id),
                FOREIGN KEY (analysis_record_id) REFERENCES analysis_records(id)
            )
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_research_memories_owner_symbol
            ON research_memories(owner_id, symbol, status, analysis_completed_at DESC)
        ''')

        # User Profile 与 Research Memory 分开：前者描述用户明确表达的偏好，
        # 后者描述一只股票的历史研究。不能用一次研究的标的来反推用户偏好。
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS user_profiles (
                owner_id TEXT PRIMARY KEY,
                industry_preferences TEXT NOT NULL DEFAULT '[]',
                risk_preference TEXT NOT NULL DEFAULT '未明确',
                investment_horizon TEXT NOT NULL DEFAULT '未明确',
                field_metadata TEXT NOT NULL DEFAULT '{}',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS user_profile_evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id TEXT NOT NULL,
                field_name TEXT NOT NULL,
                value TEXT NOT NULL,
                confidence REAL NOT NULL,
                source_type TEXT NOT NULL,
                source_text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_user_profile_evidence_owner
            ON user_profile_evidence(owner_id, field_name, created_at DESC)
        ''')

        # Session Memory 只保存会话连续性：最近消息、最近确认标的与待补充事项。
        # 它不是用户稳定偏好（user_profiles），也不保存完整工具数据或研究报告。
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS conversation_sessions (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '投资研究会话',
                recent_confirmed_security TEXT,
                pending_clarification TEXT,
                pending_query TEXT,
                last_intent TEXT,
                summary TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS conversation_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                route_snapshot TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES conversation_sessions(id) ON DELETE CASCADE
            )
        ''')
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_conversation_messages_session
            ON conversation_messages(session_id, id DESC)
        ''')
        try:
            cursor.execute("SELECT pending_query FROM conversation_sessions LIMIT 1")
        except sqlite3.OperationalError:
            cursor.execute("ALTER TABLE conversation_sessions ADD COLUMN pending_query TEXT")
        # 保留 period 兼容旧报告和图表；新任务保存研究模式及其统一时间口径。
        for column, definition in (
            ("research_mode", "TEXT NOT NULL DEFAULT 'standard'"),
            ("research_context", "TEXT NOT NULL DEFAULT '{}'"),
            # 任务必须绑定到发起它的会话，完成结果才不会在重新打开工作台时
            # 被错误地当成“最新报告”塞进任意聊天。
            ("session_id", "TEXT"),
            ("origin_message_id", "INTEGER"),
            ("delivery_status", "TEXT NOT NULL DEFAULT 'not_applicable'"),
            ("delivered_at", "TEXT"),
        ):
            try:
                cursor.execute(f"SELECT {column} FROM analysis_tasks LIMIT 1")
            except sqlite3.OperationalError:
                cursor.execute(f"ALTER TABLE analysis_tasks ADD COLUMN {column} {definition}")

        # 反馈只评价研究体验与结论可用性，不把用户主观评价当作投资收益。
        # 一份报告仅保留一条最新反馈，避免同一用户重复提交造成质量指标失真。
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS research_feedback (
                analysis_record_id INTEGER PRIMARY KEY,
                usefulness INTEGER NOT NULL CHECK(usefulness BETWEEN 1 AND 5),
                clarity INTEGER NOT NULL CHECK(clarity BETWEEN 1 AND 5),
                trust INTEGER NOT NULL CHECK(trust BETWEEN 1 AND 5),
                issue_tags TEXT NOT NULL DEFAULT '[]',
                comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (analysis_record_id) REFERENCES analysis_records(id) ON DELETE CASCADE
            )
        ''')
        
        conn.commit()
        conn.close()

    @staticmethod
    def _now():
        return datetime.now().isoformat(timespec="seconds")

    def create_analysis_task(
        self, symbol, period, model, enabled_analysts, *, research_mode="standard",
        research_context=None, session_id: str | None = None, origin_message_id: int | None = None,
    ):
        """创建任务。必须在后台分析开始前调用。"""
        now = self._now()
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO analysis_tasks
            (symbol, period, research_mode, research_context, model, enabled_analysts, status, stage, progress,
             session_id, origin_message_id, delivery_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'queued', '等待开始', 0, ?, ?, ?, ?, ?)
        ''', (
            symbol, period, research_mode, json.dumps(research_context or {}, ensure_ascii=False), model,
            json.dumps(enabled_analysts, ensure_ascii=False), session_id, origin_message_id,
            "pending" if session_id else "not_applicable", now, now,
        ))
        conn.commit()
        task_id = cursor.lastrowid
        conn.close()
        return task_id

    def update_analysis_task(self, task_id, *, status=None, stage=None,
                             progress=None, error=None, analysis_record_id=None,
                             delivery_status=None, delivered_at=None):
        """更新任务阶段。每次更新都会刷新 updated_at。"""
        fields = []
        values = []
        if status is not None:
            fields.append("status = ?")
            values.append(status)
            if status == "running":
                fields.append("started_at = COALESCE(started_at, ?)")
                values.append(self._now())
            elif status in {"completed", "failed", "interrupted"}:
                fields.append("completed_at = ?")
                values.append(self._now())
        if stage is not None:
            fields.append("stage = ?")
            values.append(stage)
        if progress is not None:
            fields.append("progress = ?")
            values.append(max(0, min(100, int(progress))))
        if error is not None:
            fields.append("error = ?")
            values.append(error)
        if analysis_record_id is not None:
            fields.append("analysis_record_id = ?")
            values.append(analysis_record_id)
        if delivery_status is not None:
            fields.append("delivery_status = ?")
            values.append(delivery_status)
        if delivered_at is not None:
            fields.append("delivered_at = ?")
            values.append(delivered_at)

        if not fields:
            return False
        fields.append("updated_at = ?")
        values.append(self._now())
        values.append(task_id)

        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(f"UPDATE analysis_tasks SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
        updated = cursor.rowcount > 0
        conn.close()
        return updated

    def get_analysis_task(self, task_id):
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM analysis_tasks WHERE id = ?", (task_id,))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        task = dict(row)
        task["enabled_analysts"] = json.loads(task["enabled_analysts"] or "{}")
        task["research_context"] = json.loads(task.get("research_context") or "{}")
        return task

    def append_trace_event(
        self,
        task_id: int,
        *,
        phase: str,
        event_type: str,
        title: str,
        payload: dict | None = None,
        actor: str | None = None,
        status: str = "completed",
    ) -> int:
        """追加一条可审计研究事件，避免用覆盖式 task.stage 充当运行日志。"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO analysis_trace_events
                (task_id, phase, event_type, actor, status, title, payload, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                task_id,
                phase,
                event_type,
                actor,
                status,
                title,
                json.dumps(payload or {}, ensure_ascii=False, default=str),
                self._now(),
            ),
        )
        conn.commit()
        event_id = int(cursor.lastrowid)
        conn.close()
        return event_id

    def list_trace_events(self, task_id: int) -> list[dict]:
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, task_id, phase, event_type, actor, status, title, payload, created_at
            FROM analysis_trace_events
            WHERE task_id = ?
            ORDER BY id ASC
            ''',
            (task_id,),
        )
        rows = cursor.fetchall()
        conn.close()
        events = []
        for row in rows:
            event = dict(row)
            event["payload"] = json.loads(event["payload"] or "{}")
            events.append(event)
        return events

    def create_research_memory(
        self,
        *,
        owner_id: str,
        task_id: int,
        analysis_record_id: int,
        symbol: str,
        stock_name: str,
        workflow_key: str,
        sub_intents: list[str],
        tags: list[str],
        summary: str,
        event_times: list[str],
        data_as_of: str | None,
        analysis_completed_at: str,
        evidence_ids: list[str],
        status: str = "active",
    ) -> dict:
        """写入一次已完成单股研究的轻量长期记忆索引。

        一个任务只有一条 Memory，幂等写入能防止后台重试产生重复版本。
        """
        now = self._now()
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT version FROM research_memories
            WHERE owner_id = ? AND symbol = ?
            ORDER BY version DESC LIMIT 1
            ''',
            (owner_id, symbol),
        )
        previous = cursor.fetchone()
        version = int(previous["version"]) + 1 if previous else 1
        cursor.execute(
            '''
            INSERT INTO research_memories (
                owner_id, task_id, analysis_record_id, symbol, stock_name,
                workflow_key, sub_intents, tags, summary, event_times, data_as_of,
                analysis_completed_at, evidence_ids, status, version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                analysis_record_id = excluded.analysis_record_id,
                stock_name = excluded.stock_name,
                workflow_key = excluded.workflow_key,
                sub_intents = excluded.sub_intents,
                tags = excluded.tags,
                summary = excluded.summary,
                event_times = excluded.event_times,
                data_as_of = excluded.data_as_of,
                analysis_completed_at = excluded.analysis_completed_at,
                evidence_ids = excluded.evidence_ids,
                status = excluded.status,
                updated_at = excluded.updated_at
            ''',
            (
                owner_id, task_id, analysis_record_id, symbol, stock_name,
                workflow_key, json.dumps(sub_intents, ensure_ascii=False),
                json.dumps(tags, ensure_ascii=False), summary,
                json.dumps(event_times, ensure_ascii=False), data_as_of,
                analysis_completed_at, json.dumps(evidence_ids, ensure_ascii=False),
                status, version, now, now,
            ),
        )
        conn.commit()
        cursor.execute("SELECT * FROM research_memories WHERE task_id = ?", (task_id,))
        row = cursor.fetchone()
        conn.close()
        return self._decode_research_memory(dict(row))

    def retrieve_research_memories(
        self,
        *,
        owner_id: str,
        symbol: str,
        sub_intents: list[str] | None = None,
        query: str = "",
        limit: int = 3,
    ) -> list[dict]:
        """按用户和股票硬过滤，再按意图、标签和时间做确定性排序。

        P0 不引入向量库；``summary`` 与 tags 的语义向量索引可在后续补充，
        但不得绕过 owner_id + stock_code 的精确隔离。
        """
        safe_limit = max(1, min(int(limit), 10))
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT * FROM research_memories
            WHERE owner_id = ? AND symbol = ? AND status = 'active'
            ORDER BY analysis_completed_at DESC, id DESC
            LIMIT 50
            ''',
            (owner_id, symbol),
        )
        records = [self._decode_research_memory(dict(row)) for row in cursor.fetchall()]
        conn.close()

        wanted = {str(item) for item in (sub_intents or []) if item}
        broad_research = "comprehensive_research" in wanted
        normalized_query = str(query or "").lower().replace(" ", "")

        def score(record: dict) -> tuple[int, str, int]:
            record_intents = set(record.get("sub_intents") or [])
            intent_score = 0 if broad_research else 30 * len(wanted & record_intents)
            tag_score = sum(
                5 for tag in record.get("tags", [])
                if str(tag).lower().replace(" ", "") in normalized_query
            )
            event_score = sum(
                3 for event_time in record.get("event_times", [])
                if str(event_time).lower().replace(" ", "") in normalized_query
            )
            return (intent_score + tag_score + event_score, str(record.get("analysis_completed_at") or ""), int(record["id"]))

        return sorted(records, key=score, reverse=True)[:safe_limit]

    def list_research_memories(self, *, owner_id: str, symbol: str, limit: int = 20) -> list[dict]:
        """按股票展示该用户的历史研究版本，供会话和研究后台查看。"""
        safe_limit = max(1, min(int(limit), 100))
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT * FROM research_memories
            WHERE owner_id = ? AND symbol = ?
            ORDER BY analysis_completed_at DESC, id DESC
            LIMIT ?
            ''',
            (owner_id, symbol, safe_limit),
        )
        records = [self._decode_research_memory(dict(row)) for row in cursor.fetchall()]
        conn.close()
        return records

    def get_user_profile(self, owner_id: str) -> dict:
        """返回用户画像的当前版本；从未提取过时显式返回“未明确”。"""
        safe_owner_id = str(owner_id or "local-development")
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM user_profiles WHERE owner_id = ?", (safe_owner_id,))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return {
                "owner_id": safe_owner_id,
                "industry_preferences": [],
                "risk_preference": "未明确",
                "investment_horizon": "未明确",
                "field_metadata": {},
                "version": 0,
                "created_at": None,
                "updated_at": None,
            }
        return self._decode_user_profile(dict(row))

    def create_conversation_session(self, *, owner_id: str, title: str = "投资研究会话") -> dict:
        """创建一个由服务端生成 ID 的会话，避免客户端伪造跨用户会话 ID。"""
        session_id = str(uuid4())
        now = self._now()
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO conversation_sessions
                (id, owner_id, title, recent_confirmed_security, pending_clarification,
                 pending_query, last_intent, summary, status, created_at, updated_at)
            VALUES (?, ?, ?, NULL, NULL, NULL, NULL, '', 'active', ?, ?)
            ''',
            (session_id, str(owner_id or "local-development"), str(title)[:120] or "投资研究会话", now, now),
        )
        conn.commit()
        cursor.execute("SELECT * FROM conversation_sessions WHERE id = ?", (session_id,))
        row = cursor.fetchone()
        conn.close()
        return self._decode_conversation_session(dict(row))

    def list_conversation_sessions(self, *, owner_id: str, limit: int = 40) -> list[dict]:
        """返回当前用户最近更新的会话摘要，不携带消息正文。"""
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT * FROM conversation_sessions
            WHERE owner_id = ? AND status = 'active'
            ORDER BY updated_at DESC, created_at DESC
            LIMIT ?
            ''',
            (str(owner_id or "local-development"), max(1, min(int(limit), 100))),
        )
        sessions = [self._decode_conversation_session(dict(row)) for row in cursor.fetchall()]
        conn.close()
        return sessions

    def delete_conversation_session(self, *, owner_id: str, session_id: str) -> bool:
        """删除一条会话及其会话级研究产物。

        用户画像是跨会话的长期偏好，不应因删除一条聊天记录而被误删；其余由
        ``session_id`` 直接关联的任务、Trace、记忆、报告和反馈都在同一事务内清理。
        """
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        safe_owner_id = str(owner_id or "local-development")
        cursor.execute(
            "SELECT id FROM conversation_sessions WHERE id = ? AND owner_id = ? AND status = 'active'",
            (str(session_id), safe_owner_id),
        )
        if not cursor.fetchone():
            conn.close()
            return False
        cursor.execute(
            "SELECT id, analysis_record_id FROM analysis_tasks WHERE session_id = ?",
            (str(session_id),),
        )
        tasks = cursor.fetchall()
        task_ids = [int(task[0]) for task in tasks]
        record_ids = [int(task[1]) for task in tasks if task[1] is not None]
        if task_ids:
            placeholders = ", ".join("?" for _ in task_ids)
            cursor.execute(f"DELETE FROM research_memories WHERE task_id IN ({placeholders})", task_ids)
            # Trace 通过 analysis_tasks 的外键 ON DELETE CASCADE 一并清除。
            cursor.execute(f"DELETE FROM analysis_tasks WHERE id IN ({placeholders})", task_ids)
        if record_ids:
            placeholders = ", ".join("?" for _ in record_ids)
            # 仅删除不再被其他任务引用的报告，避免跨任务共用记录被误伤。
            cursor.execute(
                f"DELETE FROM analysis_records WHERE id IN ({placeholders}) "
                "AND NOT EXISTS (SELECT 1 FROM analysis_tasks WHERE analysis_tasks.analysis_record_id = analysis_records.id)",
                record_ids,
            )
        # conversation_messages 通过外键 ON DELETE CASCADE 一并清除。
        cursor.execute(
            "DELETE FROM conversation_sessions WHERE id = ? AND owner_id = ? AND status = 'active'",
            (str(session_id), safe_owner_id),
        )
        deleted = cursor.rowcount > 0
        conn.commit()
        conn.close()
        return deleted

    def get_conversation_session(self, *, owner_id: str, session_id: str, message_limit: int = 20) -> dict | None:
        """按 owner_id 隔离读取会话，避免把其他用户会话作为 Router 上下文。"""
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM conversation_sessions WHERE id = ? AND owner_id = ? AND status = 'active'",
            (str(session_id), str(owner_id or "local-development")),
        )
        row = cursor.fetchone()
        if not row:
            conn.close()
            return None
        session = self._decode_conversation_session(dict(row))
        cursor.execute(
            '''
            SELECT id, session_id, role, content, route_snapshot, created_at
            FROM conversation_messages WHERE session_id = ?
            ORDER BY id DESC LIMIT ?
            ''',
            (session["id"], max(1, min(int(message_limit), 100))),
        )
        messages = [self._decode_conversation_message(dict(item)) for item in reversed(cursor.fetchall())]
        conn.close()
        session["messages"] = messages
        return session

    def get_latest_conversation_report(self, *, owner_id: str, session_id: str) -> dict | None:
        """读取当前会话最近一次已交付的结构化报告。

        报告与完成消息在同一事务内写入 ``route_snapshot``，因此这里按会话范围
        读取即可，不会把其他会话或其他用户的报告带入报告追问。
        """
        session = self.get_conversation_session(owner_id=owner_id, session_id=session_id, message_limit=100)
        if session is None:
            return None
        for message in reversed(session.get("messages") or []):
            snapshot = message.get("route_snapshot") or {}
            report = snapshot.get("report") if isinstance(snapshot, dict) else None
            if isinstance(report, dict) and report.get("kind") == "research_report":
                return report
        return None

    def append_conversation_message(
        self,
        *,
        owner_id: str,
        session_id: str,
        role: str,
        content: str,
        route_snapshot: dict | None = None,
    ) -> dict:
        if role not in {"user", "assistant"}:
            raise ValueError("会话消息角色必须是 user 或 assistant")
        now = self._now()
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM conversation_sessions WHERE id = ? AND owner_id = ? AND status = 'active'",
            (str(session_id), str(owner_id or "local-development")),
        )
        if not cursor.fetchone():
            conn.close()
            raise ValueError("会话不存在或无访问权限")
        cursor.execute(
            '''
            INSERT INTO conversation_messages (session_id, role, content, route_snapshot, created_at)
            VALUES (?, ?, ?, ?, ?)
            ''',
            (str(session_id), role, str(content)[:4000], json.dumps(route_snapshot or {}, ensure_ascii=False), now),
        )
        message_id = int(cursor.lastrowid)
        cursor.execute("UPDATE conversation_sessions SET updated_at = ? WHERE id = ?", (now, str(session_id)))
        conn.commit()
        cursor.execute("SELECT * FROM conversation_messages WHERE id = ?", (message_id,))
        row = cursor.fetchone()
        conn.close()
        return self._decode_conversation_message(dict(row))

    def deliver_analysis_task_result(
        self,
        *,
        task_id: int,
        owner_id: str,
        content: str,
        analysis_record_id: int | None = None,
        report: dict | None = None,
    ) -> dict:
        """将完成结果原子写回任务发起会话。

        ``analysis_tasks.delivery_status`` 是交付幂等键。这里用同一个 SQLite
        事务写消息和更新状态，避免页面重载、轮询或任务重试时重复发送旧报告。
        无会话来源的旧任务/控制台任务保持 ``not_applicable``，不写聊天。
        """
        now = self._now()
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute(
                '''
                SELECT session_id, origin_message_id, delivery_status
                FROM analysis_tasks WHERE id = ?
                ''',
                (int(task_id),),
            )
            task = cursor.fetchone()
            if not task or not task["session_id"]:
                conn.rollback()
                return {"delivered": False, "reason": "no_origin_session"}
            if task["delivery_status"] == "delivered":
                conn.rollback()
                return {"delivered": False, "reason": "already_delivered"}
            if task["delivery_status"] not in {"pending", "failed"}:
                conn.rollback()
                return {"delivered": False, "reason": str(task["delivery_status"] or "not_deliverable")}

            session_id = str(task["session_id"])
            cursor.execute(
                "SELECT id FROM conversation_sessions WHERE id = ? AND owner_id = ? AND status = 'active'",
                (session_id, str(owner_id or "local-development")),
            )
            if not cursor.fetchone():
                cursor.execute(
                    "UPDATE analysis_tasks SET delivery_status = 'failed', updated_at = ? WHERE id = ?",
                    (now, int(task_id)),
                )
                conn.commit()
                return {"delivered": False, "reason": "origin_session_unavailable"}

            snapshot = {
                "kind": "task_final_result",
                "task_id": int(task_id),
                "analysis_record_id": analysis_record_id,
                "origin_message_id": task["origin_message_id"],
            }
            if report:
                # 报告和消息同事务写入，避免刷新后只剩摘要、证据卡片丢失。
                snapshot["report"] = report
            cursor.execute(
                '''
                INSERT INTO conversation_messages (session_id, role, content, route_snapshot, created_at)
                VALUES (?, 'assistant', ?, ?, ?)
                ''',
                (session_id, str(content)[:4000], json.dumps(snapshot, ensure_ascii=False), now),
            )
            message_id = int(cursor.lastrowid)
            cursor.execute(
                '''
                UPDATE analysis_tasks
                SET delivery_status = 'delivered', delivered_at = ?, updated_at = ?
                WHERE id = ?
                ''',
                (now, now, int(task_id)),
            )
            cursor.execute("UPDATE conversation_sessions SET updated_at = ? WHERE id = ?", (now, session_id))
            conn.commit()
            return {"delivered": True, "message_id": message_id, "session_id": session_id}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_conversation_session_state(
        self,
        *,
        owner_id: str,
        session_id: str,
        recent_confirmed_security: str | None = None,
        pending_clarification: str | None = None,
        pending_query: str | None = None,
        last_intent: str | None = None,
    ) -> dict | None:
        """只更新 Router 下一轮确实需要的短期状态，不把长报告塞进 Session。"""
        current = self.get_conversation_session(owner_id=owner_id, session_id=session_id, message_limit=1)
        if current is None:
            return None
        values = {
            "recent_confirmed_security": recent_confirmed_security if recent_confirmed_security is not None else current.get("recent_confirmed_security"),
            "pending_clarification": pending_clarification,
            "pending_query": pending_query,
            "last_intent": last_intent if last_intent is not None else current.get("last_intent"),
        }
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE conversation_sessions
            SET recent_confirmed_security = ?, pending_clarification = ?, pending_query = ?, last_intent = ?, updated_at = ?
            WHERE id = ? AND owner_id = ?
            ''',
            (
                values["recent_confirmed_security"], values["pending_clarification"], values["pending_query"], values["last_intent"],
                self._now(), str(session_id), str(owner_id or "local-development"),
            ),
        )
        conn.commit()
        conn.close()
        return self.get_conversation_session(owner_id=owner_id, session_id=session_id, message_limit=20)

    def upsert_user_profile(
        self,
        *,
        owner_id: str,
        industry_preferences: list[str],
        risk_preference: str,
        investment_horizon: str,
        field_metadata: dict,
    ) -> dict:
        """以版本化方式保存当前画像，证据明细独立保留而不被覆盖。"""
        safe_owner_id = str(owner_id or "local-development")
        now = self._now()
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute("SELECT version, created_at FROM user_profiles WHERE owner_id = ?", (safe_owner_id,))
        previous = cursor.fetchone()
        version = int(previous["version"]) + 1 if previous else 1
        created_at = str(previous["created_at"]) if previous else now
        cursor.execute(
            '''
            INSERT INTO user_profiles (
                owner_id, industry_preferences, risk_preference, investment_horizon,
                field_metadata, version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(owner_id) DO UPDATE SET
                industry_preferences = excluded.industry_preferences,
                risk_preference = excluded.risk_preference,
                investment_horizon = excluded.investment_horizon,
                field_metadata = excluded.field_metadata,
                version = excluded.version,
                updated_at = excluded.updated_at
            ''',
            (
                safe_owner_id,
                json.dumps(industry_preferences, ensure_ascii=False),
                risk_preference,
                investment_horizon,
                json.dumps(field_metadata, ensure_ascii=False),
                version,
                created_at,
                now,
            ),
        )
        conn.commit()
        cursor.execute("SELECT * FROM user_profiles WHERE owner_id = ?", (safe_owner_id,))
        row = cursor.fetchone()
        conn.close()
        return self._decode_user_profile(dict(row))

    def create_user_profile_evidence(
        self,
        *,
        owner_id: str,
        field_name: str,
        value: list[str] | str,
        confidence: float,
        source_type: str,
        source_text: str,
    ) -> int:
        """保存画像判断的来源，供后续审计和冲突处理。"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO user_profile_evidence
                (owner_id, field_name, value, confidence, source_type, source_text, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                str(owner_id or "local-development"), field_name,
                json.dumps(value, ensure_ascii=False) if isinstance(value, list) else str(value),
                float(confidence), source_type, str(source_text)[:2000], self._now(),
            ),
        )
        conn.commit()
        evidence_id = int(cursor.lastrowid)
        conn.close()
        return evidence_id

    def list_user_profile_evidence(self, *, owner_id: str, limit: int = 50) -> list[dict]:
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT id, owner_id, field_name, value, confidence, source_type, source_text, created_at
            FROM user_profile_evidence WHERE owner_id = ?
            ORDER BY id DESC LIMIT ?
            ''',
            (str(owner_id or "local-development"), max(1, min(int(limit), 100))),
        )
        rows = [dict(row) for row in cursor.fetchall()]
        conn.close()
        for row in rows:
            value = row.get("value")
            try:
                row["value"] = json.loads(value) if isinstance(value, str) and value.startswith("[") else value
            except json.JSONDecodeError:
                pass
        return rows

    @staticmethod
    def _decode_user_profile(profile: dict) -> dict:
        for field, fallback in (("industry_preferences", []), ("field_metadata", {})):
            value = profile.get(field)
            try:
                profile[field] = json.loads(value or ("[]" if isinstance(fallback, list) else "{}")) if isinstance(value, str) else (value or fallback)
            except json.JSONDecodeError:
                profile[field] = fallback
        return profile

    @staticmethod
    def _decode_conversation_session(session: dict) -> dict:
        session.setdefault("recent_confirmed_security", None)
        session.setdefault("pending_clarification", None)
        session.setdefault("pending_query", None)
        session.setdefault("last_intent", None)
        session.setdefault("summary", "")
        return session

    @staticmethod
    def _decode_conversation_message(message: dict) -> dict:
        try:
            message["route_snapshot"] = json.loads(message.get("route_snapshot") or "{}")
        except json.JSONDecodeError:
            message["route_snapshot"] = {}
        return message

    @staticmethod
    def _decode_research_memory(record: dict) -> dict:
        for field in ("sub_intents", "tags", "event_times", "evidence_ids"):
            value = record.get(field)
            try:
                record[field] = json.loads(value or "[]") if isinstance(value, str) else (value or [])
            except json.JSONDecodeError:
                record[field] = []
        return record

    def get_latest_active_task(self):
        """本地单用户版本：返回最近一个尚未结束的任务。"""
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute('''
            SELECT * FROM analysis_tasks
            WHERE status IN ('queued', 'running')
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
        ''')
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        task = dict(row)
        task["enabled_analysts"] = json.loads(task["enabled_analysts"] or "{}")
        task["research_context"] = json.loads(task.get("research_context") or "{}")
        return task

    def find_active_task(self, symbol: str, period: str, research_mode=None):
        """返回同一研究请求正在排队或执行的任务。

        单股研究在本地版只有一个执行器。重复请求如果继续入队，用户只会看到
        一个永远不动的“等待开始”任务，还会重复消耗模型额度；因此同一代码、
        周期的请求必须合并到正在进行的任务。
        """
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT * FROM analysis_tasks
            WHERE symbol = ? AND period = ?
              AND (? IS NULL OR research_mode = ?)
              AND status IN ('queued', 'running')
            ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END, created_at ASC, id ASC
            LIMIT 1
            ''',
            (symbol, period, research_mode, research_mode),
        )
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        task = dict(row)
        task["enabled_analysts"] = json.loads(task["enabled_analysts"] or "{}")
        task["research_context"] = json.loads(task.get("research_context") or "{}")
        return task

    def merge_queued_duplicates(self, symbol: str, period: str, keep_task_id: int) -> int:
        """取消同一请求的旧排队副本，保留实际执行中的那一个任务。"""
        now = self._now()
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE analysis_tasks
            SET status = 'cancelled', stage = ?, progress = 100, error = ?,
                completed_at = ?, updated_at = ?
            WHERE symbol = ? AND period = ? AND status = 'queued' AND id != ?
            ''',
            (
                f"重复提交已合并至任务 #{keep_task_id}",
                f"重复提交已合并至任务 #{keep_task_id}，未执行。",
                now,
                now,
                symbol,
                period,
                keep_task_id,
            ),
        )
        conn.commit()
        merged = cursor.rowcount
        conn.close()
        return merged

    def list_analysis_tasks(self, *, active_only: bool = False, limit: int = 20):
        """按最近更新时间返回任务，供浏览器恢复和任务中心使用。"""
        safe_limit = max(1, min(int(limit), 100))
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if active_only:
            cursor.execute(
                '''
                SELECT analysis_tasks.*,
                       (SELECT COUNT(*) FROM analysis_trace_events trace_events
                        WHERE trace_events.task_id = analysis_tasks.id) AS trace_event_count
                FROM analysis_tasks
                WHERE status IN ('queued', 'running')
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                ''',
                (safe_limit,),
            )
        else:
            cursor.execute(
                '''
                SELECT analysis_tasks.*,
                       (SELECT COUNT(*) FROM analysis_trace_events trace_events
                        WHERE trace_events.task_id = analysis_tasks.id) AS trace_event_count
                FROM analysis_tasks
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                ''',
                (safe_limit,),
            )
        rows = cursor.fetchall()
        conn.close()
        tasks = []
        for row in rows:
            task = dict(row)
            task["enabled_analysts"] = json.loads(task["enabled_analysts"] or "{}")
            task["research_context"] = json.loads(task.get("research_context") or "{}")
            tasks.append(task)
        return tasks

    def mark_unfinished_tasks_interrupted(self):
        """服务重启后，旧进程遗留的任务不应永远显示“进行中”。"""
        now = self._now()
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE analysis_tasks
            SET status = 'interrupted', stage = '服务已重启，请重新发起分析',
                completed_at = ?, updated_at = ?
            WHERE status IN ('queued', 'running')
        ''', (now, now))
        conn.commit()
        count = cursor.rowcount
        conn.close()
        return count

    def reconcile_task_record_references(self) -> int:
        """清除指向不存在报告的已完成任务引用，避免前端持续请求 404。"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE analysis_tasks
            SET analysis_record_id = NULL,
                stage = CASE WHEN status = 'completed' THEN '分析完成（报告已清理）' ELSE stage END,
                updated_at = ?
            WHERE analysis_record_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM analysis_records records
                  WHERE records.id = analysis_tasks.analysis_record_id
              )
            ''',
            (self._now(),),
        )
        updated = cursor.rowcount
        conn.commit()
        conn.close()
        return updated
    
    def save_analysis(self, symbol, stock_name, period, stock_info, agents_results,
                      discussion_result, final_decision, data_snapshot=None):
        """保存分析记录到数据库"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        
        # 准备数据
        analysis_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        created_at = datetime.now().isoformat()
        
        # 将复杂对象转换为JSON字符串
        stock_info_json = json.dumps(stock_info, ensure_ascii=False, default=str)
        agents_results_json = json.dumps(agents_results, ensure_ascii=False, default=str)
        discussion_result_json = json.dumps(discussion_result, ensure_ascii=False, default=str)
        final_decision_json = json.dumps(final_decision, ensure_ascii=False, default=str)
        data_snapshot_json = json.dumps(data_snapshot or {}, ensure_ascii=False, default=str)
        
        cursor.execute('''
            INSERT INTO analysis_records 
            (symbol, stock_name, analysis_date, period, stock_info, agents_results, discussion_result, final_decision, data_snapshot, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (symbol, stock_name, analysis_date, period, stock_info_json, agents_results_json,
              discussion_result_json, final_decision_json, data_snapshot_json, created_at))
        
        conn.commit()
        conn.close()
        
        return cursor.lastrowid
    
    def get_all_records(self):
        """获取用户主动保存的分析记录。"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, symbol, stock_name, analysis_date, period, final_decision, created_at, is_saved
            FROM analysis_records 
            WHERE is_saved = 1
            ORDER BY created_at DESC
        ''')
        
        records = cursor.fetchall()
        conn.close()
        
        result = []
        for record in records:
            # 解析final_decision获取评级
            final_decision = json.loads(record[5]) if record[5] else {}
            rating = final_decision.get('rating', '未知') if isinstance(final_decision, dict) else '未知'
            
            result.append({
                'id': record[0],
                'symbol': record[1],
                'stock_name': record[2],
                'analysis_date': record[3],
                'period': record[4],
                'rating': rating,
                'created_at': record[6],
                'is_saved': bool(record[7])
            })
        
        return result
    
    def get_record_count(self):
        """获取记录总数"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT COUNT(*) FROM analysis_records')
        count = cursor.fetchone()[0]
        conn.close()
        
        return count
    
    def get_record_by_id(self, record_id):
        """根据ID获取详细分析记录"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, symbol, stock_name, analysis_date, period, stock_info,
                   agents_results, discussion_result, final_decision,
                   data_snapshot, created_at, is_saved
            FROM analysis_records WHERE id = ?
        ''', (record_id,))
        
        record = cursor.fetchone()
        conn.close()
        
        if not record:
            return None
        
        # 解析JSON数据
        final_decision = json.loads(record[8]) if record[8] else {}
        data_snapshot = json.loads(record[9]) if record[9] else {}
        rating = final_decision.get('rating', '未知') if isinstance(final_decision, dict) else '未知'
        return {
            'id': record[0],
            'symbol': record[1],
            'stock_name': record[2],
            'analysis_date': record[3],
            'period': record[4],
            'rating': rating,
            'stock_info': json.loads(record[5]) if record[5] else {},
            'agents_results': json.loads(record[6]) if record[6] else {},
            'discussion_result': json.loads(record[7]) if record[7] else {},
            'final_decision': final_decision,
            'data_snapshot': data_snapshot,
            'created_at': record[10],
            'is_saved': bool(record[11])
        }

    def get_research_feedback(self, record_id: int):
        """读取一份报告的最新体验反馈。"""
        conn = connect_sqlite(self.db_path, row_factory=sqlite3.Row)
        cursor = conn.cursor()
        cursor.execute(
            '''
            SELECT analysis_record_id, usefulness, clarity, trust, issue_tags,
                   comment, created_at, updated_at
            FROM research_feedback WHERE analysis_record_id = ?
            ''',
            (record_id,),
        )
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        feedback = dict(row)
        feedback["issue_tags"] = json.loads(feedback["issue_tags"] or "[]")
        return feedback

    def upsert_research_feedback(
        self,
        record_id: int,
        *,
        usefulness: int,
        clarity: int,
        trust: int,
        issue_tags: list[str],
        comment: str,
    ):
        """保存报告反馈；不存在的报告不可创建孤儿反馈。"""
        now = self._now()
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM analysis_records WHERE id = ?", (record_id,))
        if not cursor.fetchone():
            conn.close()
            return None
        cursor.execute(
            '''
            INSERT INTO research_feedback
                (analysis_record_id, usefulness, clarity, trust, issue_tags, comment, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(analysis_record_id) DO UPDATE SET
                usefulness = excluded.usefulness,
                clarity = excluded.clarity,
                trust = excluded.trust,
                issue_tags = excluded.issue_tags,
                comment = excluded.comment,
                updated_at = excluded.updated_at
            ''',
            (
                record_id,
                usefulness,
                clarity,
                trust,
                json.dumps(issue_tags, ensure_ascii=False),
                comment,
                now,
                now,
            ),
        )
        conn.commit()
        conn.close()
        return self.get_research_feedback(record_id)

    def save_record(self, record_id: int) -> bool:
        """将临时分析报告转为用户主动保存的研究档案。"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE analysis_records SET is_saved = 1 WHERE id = ?",
            (record_id,),
        )
        conn.commit()
        updated = cursor.rowcount > 0
        conn.close()
        return updated

    def update_final_decision(self, record_id: int, final_decision: dict) -> bool:
        """更新已存在报告的展示性结论，不改动原始数据、讨论和分析师报告。"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE analysis_records SET final_decision = ? WHERE id = ?",
            (json.dumps(final_decision, ensure_ascii=False, default=str), record_id),
        )
        conn.commit()
        updated = cursor.rowcount > 0
        conn.close()
        return updated

    def clear_transient_records_for_next_task(self) -> int:
        """在下一次单股研究真正创建前清理未保存的临时报告。

        临时报告不再按时间自动失效，用户可以一直停留在当前研究结果页；
        只有发起一份新的研究任务时，才释放上一轮未主动保存的结果。
        """
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        # 已生成 Research Memory 的报告是长期记忆可追溯的任务快照，不能因
        # 用户开启下一次研究而删除；普通临时报告仍沿用原有清理策略。
        cursor.execute(
            '''
            DELETE FROM analysis_records
            WHERE is_saved = 0
              AND NOT EXISTS (
                  SELECT 1 FROM research_memories memories
                  WHERE memories.analysis_record_id = analysis_records.id
              )
            ''',
        )
        deleted = cursor.rowcount
        cursor.execute(
            '''
            UPDATE analysis_tasks
            SET analysis_record_id = NULL,
                stage = CASE WHEN status = 'completed' THEN '分析完成（已在下一次研究开始时清理）' ELSE stage END,
                updated_at = ?
            WHERE analysis_record_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM analysis_records records
                  WHERE records.id = analysis_tasks.analysis_record_id
              )
            ''',
            (self._now(),),
        )
        conn.commit()
        conn.close()
        return deleted
    
    def delete_record(self, record_id):
        """删除指定记录，并同步解除任务中对该报告的引用。"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        # SQLite 外键在历史数据库中未必启用，因此显式删除关联的产品反馈。
        cursor.execute('DELETE FROM research_feedback WHERE analysis_record_id = ?', (record_id,))
        cursor.execute('DELETE FROM analysis_records WHERE id = ?', (record_id,))
        deleted = cursor.rowcount > 0
        if deleted:
            cursor.execute(
                '''
                UPDATE analysis_tasks
                SET analysis_record_id = NULL,
                    stage = CASE WHEN status = 'completed' THEN '分析完成（报告已删除）' ELSE stage END,
                    updated_at = ?
                WHERE analysis_record_id = ?
                ''',
                (self._now(), record_id),
            )
        conn.commit()
        conn.close()
        return deleted
    
    def get_record_count(self):
        """获取记录总数"""
        conn = connect_sqlite(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT COUNT(*) FROM analysis_records')
        count = cursor.fetchone()[0]
        conn.close()
        
        return count

# 全局数据库实例
db = StockAnalysisDatabase()
