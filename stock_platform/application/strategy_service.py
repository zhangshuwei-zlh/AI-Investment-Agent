"""策略工作流的应用层入口。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any


STRATEGIES = (
    {"id": "main-force", "label": "主力选股", "description": "资金流、行业与基本面综合选股"},
    {"id": "longhubang", "label": "龙虎榜", "description": "龙虎榜数据、游资与题材综合分析"},
    {"id": "news-flow", "label": "新闻流", "description": "多平台新闻流量、情绪与 AI 研判"},
    {"id": "sector", "label": "板块策略", "description": "市场数据、板块轮动与预测"},
    {"id": "macro-analysis", "label": "宏观分析", "description": "宏观指标与行业映射"},
    {"id": "macro-cycle", "label": "宏观周期", "description": "康波长波与美林时钟分析"},
)


def to_jsonable(value: Any) -> Any:
    """把 workflow 返回的 DataFrame、时间和数值对象转换为 API 可返回的数据。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "to_dict") and hasattr(value, "columns"):
        return [to_jsonable(item) for item in value.to_dict(orient="records")]
    if isinstance(value, Mapping):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item) for item in value]
    if hasattr(value, "item"):
        try:
            return to_jsonable(value.item())
        except (ValueError, TypeError):
            pass
    return str(value)


class StrategyService:
    """供 API 调用的策略用例；工作流仅在实际运行时才延迟导入。"""

    def __init__(self, runners: Mapping[str, Callable[[dict[str, Any]], dict[str, Any]]] | None = None):
        self._runners = dict(runners or {})

    def list_strategies(self) -> list[dict[str, str]]:
        return [dict(strategy) for strategy in STRATEGIES]

    def run(self, strategy_id: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        runner = self._runners.get(strategy_id) or getattr(self, f"_run_{strategy_id.replace('-', '_')}", None)
        if runner is None:
            raise ValueError(f"不支持的策略：{strategy_id}")
        return to_jsonable(runner(dict(options or {})))

    @staticmethod
    def _run_main_force(options: dict[str, Any]) -> dict[str, Any]:
        from stock_platform.workflows.selection.main_force_analysis import MainForceAnalyzer

        analyzer = MainForceAnalyzer(model=options.get("model"))
        result = analyzer.run_full_analysis(
            start_date=options.get("start_date"), days_ago=options.get("days_ago"),
            final_n=options.get("final_n"), max_range_change=options.get("max_range_change"),
            min_market_cap=options.get("min_market_cap"), max_market_cap=options.get("max_market_cap"),
        )
        result["analyst_reports"] = {
            "fund_flow": getattr(analyzer, "fund_flow_analysis", None),
            "industry": getattr(analyzer, "industry_analysis", None),
            "fundamental": getattr(analyzer, "fundamental_analysis", None),
        }
        result["candidates"] = getattr(analyzer, "raw_stocks", None)
        return result

    @staticmethod
    def _run_longhubang(options: dict[str, Any]) -> dict[str, Any]:
        from stock_platform.workflows.strategy.longhubang_workflow import LonghubangEngine

        return LonghubangEngine(model=options.get("model")).run_comprehensive_analysis(
            date=options.get("date"), days=int(options.get("days", 1))
        )

    @staticmethod
    def _run_news_flow(options: dict[str, Any]) -> dict[str, Any]:
        from stock_platform.workflows.strategy.news_flow_workflow import NewsFlowEngine

        return NewsFlowEngine().run_full_analysis(
            platforms=options.get("platforms"), category=options.get("category"),
            include_ai=bool(options.get("include_ai", True)),
        )

    @staticmethod
    def _run_sector(options: dict[str, Any]) -> dict[str, Any]:
        from stock_platform.data_sources.adapters.sector_strategy_data import SectorStrategyDataFetcher
        from stock_platform.workflows.strategy.sector_strategy_workflow import SectorStrategyEngine

        data = SectorStrategyDataFetcher().get_cached_data_with_fallback()
        if not data.get("success"):
            return {"success": False, "error": "板块策略数据获取失败", "data": data}
        result = SectorStrategyEngine(model=options.get("model")).run_comprehensive_analysis(data)
        if data.get("from_cache") or data.get("cache_warning"):
            result["cache_meta"] = {
                "from_cache": bool(data.get("from_cache")),
                "cache_warning": data.get("cache_warning", ""),
                "data_timestamp": data.get("timestamp"),
            }
        return result

    @staticmethod
    def _run_macro_analysis(options: dict[str, Any]) -> dict[str, Any]:
        from stock_platform.workflows.strategy.macro_analysis_workflow import MacroAnalysisEngine

        return MacroAnalysisEngine(model=options.get("model")).run_full_analysis()

    @staticmethod
    def _run_macro_cycle(options: dict[str, Any]) -> dict[str, Any]:
        from stock_platform.workflows.strategy.macro_cycle_workflow import MacroCycleEngine

        return MacroCycleEngine(model=options.get("model")).run_full_analysis()
