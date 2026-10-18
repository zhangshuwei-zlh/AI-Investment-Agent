"""轻量日终盯仓调度器。

工作日 15:10 后只触发一次，并仅处理用户已启用、资料完整的真实持仓。预警
只存入本地应用内列表；不会擅自向外部渠道发送交易指令或通知。
"""

from __future__ import annotations

import threading
from datetime import date, datetime

from stock_platform.application.portfolio.holding_review_service import HoldingReviewService


class HoldingReviewScheduler:
    def __init__(self, service: HoldingReviewService, *, after_close: str = "15:10"):
        self.service = service
        self.after_close = after_close
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_run_date: date | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="holding-review-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def run_due(self, now: datetime | None = None) -> list[int]:
        now = now or datetime.now()
        if now.weekday() >= 5 or now.strftime("%H:%M") < self.after_close:
            return []
        if self._last_run_date == now.date():
            return []
        self._last_run_date = now.date()
        return self.service.submit_end_of_day_reviews()

    def _loop(self) -> None:
        while not self._stop.wait(30):
            try:
                self.run_due()
            except Exception as exc:
                print(f"[WARN] 日终盯仓调度失败: {exc}")
