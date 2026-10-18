"""对历史 StockAnalysisAgents 的稳定封装。

工作流只依赖本模块，不再直接依赖顶层 ``ai_agents.py``。后续替换 Agent
运行时、增加 Supervisor 或 Critic 时，只需要改这一层。
"""

from __future__ import annotations

from typing import Any, Callable

from stock_platform.agents.stock_analysis_agents import StockAnalysisAgents


class StockAgentTeam:
    def __init__(self, model: str):
        self._legacy_team = StockAnalysisAgents(model=model)

    def analyze(
        self,
        stock_info: dict[str, Any],
        stock_data: Any,
        indicators: dict[str, Any],
        *,
        financial_data: dict[str, Any] | None = None,
        fund_flow_data: dict[str, Any] | None = None,
        sentiment_data: dict[str, Any] | None = None,
        news_data: dict[str, Any] | None = None,
        quarterly_data: dict[str, Any] | None = None,
        risk_data: dict[str, Any] | None = None,
        evidence: list[dict[str, Any]] | None = None,
        enabled_analysts: dict[str, bool] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
    ) -> dict[str, Any]:
        return self._legacy_team.run_multi_agent_analysis(
            stock_info,
            stock_data,
            indicators,
            financial_data,
            fund_flow_data,
            sentiment_data,
            news_data,
            quarterly_data,
            risk_data,
            evidence=evidence,
            enabled_analysts=enabled_analysts,
            progress_callback=progress_callback,
        )

    def discuss(self, agents_results: dict[str, Any], stock_info: dict[str, Any]) -> dict[str, Any]:
        return self._legacy_team.conduct_team_discussion(agents_results, stock_info)

    def decide(
        self,
        discussion_result: dict[str, Any],
        stock_info: dict[str, Any],
        indicators: dict[str, Any],
    ) -> dict[str, Any]:
        return self._legacy_team.make_final_decision(discussion_result, stock_info, indicators)
