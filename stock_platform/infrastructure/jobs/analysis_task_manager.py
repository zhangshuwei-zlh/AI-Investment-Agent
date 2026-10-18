"""轻量级股票分析后台任务管理。

任务状态保存在 SQLite；执行器只负责让任务脱离浏览器页面会话运行。
适合本地单用户调试，不依赖 Redis、Celery 或额外服务。
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock
from typing import Callable, Dict, Hashable, Optional


class AnalysisTaskManager:
    def __init__(self, max_workers: int = 1) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="stock-analysis",
        )
        # 不同任务域可以使用 ("portfolio", 1) 这样的复合键，避免各自
        # 数据库的自增 ID 在同一进程内相互覆盖。
        self._futures: Dict[Hashable, Future] = {}
        self._lock = Lock()

    def submit(self, task_id: Hashable, worker: Callable[[], None]) -> Future:
        """提交任务。future 仅用于进程内观察；真实状态以数据库为准。"""
        future = self._executor.submit(worker)
        with self._lock:
            self._futures[task_id] = future
        future.add_done_callback(lambda _: self._remove(task_id))
        return future

    def is_running(self, task_id: Hashable) -> Optional[bool]:
        with self._lock:
            future = self._futures.get(task_id)
        return None if future is None else not future.done()

    def _remove(self, task_id: Hashable) -> None:
        with self._lock:
            self._futures.pop(task_id, None)


analysis_task_manager = AnalysisTaskManager()
