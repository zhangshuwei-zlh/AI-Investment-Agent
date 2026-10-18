"""持仓分析完成后的统一后处理。"""
from __future__ import annotations

import re
from typing import Any, Optional

from stock_platform.application.portfolio.portfolio_manager import PortfolioManager, portfolio_manager


class PortfolioAnalysisPostProcessor:
    """保存分析历史，并按任务配置同步监控和发送通知。"""

    def __init__(
        self,
        *,
        portfolio: PortfolioManager = portfolio_manager,
        monitor_repository: Optional[Any] = None,
        notifier: Optional[Any] = None,
    ) -> None:
        self.portfolio = portfolio
        self.monitor_repository = monitor_repository
        self.notifier = notifier

    def process(
        self,
        analysis_results: dict,
        *,
        sync_monitor: bool,
        send_notification: bool,
    ) -> dict:
        """执行可选后处理并返回可安全持久化的摘要。"""
        saved_ids = self.portfolio.save_analysis_results(analysis_results)
        sync_result = None
        if sync_monitor:
            sync_result = self.sync_to_monitor(analysis_results)

        notification_sent = False
        if send_notification:
            notification_sent = self.send_notification(analysis_results, sync_result)

        return {
            "saved_analysis_ids": saved_ids,
            "sync_result": sync_result,
            "notification_sent": notification_sent,
        }

    def sync_to_monitor(self, analysis_results: dict) -> dict:
        """将拥有完整交易区间的自动监测持仓批量同步到监控仓库。"""
        monitors = []
        skipped = 0
        for item in analysis_results.get("results", []):
            code = item.get("code")
            result = item.get("result", {})
            stock = self.portfolio.db.get_stock_by_code(code) if code else None
            if not result.get("success") or not stock or not stock.get("auto_monitor"):
                continue
            decision = result.get("final_decision", {})
            entry_min, entry_max = self._range(decision.get("entry_range"))
            take_profit = self._number(decision.get("take_profit"))
            stop_loss = self._number(decision.get("stop_loss"))
            if not all(value is not None and value > 0 for value in (entry_min, entry_max, take_profit, stop_loss)):
                skipped += 1
                continue
            stock_info = result.get("stock_info", {})
            monitors.append({
                "code": code,
                "name": stock_info.get("name", stock.get("name", code)),
                "rating": decision.get("rating", "持有"),
                "entry_min": entry_min,
                "entry_max": entry_max,
                "take_profit": take_profit,
                "stop_loss": stop_loss,
                "check_interval": 60,
                "notification_enabled": True,
            })
        if not monitors:
            return {"added": 0, "updated": 0, "failed": skipped, "total": 0}
        try:
            repository = self.monitor_repository
            if repository is None:
                from stock_platform.repositories.monitoring.monitor_repository import monitor_db
                repository = monitor_db
            result = repository.batch_add_or_update_monitors(monitors)
            result.setdefault("failed", 0)
            result["failed"] += skipped
            return result
        except Exception as error:
            return {"added": 0, "updated": 0, "failed": len(monitors) + skipped, "total": len(monitors), "error": str(error)}

    def send_notification(self, analysis_results: dict, sync_result: Optional[dict]) -> bool:
        try:
            notifier = self.notifier
            if notifier is None:
                from stock_platform.infrastructure.notifications.notification_service import notification_service
                notifier = notification_service
            return bool(notifier.send_portfolio_analysis_notification(analysis_results, sync_result))
        except Exception:
            return False

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        numbers = re.findall(r"\d+\.?\d*", str(value or ""))
        return float(numbers[0]) if numbers else None

    @classmethod
    def _range(cls, value: Any) -> tuple[Optional[float], Optional[float]]:
        if not isinstance(value, str) or "-" not in value:
            return None, None
        left, right = value.split("-", 1)
        return cls._number(left), cls._number(right)
