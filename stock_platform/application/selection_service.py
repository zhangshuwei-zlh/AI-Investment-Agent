"""传统选股器的 HTTP 应用服务入口。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .strategy_service import to_jsonable


SELECTIONS = (
    {
        "id": "low-price-bull",
        "label": "低价擒牛",
        "icon": "🐂",
        "description": "低价、高净利增长的沪深 A 股筛选",
        "highlights": ["股价低于 10 元", "净利润增长率不低于 100%", "排除 ST 与高波动板块"],
    },
    {
        "id": "small-cap",
        "label": "小市值策略",
        "icon": "📊",
        "description": "小盘高成长股票筛选",
        "highlights": ["总市值不高于 50 亿", "营收增长率不低于 10%", "净利润增长率不低于 100%"],
    },
    {
        "id": "profit-growth",
        "label": "净利增长",
        "icon": "📈",
        "description": "稳健成长股票筛选",
        "highlights": ["净利润同比增长", "排除 ST 与高波动板块", "按成交额筛选"],
    },
    {
        "id": "value-stock",
        "label": "低估值策略",
        "icon": "💎",
        "description": "低 PE、低 PB、高股息、低负债的价值筛选",
        "highlights": ["PE 不高于 20", "PB 不高于 1.5", "股息率不低于 1%"],
    },
)


class SelectionService:
    """将旧选股器统一成可序列化的应用层用例。"""

    def __init__(self, runners: Mapping[str, Callable[[int], tuple[bool, Any, str]]] | None = None) -> None:
        self._runners = dict(runners or {})

    def list_selections(self) -> list[dict[str, Any]]:
        return [dict(item) for item in SELECTIONS]

    def run(self, selection_id: str, top_n: int = 10) -> dict[str, Any]:
        runner = self._runners.get(selection_id) or getattr(self, f"_run_{selection_id.replace('-', '_')}", None)
        if runner is None:
            raise ValueError(f"不支持的选股策略：{selection_id}")
        success, data, message = runner(top_n)
        return {
            "success": bool(success),
            "message": str(message),
            "selection_id": selection_id,
            "items": to_jsonable(data) if data is not None else [],
        }

    @staticmethod
    def _run_low_price_bull(top_n: int) -> tuple[bool, Any, str]:
        from stock_platform.application.selection.low_price_bull_selector import LowPriceBullSelector

        return LowPriceBullSelector().get_low_price_stocks(top_n=top_n)

    @staticmethod
    def _run_small_cap(top_n: int) -> tuple[bool, Any, str]:
        from stock_platform.application.selection.small_cap_selector import SmallCapSelector

        return SmallCapSelector().get_small_cap_stocks(top_n=top_n)

    @staticmethod
    def _run_profit_growth(top_n: int) -> tuple[bool, Any, str]:
        from stock_platform.application.selection.profit_growth_selector import ProfitGrowthSelector

        return ProfitGrowthSelector().get_profit_growth_stocks(top_n=top_n)

    @staticmethod
    def _run_value_stock(top_n: int) -> tuple[bool, Any, str]:
        from stock_platform.application.selection.value_stock_selector import ValueStockSelector

        return ValueStockSelector().get_value_stocks(top_n=top_n)
