"""单股行情图表应用服务。"""

from __future__ import annotations

from copy import deepcopy
from threading import Lock
from time import monotonic
from typing import Any, Callable

from stock_platform.data_sources.adapters.stock_data import StockDataFetcher


class StockChartService:
    """把数据源的 DataFrame 转换为稳定的 HTTP 图表数据契约。"""

    cache_ttl_seconds = 300

    def __init__(self, fetcher_factory: Callable[[], StockDataFetcher] = StockDataFetcher) -> None:
        self.fetcher_factory = fetcher_factory
        self._cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
        self._cache_lock = Lock()

    @staticmethod
    def _number(value: Any) -> float | None:
        try:
            if value is None:
                return None
            number = float(value)
            return number if number == number else None
        except (TypeError, ValueError):
            return None

    def load(self, symbol: str, period: str) -> dict[str, Any]:
        normalized_symbol = symbol.strip().upper()
        cache_key = (normalized_symbol, period)
        now = monotonic()
        with self._cache_lock:
            cached = self._cache.get(cache_key)
            if cached and now - cached[0] < self.cache_ttl_seconds:
                return deepcopy(cached[1])

        # 图表只需要 K 线。不要通过 StockSnapshotService 读取股票详情，
        # 否则会额外触发外部基本信息源的重试，首屏会无谓地多等数秒。
        fetcher = self.fetcher_factory()
        stock_data = fetcher.get_stock_data(normalized_symbol, period)
        if stock_data is None or getattr(stock_data, "empty", True):
            raise ValueError("暂无可用于绘图的历史行情数据")
        stock_data = fetcher.calculate_technical_indicators(stock_data)

        points = []
        for index, row in stock_data.tail(180).iterrows():
            close = self._number(row.get("Close"))
            if close is None:
                continue
            points.append({
                "date": str(index)[:10],
                "open": self._number(row.get("Open")),
                "high": self._number(row.get("High")),
                "low": self._number(row.get("Low")),
                "close": close,
                "volume": self._number(row.get("Volume")),
                "ma5": self._number(row.get("MA5")),
                "ma20": self._number(row.get("MA20")),
            })
        if not points:
            raise ValueError("历史行情不包含有效收盘价")
        result = {"symbol": normalized_symbol, "period": period, "points": points}
        with self._cache_lock:
            self._cache[cache_key] = (monotonic(), result)
        return deepcopy(result)
