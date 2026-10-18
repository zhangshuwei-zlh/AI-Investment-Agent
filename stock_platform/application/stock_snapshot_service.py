"""单股展示所需的行情快照应用服务。"""
from __future__ import annotations

from typing import Callable, Optional

from stock_platform.data_sources.adapters.stock_data import StockDataFetcher


class StockSnapshotService:
    """协调行情、技术指标读取，隔离展示层与数据源适配器。"""

    def __init__(self, fetcher_factory: Callable[[], StockDataFetcher] = StockDataFetcher) -> None:
        self.fetcher_factory = fetcher_factory

    def load(self, symbol: str, period: str) -> tuple[dict, Optional[object], Optional[dict]]:
        fetcher = self.fetcher_factory()
        stock_info = fetcher.get_stock_info(symbol)
        stock_data = fetcher.get_stock_data(symbol, period)
        if isinstance(stock_data, dict) and "error" in stock_data:
            return stock_info, None, None
        stock_data_with_indicators = fetcher.calculate_technical_indicators(stock_data)
        indicators = fetcher.get_latest_indicators(stock_data_with_indicators)
        return stock_info, stock_data_with_indicators, indicators
