"""单股研究工作流入口。

历史版本在此处顺序调用六个 Prompt、讨论器和共识器。现在它只负责把应用
层提供的研究输入交给 LangGraph；图中每个岗位均有独立状态、工具权限、
报告校验和定向质询规则。
"""

from __future__ import annotations

from typing import Any, Callable

from stock_platform.research.graph import StockResearchGraph
from stock_platform.tools import ToolRegistry


class StockAnalysisWorkflow:
    def __init__(self, *, graph_factory=StockResearchGraph, tool_registry: ToolRegistry | None = None):
        self.graph_factory = graph_factory
        self.tool_registry = tool_registry

    def bind_tool_registry(self, tool_registry: ToolRegistry) -> None:
        """由应用服务在注册完工具权限后绑定，避免工作流自行创建数据源。"""
        self.tool_registry = tool_registry

    def run(
        self,
        *,
        model: str,
        stock_info: dict[str, Any],
        stock_data: Any,
        indicators: dict[str, Any],
        financial_data: dict[str, Any] | None,
        fund_flow_data: dict[str, Any] | None,
        sentiment_data: dict[str, Any] | None,
        news_data: dict[str, Any] | None,
        quarterly_data: dict[str, Any] | None,
        risk_data: dict[str, Any] | None,
        enabled_analysts: dict[str, bool],
        evidence: list[dict[str, Any]] | None = None,
        tool_results: dict[str, dict[str, Any]] | None = None,
        period: str = "1y",
        research_mode: str = "standard",
        research_context: dict[str, Any] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
        trace_callback: Callable[..., None] | None = None,
    ) -> dict[str, Any]:
        graph = self.graph_factory(
            model=model,
            tool_registry=self.tool_registry,
            progress_callback=progress_callback,
            trace_callback=trace_callback,
        )
        return graph.run(
            stock_info=stock_info,
            stock_data=stock_data,
            indicators=indicators,
            financial_data=financial_data,
            fund_flow_data=fund_flow_data,
            sentiment_data=sentiment_data,
            news_data=news_data,
            quarterly_data=quarterly_data,
            risk_data=risk_data,
            tool_results=tool_results,
            enabled_analysts=enabled_analysts,
            period=period,
            research_mode=research_mode,
            research_context=research_context,
        )
