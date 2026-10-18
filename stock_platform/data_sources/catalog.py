"""数据源目录。

目录先描述当前系统已有的数据源，Tool 负责实际调用。这样可以逐步增加
健康检查、优先级、限流和 fallback，而不用让 Agent 了解底层供应商。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DataSourceDescriptor:
    name: str
    provider: str
    capability: str
    enabled: bool = True
    priority: int = 100


class DataSourceCatalog:
    def __init__(self, descriptors: list[DataSourceDescriptor] | None = None):
        self._items = {item.name: item for item in descriptors or []}

    def register(self, descriptor: DataSourceDescriptor) -> None:
        self._items[descriptor.name] = descriptor

    def get(self, name: str) -> DataSourceDescriptor | None:
        return self._items.get(name)

    def list(self) -> list[DataSourceDescriptor]:
        return sorted(self._items.values(), key=lambda item: (item.capability, item.priority, item.name))


def default_catalog() -> DataSourceCatalog:
    return DataSourceCatalog(
        [
            DataSourceDescriptor("stock_data", "AKShare/Tencent", "market_data", priority=10),
            DataSourceDescriptor("financial_data", "AKShare", "financial_data", priority=20),
            DataSourceDescriptor("fund_flow_eastmoney", "EastMoney public API", "fund_flow", priority=10),
            DataSourceDescriptor("fund_flow_ths_snapshot", "AKShare/同花顺公开快照", "fund_flow", priority=20),
            DataSourceDescriptor("market_sentiment_data", "AKShare", "sentiment", priority=30),
            DataSourceDescriptor("qstock_news_data", "EastMoney/Sina/CLS", "news", priority=30),
            DataSourceDescriptor("risk_data_fetcher", "AKShare", "risk", priority=30),
        ]
    )
