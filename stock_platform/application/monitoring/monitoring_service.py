"""通用股票监控应用服务。"""

from __future__ import annotations

from typing import Optional

from stock_platform.application.monitoring.stock_monitor_service import StockMonitorService, monitor_service
from stock_platform.infrastructure.notifications.notification_service import NotificationService, notification_service
from stock_platform.infrastructure.trading.miniqmt_interface import get_miniqmt_status, miniqmt
from stock_platform.repositories.monitoring.monitor_repository import StockMonitorDatabase, monitor_db


class MonitoringService:
    """将监控仓储与运行中的价格监控器组合为页面/API 用例。"""

    def __init__(
        self,
        *,
        repository: StockMonitorDatabase = monitor_db,
        runner: StockMonitorService = monitor_service,
        notifier: NotificationService = notification_service,
    ) -> None:
        self.repository = repository
        self.runner = runner
        self.notifier = notifier

    @property
    def is_running(self) -> bool:
        return self.runner.running

    def list_stocks(self) -> list[dict]:
        return self.repository.get_monitored_stocks()

    def is_monitored(self, symbol: str) -> bool:
        return any(stock["symbol"] == symbol for stock in self.list_stocks())

    def summary(self) -> dict:
        stocks = self.list_stocks()
        return {
            "monitored_stock_count": len(stocks),
            "pending_notification_count": len(self.repository.get_pending_notifications()),
            "monitoring_active": self.runner.running,
        }

    def start_monitoring(self) -> None:
        self.runner.start_monitoring()

    def stop_monitoring(self) -> None:
        self.runner.stop_monitoring()

    def add_stock(
        self,
        *,
        symbol: str,
        name: str,
        rating: str,
        entry_range: dict[str, float],
        take_profit: Optional[float],
        stop_loss: Optional[float],
        check_interval: int = 30,
        notification_enabled: bool = True,
        quant_enabled: bool = False,
        quant_config: Optional[dict] = None,
        refresh_price: bool = False,
    ) -> int:
        if entry_range.get("min", 0) <= 0 or entry_range.get("max", 0) <= entry_range.get("min", 0):
            raise ValueError("进场区间必须为正数，且最高价大于最低价")
        if not symbol.strip() or not name.strip():
            raise ValueError("股票代码和名称不能为空")

        stock_id = self.repository.add_monitored_stock(
            symbol=symbol.strip(),
            name=name.strip(),
            rating=rating,
            entry_range=entry_range,
            take_profit=take_profit,
            stop_loss=stop_loss,
            check_interval=check_interval,
            notification_enabled=notification_enabled,
            quant_enabled=quant_enabled,
            quant_config=quant_config,
        )
        if refresh_price:
            self.runner.manual_update_stock(stock_id)
        return stock_id

    def refresh_stock(self, stock_id: int) -> bool:
        return self.runner.manual_update_stock(stock_id)

    def get_stock(self, stock_id: int) -> Optional[dict]:
        stock = self.repository.get_stock_by_id(stock_id)
        if stock is None:
            return None
        # 详情查询的历史实现未返回 created_at/updated_at；向列表 DTO 对齐，
        # 让前端和 API 使用稳定的一份契约。
        summary = next((item for item in self.list_stocks() if item["id"] == stock_id), {})
        for key in ("created_at", "updated_at"):
            if key in summary:
                stock[key] = summary[key]
        return stock

    def update_stock(
        self,
        *,
        stock_id: int,
        rating: str,
        entry_range: dict[str, float],
        take_profit: Optional[float],
        stop_loss: Optional[float],
        check_interval: int,
        notification_enabled: bool,
        quant_enabled: bool,
        quant_config: Optional[dict],
    ) -> bool:
        if entry_range.get("min", 0) <= 0 or entry_range.get("max", 0) <= entry_range.get("min", 0):
            raise ValueError("进场区间必须为正数，且最高价大于最低价")
        return self.repository.update_monitored_stock(
            stock_id=stock_id,
            rating=rating,
            entry_range=entry_range,
            take_profit=take_profit,
            stop_loss=stop_loss,
            check_interval=check_interval,
            notification_enabled=notification_enabled,
            quant_enabled=quant_enabled,
            quant_config=quant_config,
        )

    def delete_stock(self, stock_id: int) -> bool:
        return self.repository.remove_monitored_stock(stock_id)

    def set_notification_enabled(self, stock_id: int, enabled: bool) -> bool:
        return self.repository.toggle_notification(stock_id, enabled)

    def recent_notifications(self, limit: int = 10) -> list[dict]:
        return self.repository.get_all_recent_notifications(limit=limit)

    def mark_all_notifications_read(self) -> None:
        self.repository.mark_all_notifications_sent()

    def clear_notifications(self) -> None:
        self.repository.clear_all_notifications()

    def email_config_status(self) -> dict:
        return self.notifier.get_email_config_status()

    def send_test_email(self) -> tuple[bool, str]:
        return self.notifier.send_test_email()

    def scheduler_state(self) -> dict:
        scheduler = self.runner.get_scheduler()
        return {"status": scheduler.get_status(), "config": dict(scheduler.config)}

    def update_scheduler_config(self, **kwargs) -> None:
        self.runner.get_scheduler().update_config(**kwargs)

    def start_scheduler(self) -> None:
        self.runner.get_scheduler().start_scheduler()

    def stop_scheduler(self) -> None:
        self.runner.get_scheduler().stop_scheduler()

    def quant_status(self) -> dict:
        return get_miniqmt_status()

    def connect_quant(self) -> tuple[bool, str]:
        return miniqmt.connect()

    def disconnect_quant(self) -> bool:
        return miniqmt.disconnect()

    def quant_stocks(self) -> list[dict]:
        return [stock for stock in self.list_stocks() if stock.get("quant_enabled", False)]

    def management_summary(self) -> dict:
        summary = self.summary()
        summary["stocks_needing_update"] = len(self.runner.get_stocks_needing_update())
        return summary
