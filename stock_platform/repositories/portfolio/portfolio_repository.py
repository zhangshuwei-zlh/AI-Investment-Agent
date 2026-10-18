"""
持仓股票数据库管理模块

提供持仓股票和分析历史的数据库操作接口
"""

import sqlite3
import json
from datetime import datetime
from typing import Any, List, Dict, Optional, Tuple
import os
from stock_platform.infrastructure.persistence.database_paths import resolve_database_path
from stock_platform.infrastructure.persistence.sqlite_connection import connect_sqlite

# 数据库文件路径
DB_PATH = "portfolio_stocks.db"


class PortfolioDB:
    """持仓股票数据库管理类"""
    
    def __init__(self, db_path: str = DB_PATH):
        """
        初始化数据库连接
        
        Args:
            db_path: 数据库文件路径
        """
        self.db_path = resolve_database_path(db_path)
        self._init_database()
    
    def _get_connection(self) -> sqlite3.Connection:
        """获取数据库连接"""
        return connect_sqlite(self.db_path, row_factory=sqlite3.Row)
    
    def _init_database(self):
        """初始化数据库表结构"""
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            # 创建持仓股票表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS portfolio_stocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    cost_price REAL,
                    quantity INTEGER,
                    note TEXT,
                    auto_monitor BOOLEAN DEFAULT 1,
                    opened_at TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # 创建持仓分析历史表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS portfolio_analysis_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    portfolio_stock_id INTEGER NOT NULL,
                    analysis_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    rating TEXT,
                    confidence REAL,
                    current_price REAL,
                    target_price REAL,
                    entry_min REAL,
                    entry_max REAL,
                    take_profit REAL,
                    stop_loss REAL,
                    summary TEXT,
                    FOREIGN KEY (portfolio_stock_id) REFERENCES portfolio_stocks(id) ON DELETE CASCADE
                )
            ''')

            # 持仓批量分析任务与单股分析任务分表保存：二者的生命周期、结果
            # 粒度不同，不能复用单股 analysis_tasks 表。
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS portfolio_analysis_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    stock_codes TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    period TEXT NOT NULL,
                    selected_agents TEXT NOT NULL DEFAULT '[]',
                    max_workers INTEGER NOT NULL DEFAULT 1,
                    sync_monitor INTEGER NOT NULL DEFAULT 0,
                    send_notification INTEGER NOT NULL DEFAULT 0,
                    total INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    succeeded INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'queued',
                    stage TEXT NOT NULL DEFAULT '等待执行',
                    progress INTEGER NOT NULL DEFAULT 0,
                    result_summary TEXT,
                    result_items TEXT,
                    error TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    started_at TIMESTAMP,
                    completed_at TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # 新字段要兼容已经在本地创建过任务表的用户。
            for column, definition in (
                ('sync_monitor', 'INTEGER NOT NULL DEFAULT 0'),
                ('send_notification', 'INTEGER NOT NULL DEFAULT 0'),
                ('result_items', 'TEXT'),
            ):
                try:
                    cursor.execute(f'SELECT {column} FROM portfolio_analysis_tasks LIMIT 1')
                except sqlite3.OperationalError:
                    cursor.execute(f'ALTER TABLE portfolio_analysis_tasks ADD COLUMN {column} {definition}')

            # ``opened_at`` 是盯仓基线的一部分：没有建仓日期、成本和数量的
            # 自选项不能被误当成真实持仓做日终复盘。兼容既有本地数据库。
            try:
                cursor.execute('SELECT opened_at FROM portfolio_stocks LIMIT 1')
            except sqlite3.OperationalError:
                cursor.execute('ALTER TABLE portfolio_stocks ADD COLUMN opened_at TEXT')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS holding_review_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    portfolio_stock_id INTEGER NOT NULL,
                    trigger_type TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    stage TEXT NOT NULL DEFAULT '等待复盘',
                    progress INTEGER NOT NULL DEFAULT 0,
                    review_id INTEGER,
                    error TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    started_at TIMESTAMP,
                    completed_at TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (portfolio_stock_id) REFERENCES portfolio_stocks(id) ON DELETE CASCADE
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS holding_reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    portfolio_stock_id INTEGER NOT NULL,
                    review_date TEXT NOT NULL,
                    trigger_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    current_price REAL,
                    pnl_percent REAL,
                    summary TEXT NOT NULL,
                    if_held TEXT,
                    watch_signals TEXT NOT NULL DEFAULT '[]',
                    analysis_record_id INTEGER,
                    data_quality TEXT NOT NULL DEFAULT 'partial',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (portfolio_stock_id) REFERENCES portfolio_stocks(id) ON DELETE CASCADE,
                    UNIQUE(portfolio_stock_id, review_date, trigger_type)
                )
            ''')
            try:
                cursor.execute('SELECT report_json FROM holding_reviews LIMIT 1')
            except sqlite3.OperationalError:
                cursor.execute("ALTER TABLE holding_reviews ADD COLUMN report_json TEXT NOT NULL DEFAULT '{}'")
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS holding_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    portfolio_stock_id INTEGER NOT NULL,
                    review_id INTEGER,
                    level TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (portfolio_stock_id) REFERENCES portfolio_stocks(id) ON DELETE CASCADE,
                    FOREIGN KEY (review_id) REFERENCES holding_reviews(id) ON DELETE CASCADE
                )
            ''')
            
            # 创建索引以提升查询性能
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_portfolio_analysis_stock_id 
                ON portfolio_analysis_history(portfolio_stock_id)
            ''')
            
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_portfolio_analysis_time 
                ON portfolio_analysis_history(analysis_time DESC)
            ''')

            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_portfolio_task_status
                ON portfolio_analysis_tasks(status, created_at DESC)
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_holding_review_stock_time ON holding_reviews(portfolio_stock_id, created_at DESC)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_holding_alert_stock_time ON holding_alerts(portfolio_stock_id, created_at DESC)')
            
            conn.commit()
            print(f"[OK] 数据库初始化成功: {self.db_path}")
            
        except Exception as e:
            print(f"[ERROR] 数据库初始化失败: {e}")
            conn.rollback()
            raise
        finally:
            conn.close()
    
    # ==================== 持仓股票CRUD操作 ====================
    
    def add_stock(self, code: str, name: str, cost_price: Optional[float] = None,
                  quantity: Optional[int] = None, note: str = "", 
                  auto_monitor: bool = True, opened_at: Optional[str] = None) -> int:
        """
        添加持仓股票
        
        Args:
            code: 股票代码
            name: 股票名称
            cost_price: 持仓成本价（可选）
            quantity: 持仓数量（可选）
            note: 备注信息
            auto_monitor: 是否自动同步到监测列表
            
        Returns:
            新增股票的ID
            
        Raises:
            sqlite3.IntegrityError: 如果股票代码已存在
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                INSERT INTO portfolio_stocks 
                (code, name, cost_price, quantity, note, auto_monitor, opened_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (code, name, cost_price, quantity, note, auto_monitor, opened_at,
                  datetime.now(), datetime.now()))
            
            conn.commit()
            stock_id = cursor.lastrowid
            print(f"[OK] 添加持仓股票成功: {code} {name} (ID: {stock_id})")
            return stock_id
            
        except sqlite3.IntegrityError as e:
            print(f"[ERROR] 股票代码已存在: {code}")
            raise ValueError(f"股票代码 {code} 已存在") from e
        except Exception as e:
            print(f"[ERROR] 添加持仓股票失败: {e}")
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def update_stock(self, stock_id: int, **kwargs) -> bool:
        """
        更新持仓股票信息
        
        Args:
            stock_id: 股票ID
            **kwargs: 要更新的字段（code, name, cost_price, quantity, note, auto_monitor）
            
        Returns:
            是否更新成功
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        # 允许更新的字段
        allowed_fields = ['code', 'name', 'cost_price', 'quantity', 'note', 'auto_monitor', 'opened_at']
        update_fields = {k: v for k, v in kwargs.items() if k in allowed_fields}
        
        if not update_fields:
            print("[WARN] 没有需要更新的字段")
            return False
        
        # 添加更新时间
        update_fields['updated_at'] = datetime.now()
        
        # 构建SQL语句
        set_clause = ', '.join([f"{field} = ?" for field in update_fields.keys()])
        values = list(update_fields.values()) + [stock_id]
        
        try:
            cursor.execute(f'''
                UPDATE portfolio_stocks 
                SET {set_clause}
                WHERE id = ?
            ''', values)
            
            conn.commit()
            
            if cursor.rowcount > 0:
                print(f"[OK] 更新持仓股票成功: ID {stock_id}")
                return True
            else:
                print(f"[WARN] 未找到股票: ID {stock_id}")
                return False
                
        except Exception as e:
            print(f"[ERROR] 更新持仓股票失败: {e}")
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def delete_stock(self, stock_id: int) -> bool:
        """
        删除持仓股票（级联删除其所有分析历史）
        
        Args:
            stock_id: 股票ID
            
        Returns:
            是否删除成功
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            # 由于设置了ON DELETE CASCADE，删除股票会自动删除其分析历史
            cursor.execute('DELETE FROM portfolio_stocks WHERE id = ?', (stock_id,))
            conn.commit()
            
            if cursor.rowcount > 0:
                print(f"[OK] 删除持仓股票成功: ID {stock_id}")
                return True
            else:
                print(f"[WARN] 未找到股票: ID {stock_id}")
                return False
                
        except Exception as e:
            print(f"[ERROR] 删除持仓股票失败: {e}")
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def get_stock(self, stock_id: int) -> Optional[Dict]:
        """
        获取单只持仓股票信息
        
        Args:
            stock_id: 股票ID
            
        Returns:
            股票信息字典，不存在则返回None
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('SELECT * FROM portfolio_stocks WHERE id = ?', (stock_id,))
            row = cursor.fetchone()
            
            if row:
                return dict(row)
            return None
            
        finally:
            conn.close()
    
    def get_stock_by_code(self, code: str) -> Optional[Dict]:
        """
        根据股票代码获取持仓股票信息
        
        Args:
            code: 股票代码
            
        Returns:
            股票信息字典，不存在则返回None
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('SELECT * FROM portfolio_stocks WHERE code = ?', (code,))
            row = cursor.fetchone()
            
            if row:
                return dict(row)
            return None
            
        finally:
            conn.close()
    
    def get_all_stocks(self, auto_monitor_only: bool = False) -> List[Dict]:
        """
        获取所有持仓股票列表
        
        Args:
            auto_monitor_only: 是否只返回启用自动监测的股票
            
        Returns:
            股票信息字典列表
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            if auto_monitor_only:
                cursor.execute('''
                    SELECT * FROM portfolio_stocks 
                    WHERE auto_monitor = 1
                    ORDER BY created_at DESC
                ''')
            else:
                cursor.execute('SELECT * FROM portfolio_stocks ORDER BY created_at DESC')
            
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
            
        finally:
            conn.close()
    
    def search_stocks(self, keyword: str) -> List[Dict]:
        """
        搜索持仓股票（按代码或名称）
        
        Args:
            keyword: 搜索关键词
            
        Returns:
            匹配的股票信息字典列表
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            keyword_pattern = f"%{keyword}%"
            cursor.execute('''
                SELECT * FROM portfolio_stocks 
                WHERE code LIKE ? OR name LIKE ?
                ORDER BY created_at DESC
            ''', (keyword_pattern, keyword_pattern))
            
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
            
        finally:
            conn.close()
    
    def get_stock_count(self) -> int:
        """
        获取持仓股票总数
        
        Returns:
            股票数量
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('SELECT COUNT(*) as count FROM portfolio_stocks')
            result = cursor.fetchone()
            return result['count']
            
        finally:
            conn.close()
    
    # ==================== 分析历史记录操作 ====================
    
    def save_analysis(self, stock_id: int, rating: str, confidence: float,
                     current_price: float, target_price: Optional[float] = None,
                     entry_min: Optional[float] = None, entry_max: Optional[float] = None,
                     take_profit: Optional[float] = None, stop_loss: Optional[float] = None,
                     summary: str = "") -> int:
        """
        保存分析历史记录
        
        Args:
            stock_id: 持仓股票ID
            rating: 投资评级（买入/持有/卖出）
            confidence: 信心度（0-10）
            current_price: 当前价格
            target_price: 目标价位
            entry_min: 进场区间最小值
            entry_max: 进场区间最大值
            take_profit: 止盈位
            stop_loss: 止损位
            summary: 分析摘要
            
        Returns:
            新增分析记录的ID
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                INSERT INTO portfolio_analysis_history 
                (portfolio_stock_id, analysis_time, rating, confidence, current_price,
                 target_price, entry_min, entry_max, take_profit, stop_loss, summary)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (stock_id, datetime.now(), rating, confidence, current_price,
                  target_price, entry_min, entry_max, take_profit, stop_loss, summary))
            
            conn.commit()
            analysis_id = cursor.lastrowid
            print(f"[OK] 保存分析历史成功: 股票ID {stock_id}, 评级 {rating}")
            return analysis_id
            
        except Exception as e:
            print(f"[ERROR] 保存分析历史失败: {e}")
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def get_analysis_history(self, stock_id: int, limit: int = 10) -> List[Dict]:
        """
        获取股票的分析历史记录
        
        Args:
            stock_id: 持仓股票ID
            limit: 返回记录数量限制
            
        Returns:
            分析历史记录列表（按时间倒序）
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                SELECT * FROM portfolio_analysis_history 
                WHERE portfolio_stock_id = ?
                ORDER BY analysis_time DESC
                LIMIT ?
            ''', (stock_id, limit))
            
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
            
        finally:
            conn.close()
    
    def get_latest_analysis_history(self, stock_id: int, limit: int = 10) -> List[Dict]:
        """
        获取股票的最新分析历史记录（按时间倒序）
        
        这是 get_analysis_history 的别名方法，用于保持代码兼容性
        
        Args:
            stock_id: 持仓股票ID
            limit: 返回记录数量限制
            
        Returns:
            分析历史记录列表（按时间倒序）
        """
        return self.get_analysis_history(stock_id, limit)
    
    def get_latest_analysis(self, stock_id: int) -> Optional[Dict]:
        """
        获取股票的最新一次分析记录
        
        Args:
            stock_id: 持仓股票ID
            
        Returns:
            最新分析记录字典，不存在则返回None
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                SELECT * FROM portfolio_analysis_history 
                WHERE portfolio_stock_id = ?
                ORDER BY analysis_time DESC
                LIMIT 1
            ''', (stock_id,))
            
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
            
        finally:
            conn.close()
    
    def get_rating_changes(self, stock_id: int, days: int = 30) -> List[Tuple[str, str, str]]:
        """
        获取股票在指定天数内的评级变化
        
        Args:
            stock_id: 持仓股票ID
            days: 查询天数
            
        Returns:
            评级变化列表 [(时间, 旧评级, 新评级), ...]
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                SELECT analysis_time, rating 
                FROM portfolio_analysis_history 
                WHERE portfolio_stock_id = ?
                AND analysis_time >= datetime('now', '-' || ? || ' days')
                ORDER BY analysis_time ASC
            ''', (stock_id, days))
            
            rows = cursor.fetchall()
            
            changes = []
            for i in range(1, len(rows)):
                prev_rating = rows[i-1]['rating']
                curr_rating = rows[i]['rating']
                if prev_rating != curr_rating:
                    changes.append((
                        rows[i]['analysis_time'],
                        prev_rating,
                        curr_rating
                    ))
            
            return changes
            
        finally:
            conn.close()
    
    def delete_old_analysis(self, days: int = 90) -> int:
        """
        删除超过指定天数的分析历史记录
        
        Args:
            days: 保留天数
            
        Returns:
            删除的记录数量
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                DELETE FROM portfolio_analysis_history 
                WHERE analysis_time < datetime('now', '-' || ? || ' days')
            ''', (days,))
            
            conn.commit()
            deleted_count = cursor.rowcount
            print(f"[OK] 清理历史分析记录: 删除 {deleted_count} 条记录")
            return deleted_count
            
        except Exception as e:
            print(f"[ERROR] 清理历史分析记录失败: {e}")
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def get_all_latest_analysis(self) -> List[Dict]:
        """
        获取所有持仓股票的最新分析记录
        
        Returns:
            包含股票信息和最新分析的字典列表
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                SELECT 
                    s.*,
                    h.rating, h.confidence, h.current_price, h.target_price,
                    h.entry_min, h.entry_max, h.take_profit, h.stop_loss,
                    h.analysis_time
                FROM portfolio_stocks s
                LEFT JOIN (
                    SELECT h1.*
                    FROM portfolio_analysis_history h1
                    INNER JOIN (
                        SELECT portfolio_stock_id, MAX(analysis_time) as max_time
                        FROM portfolio_analysis_history
                        GROUP BY portfolio_stock_id
                    ) h2
                    ON h1.portfolio_stock_id = h2.portfolio_stock_id 
                    AND h1.analysis_time = h2.max_time
                ) h ON s.id = h.portfolio_stock_id
                ORDER BY s.created_at DESC
            ''')
            
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
            
        finally:
            conn.close()

    # ==================== 批量分析任务操作 ====================

    def create_analysis_task(
        self,
        *,
        stock_codes: List[str],
        mode: str,
        period: str,
        selected_agents: Optional[List[str]],
        max_workers: int,
        sync_monitor: bool = False,
        send_notification: bool = False,
    ) -> int:
        """创建持仓批量分析任务，返回可跨页面查询的任务 ID。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                '''
                INSERT INTO portfolio_analysis_tasks
                (stock_codes, mode, period, selected_agents, max_workers, sync_monitor,
                 send_notification, total,
                 status, stage, progress, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', '等待执行', 0, ?, ?)
                ''',
                (
                    json.dumps(stock_codes, ensure_ascii=False),
                    mode,
                    period,
                    json.dumps(selected_agents or [], ensure_ascii=False),
                    max_workers,
                    int(sync_monitor),
                    int(send_notification),
                    len(stock_codes),
                    datetime.now(),
                    datetime.now(),
                ),
            )
            conn.commit()
            return cursor.lastrowid
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_analysis_task(self, task_id: int, **kwargs) -> bool:
        """更新任务状态；仅允许任务服务维护的字段。"""
        allowed_fields = {
            'completed', 'succeeded', 'failed', 'status', 'stage', 'progress',
            'result_summary', 'result_items', 'error', 'started_at', 'completed_at',
        }
        updates = {key: value for key, value in kwargs.items() if key in allowed_fields}
        if not updates:
            return False
        for field in ('result_summary', 'result_items'):
            if field in updates and isinstance(updates[field], (dict, list)):
                updates[field] = json.dumps(updates[field], ensure_ascii=False)
        updates['updated_at'] = datetime.now()
        set_clause = ', '.join(f'{field} = ?' for field in updates)
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                f'UPDATE portfolio_analysis_tasks SET {set_clause} WHERE id = ?',
                [*updates.values(), task_id],
            )
            conn.commit()
            return cursor.rowcount > 0
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_analysis_task(self, task_id: int) -> Optional[Dict]:
        """读取任务，并将 JSON 字段还原为 API/页面可直接使用的结构。"""
        conn = self._get_connection()
        try:
            row = conn.execute(
                'SELECT * FROM portfolio_analysis_tasks WHERE id = ?', (task_id,)
            ).fetchone()
            if row is None:
                return None
            task = dict(row)
            for field, default in (
                ('stock_codes', []), ('selected_agents', []), ('result_summary', None),
                ('result_items', []),
            ):
                value = task.get(field)
                if value is not None:
                    try:
                        task[field] = json.loads(value)
                    except (TypeError, json.JSONDecodeError):
                        task[field] = default
            return task
        finally:
            conn.close()

    def mark_unfinished_analysis_tasks_interrupted(self) -> int:
        """服务重启后，不能继续执行的持仓任务标记为中断。"""
        now = datetime.now()
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                '''
                UPDATE portfolio_analysis_tasks
                SET status = 'interrupted',
                    stage = '服务已重启，请重新发起分析',
                    completed_at = ?,
                    updated_at = ?
                WHERE status IN ('queued', 'running')
                ''',
                (now, now),
            )
            conn.commit()
            return cursor.rowcount
        finally:
            conn.close()

    # ==================== 持仓盯仓复盘 ====================

    def create_holding_review_task(self, stock_id: int, trigger_type: str) -> int:
        """创建可查询的持仓复盘任务，避免 HTTP 请求等待整套研究完成。"""
        now = datetime.now()
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                '''
                INSERT INTO holding_review_tasks
                (portfolio_stock_id, trigger_type, status, stage, progress, created_at, updated_at)
                VALUES (?, ?, 'queued', '等待开始复盘', 0, ?, ?)
                ''', (stock_id, trigger_type, now, now),
            )
            conn.commit()
            return int(cursor.lastrowid)
        finally:
            conn.close()

    def update_holding_review_task(self, task_id: int, **kwargs) -> bool:
        allowed = {'status', 'stage', 'progress', 'review_id', 'error', 'started_at', 'completed_at'}
        updates = {key: value for key, value in kwargs.items() if key in allowed}
        if not updates:
            return False
        updates['updated_at'] = datetime.now()
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            clause = ', '.join(f'{field} = ?' for field in updates)
            cursor.execute(f'UPDATE holding_review_tasks SET {clause} WHERE id = ?', [*updates.values(), task_id])
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def get_holding_review_task(self, task_id: int) -> Optional[Dict]:
        conn = self._get_connection()
        try:
            row = conn.execute('SELECT * FROM holding_review_tasks WHERE id = ?', (task_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def has_active_holding_review_task(self, stock_id: int) -> bool:
        conn = self._get_connection()
        try:
            row = conn.execute(
                "SELECT 1 FROM holding_review_tasks WHERE portfolio_stock_id = ? AND status IN ('queued', 'running') LIMIT 1",
                (stock_id,),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def save_holding_review(
        self, *, stock_id: int, review_date: str, trigger_type: str, status: str,
        current_price: Optional[float], pnl_percent: Optional[float], summary: str,
        if_held: str, watch_signals: List[str], analysis_record_id: Optional[int], data_quality: str,
        report: Optional[Dict[str, Any]] = None,
    ) -> int:
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                '''
                INSERT INTO holding_reviews
                (portfolio_stock_id, review_date, trigger_type, status, current_price, pnl_percent,
                 summary, if_held, watch_signals, analysis_record_id, data_quality, report_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(portfolio_stock_id, review_date, trigger_type) DO UPDATE SET
                    status=excluded.status, current_price=excluded.current_price,
                    pnl_percent=excluded.pnl_percent, summary=excluded.summary, if_held=excluded.if_held,
                    watch_signals=excluded.watch_signals, analysis_record_id=excluded.analysis_record_id,
                    data_quality=excluded.data_quality, report_json=excluded.report_json, created_at=excluded.created_at
                ''',
                (stock_id, review_date, trigger_type, status, current_price, pnl_percent,
                 summary, if_held, json.dumps(watch_signals, ensure_ascii=False), analysis_record_id,
                 data_quality, json.dumps(report or {}, ensure_ascii=False), datetime.now()),
            )
            conn.commit()
            row = cursor.execute(
                'SELECT id FROM holding_reviews WHERE portfolio_stock_id = ? AND review_date = ? AND trigger_type = ?',
                (stock_id, review_date, trigger_type),
            ).fetchone()
            return int(row['id'])
        finally:
            conn.close()

    def list_holding_reviews(self, stock_id: int, limit: int = 20) -> List[Dict]:
        conn = self._get_connection()
        try:
            rows = conn.execute(
                'SELECT * FROM holding_reviews WHERE portfolio_stock_id = ? ORDER BY created_at DESC LIMIT ?',
                (stock_id, limit),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                try:
                    item['watch_signals'] = json.loads(item.get('watch_signals') or '[]')
                except json.JSONDecodeError:
                    item['watch_signals'] = []
                try:
                    item['report'] = json.loads(item.get('report_json') or '{}')
                except json.JSONDecodeError:
                    item['report'] = {}
                item.pop('report_json', None)
                result.append(item)
            return result
        finally:
            conn.close()

    def get_latest_holding_review(self, stock_id: int) -> Optional[Dict]:
        reviews = self.list_holding_reviews(stock_id, 1)
        return reviews[0] if reviews else None

    def create_holding_alert(self, *, stock_id: int, review_id: int, level: str, title: str, message: str) -> int:
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            # 预警是“当前持仓状态”，不是每次复盘的事件流水。
            # 同一持仓始终更新为最新一条，避免页面堆叠重复预警。
            current = cursor.execute(
                'SELECT id FROM holding_alerts WHERE portfolio_stock_id = ? ORDER BY created_at DESC, id DESC LIMIT 1',
                (stock_id,),
            ).fetchone()
            now = datetime.now()
            if current:
                alert_id = int(current['id'])
                cursor.execute(
                    '''UPDATE holding_alerts
                       SET review_id = ?, level = ?, title = ?, message = ?, is_read = 0, created_at = ?
                       WHERE id = ?''',
                    (review_id, level, title, message, now, alert_id),
                )
                cursor.execute(
                    'DELETE FROM holding_alerts WHERE portfolio_stock_id = ? AND id <> ?',
                    (stock_id, alert_id),
                )
            else:
                cursor.execute(
                    '''INSERT INTO holding_alerts
                       (portfolio_stock_id, review_id, level, title, message, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)''',
                    (stock_id, review_id, level, title, message, now),
                )
                alert_id = int(cursor.lastrowid)
            conn.commit()
            return alert_id
        finally:
            conn.close()

    def clear_holding_alerts(self, stock_id: int) -> int:
        """最新复盘已无预警时，清除该持仓的过期当前预警。"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute('DELETE FROM holding_alerts WHERE portfolio_stock_id = ?', (stock_id,))
            conn.commit()
            return cursor.rowcount
        finally:
            conn.close()

    def list_holding_alerts(self, *, stock_id: Optional[int] = None, limit: int = 30) -> List[Dict]:
        conn = self._get_connection()
        try:
            latest_only = '''
                SELECT alert.* FROM holding_alerts alert
                WHERE NOT EXISTS (
                    SELECT 1 FROM holding_alerts newer
                    WHERE newer.portfolio_stock_id = alert.portfolio_stock_id
                      AND (newer.created_at > alert.created_at
                           OR (newer.created_at = alert.created_at AND newer.id > alert.id))
                )
            '''
            if stock_id is None:
                rows = conn.execute(latest_only + ' ORDER BY created_at DESC, id DESC LIMIT ?', (limit,)).fetchall()
            else:
                rows = conn.execute(
                    latest_only + ' AND alert.portfolio_stock_id = ? ORDER BY created_at DESC, id DESC LIMIT ?',
                    (stock_id, limit),
                ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()


# 创建全局数据库实例
portfolio_db = PortfolioDB()


if __name__ == "__main__":
    # 测试代码
    print("=" * 50)
    print("持仓股票数据库测试")
    print("=" * 50)
    
    # 初始化数据库
    db = PortfolioDB("test_portfolio.db")
    
    # 测试添加股票
    try:
        stock_id = db.add_stock("600519", "贵州茅台", 1650.5, 100, "长期持有")
        print(f"\n添加股票ID: {stock_id}")
    except ValueError as e:
        print(f"\n{e}")
    
    # 测试查询所有股票
    print("\n所有持仓股票:")
    stocks = db.get_all_stocks()
    for stock in stocks:
        print(f"  {stock['code']} {stock['name']}")
    
    # 测试保存分析历史
    if stocks:
        stock_id = stocks[0]['id']
        analysis_id = db.save_analysis(
            stock_id, "买入", 8.5, 1700.0, 1850.0,
            1600.0, 1650.0, 1900.0, 1500.0,
            "技术面和基本面均良好"
        )
        print(f"\n保存分析记录ID: {analysis_id}")
        
        # 查询分析历史
        print(f"\n股票 {stocks[0]['code']} 的分析历史:")
        history = db.get_analysis_history(stock_id)
        for h in history:
            print(f"  {h['analysis_time']}: {h['rating']} (信心度: {h['confidence']})")
    
    print("\n[OK] 数据库测试完成")
