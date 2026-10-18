"""单股分析应用服务。

该服务承载统一的分析编排逻辑，使 React 页面、后台任务和 API 接口
可以共享同一条分析流程。
"""

from __future__ import annotations

from typing import Any, Callable

from stock_platform.infrastructure.configuration import runtime as config
from stock_platform.application.research_comparison import build_research_comparison
from stock_platform.application.research_snapshot import build_research_snapshot

from stock_platform.repositories import RepositoryRegistry, default_repository_registry
from stock_platform.workflows import StockAnalysisWorkflow
from stock_platform.tools import (
    FinancialDataTool,
    FundFlowTool,
    NewsTool,
    QuarterlyReportTool,
    RiskDataTool,
    SentimentTool,
    StockSnapshotTool,
    ToolRegistry,
)


ProgressCallback = Callable[[str, int], None]
TraceCallback = Callable[..., None]


class StockAnalysisService:
    """编排一次完整的单股多智能体分析。"""

    DEFAULT_ANALYSTS = {
        "technical": True,
        "fundamental": True,
        "fund_flow": True,
        "risk": True,
        "sentiment": True,
        "news": True,
    }

    def __init__(
        self,
        *,
        repository: AnalysisRepository | None = None,
        snapshot_tool: StockSnapshotTool | None = None,
        financial_tool: FinancialDataTool | None = None,
        quarterly_tool: QuarterlyReportTool | None = None,
        fund_flow_tool: FundFlowTool | None = None,
        sentiment_tool: SentimentTool | None = None,
        news_tool: NewsTool | None = None,
        risk_tool: RiskDataTool | None = None,
        workflow: StockAnalysisWorkflow | None = None,
        tool_registry: ToolRegistry | None = None,
        repository_registry: RepositoryRegistry | None = None,
    ):
        self.repository_registry = repository_registry or default_repository_registry()
        self.repository = repository or self.repository_registry.get("analysis")
        self.snapshot_tool = snapshot_tool or StockSnapshotTool()
        # 允许测试替换为纯 Tool 实现，不要求每个 Tool 都暴露历史 fetcher 属性。
        fetcher = getattr(self.snapshot_tool, "fetcher", None)
        self.financial_tool = financial_tool or FinancialDataTool(fetcher)
        self.quarterly_tool = quarterly_tool or QuarterlyReportTool(fetcher)
        self.fund_flow_tool = fund_flow_tool or FundFlowTool(fetcher)
        self.sentiment_tool = sentiment_tool or SentimentTool(fetcher)
        self.news_tool = news_tool or NewsTool(fetcher)
        self.risk_tool = risk_tool or RiskDataTool(fetcher)
        self.workflow = workflow or StockAnalysisWorkflow()
        self.tool_registry = tool_registry or ToolRegistry()
        self.tool_registry.register(
            "get_stock_snapshot", self.snapshot_tool,
            domain="technical", allowed_agents={
                "orchestrator", "technical", "fund_flow", "sentiment", "risk",
                "market_sentiment", "risk_management",
            },
        )
        self.tool_registry.register(
            "get_financial_data", self.financial_tool,
            domain="fundamental", allowed_agents={"orchestrator", "fundamental"},
        )
        self.tool_registry.register(
            "get_quarterly_reports", self.quarterly_tool,
            domain="fundamental", allowed_agents={"orchestrator", "fundamental"},
        )
        self.tool_registry.register(
            "get_fund_flow", self.fund_flow_tool,
            domain="fund_flow", allowed_agents={"orchestrator", "fund_flow"},
        )
        self.tool_registry.register(
            "get_market_sentiment", self.sentiment_tool,
            domain="sentiment", allowed_agents={"orchestrator", "sentiment", "market_sentiment"},
        )
        self.tool_registry.register(
            "get_stock_news", self.news_tool,
            domain="news", allowed_agents={"orchestrator", "news"},
        )
        self.tool_registry.register(
            "get_risk_data", self.risk_tool,
            domain="risk", allowed_agents={"orchestrator", "risk", "risk_management"},
        )
        bind_tool_registry = getattr(self.workflow, "bind_tool_registry", None)
        if callable(bind_tool_registry):
            bind_tool_registry(self.tool_registry)

    @staticmethod
    def _report(callback: ProgressCallback | None, stage: str, progress: int) -> None:
        if callback:
            callback(stage, progress)

    def analyze(
        self,
        symbol: str,
        period: str,
        research_mode: str = "standard",
        research_context: dict[str, Any] | None = None,
        enabled_analysts_config: dict[str, bool] | None = None,
        selected_model: str | None = None,
        progress_callback: ProgressCallback | None = None,
        trace_callback: TraceCallback | None = None,
    ) -> dict[str, Any]:
        enabled = dict(self.DEFAULT_ANALYSTS)
        enabled.update(enabled_analysts_config or {})
        selected_model = selected_model or config.DEFAULT_MODEL_NAME

        try:
            routing = (research_context or {}).get("routing") or {}
            workflow_key = (routing.get("workflow") or {}).get("key")
            if workflow_key == "market_environment":
                return self._analyze_market_environment(
                    symbol=symbol,
                    period=period,
                    research_mode=research_mode,
                    research_context=research_context or {},
                    enabled=enabled,
                    selected_model=selected_model,
                    progress_callback=progress_callback,
                    trace_callback=trace_callback,
                )
            needs_technical_snapshot = workflow_key != "fundamental_quality"
            initial_stage = "正在获取股票行情和技术指标" if needs_technical_snapshot else "正在核验公司基础信息"
            initial_trace_title = "基础行情与技术指标获取完成" if needs_technical_snapshot else "公司基础信息获取完成"
            self._report(progress_callback, initial_stage, 10)
            snapshot = (
                self.tool_registry.execute("orchestrator", "get_stock_snapshot", symbol, period)
                if needs_technical_snapshot
                else self.tool_registry.execute("orchestrator", "get_stock_snapshot", symbol, period, "1d", False)
            )
            if trace_callback:
                trace_callback(
                    "数据获取", "tool_result", initial_trace_title,
                    snapshot.to_dict() if hasattr(snapshot, "to_dict") else {},
                    actor="orchestrator",
                    status="completed" if snapshot.success else "failed",
                )
            if not snapshot.success:
                return {"symbol": symbol, "error": snapshot.error or "无法获取股票数据", "success": False}

            snapshot_data = snapshot.data or {}
            stock_info = snapshot_data["stock_info"]
            stock_data = snapshot_data.get("stock_data")
            indicators = snapshot_data.get("indicators") or {}

            # 只由编排器统一获取基础行情。财务、资金、新闻等领域数据将由
            # 对应 Specialist Agent 在其权限范围内采集，避免“中央服务把所有
            # 原始数据塞给所有 Prompt”的伪多智能体结构。
            evidence = [item.to_dict() for item in snapshot.evidence]
            workflow_result = self.workflow.run(
                model=selected_model,
                stock_info=stock_info,
                stock_data=stock_data,
                indicators=indicators,
                financial_data=None,
                fund_flow_data=None,
                sentiment_data=None,
                news_data=None,
                quarterly_data=None,
                risk_data=None,
                evidence=evidence,
                tool_results={
                    "get_stock_snapshot": snapshot.to_dict(),
                },
                period=period,
                research_mode=research_mode,
                research_context=research_context or {},
                enabled_analysts=enabled,
                progress_callback=progress_callback,
                trace_callback=trace_callback,
            )
            agents_results = workflow_result["agents_results"]
            discussion_result = workflow_result["discussion_result"]
            final_decision = workflow_result["final_decision"]
            runtime_tools = workflow_result.get("tool_results", {})

            # 历史索引只用于定位上一份报告。本轮各岗位仍完全基于新抓取的数据
            # 独立研究；待结论形成后才做结构化前后对比，避免旧结论污染本轮判断。
            historical_memory = (research_context or {}).get("historical_memory") or {}
            comparison = build_research_comparison(
                historical_memory=historical_memory if isinstance(historical_memory, dict) else {},
                current_final_decision=final_decision,
                current_agents_results=agents_results,
                record_loader=self.repository.get_record_by_id,
            )
            if comparison.get("status") == "compared":
                final_decision["research_comparison"] = comparison
                if trace_callback:
                    trace_callback(
                        "长期记忆", "memory_compared", "本次研究已与历史版本完成结构化对比",
                        comparison, actor="research_memory",
                    )
            elif historical_memory and trace_callback:
                trace_callback(
                    "长期记忆", "memory_comparison_unavailable", "历史研究未能形成可展示对比",
                    comparison, actor="research_memory",
                )

            # 快照必须记录实际被岗位 Agent 使用的数据，而非预取但未使用的
            # 全量响应。build_research_snapshot 同时兼容 ToolResult 和 dict。
            research_snapshot = build_research_snapshot(
                symbol=symbol,
                period=period,
                research_mode=research_mode,
                research_context=research_context or {},
                stock_info=stock_info,
                stock_data=stock_data,
                indicators=indicators,
                snapshot_result=runtime_tools.get("get_stock_snapshot", snapshot.to_dict()),
                financial_result=runtime_tools.get("get_financial_data", {}),
                quarterly_result=runtime_tools.get("get_quarterly_reports", {}),
                fund_flow_result=runtime_tools.get("get_fund_flow", {}),
                sentiment_result=runtime_tools.get("get_market_sentiment", {}),
                news_result=runtime_tools.get("get_stock_news", {}),
                risk_result=runtime_tools.get("get_risk_data", {}),
                enabled_analysts=enabled,
                research_coverage=(final_decision or {}).get("research_coverage", {}),
            )
            if comparison.get("status") == "compared":
                research_snapshot["research_comparison"] = comparison
            if trace_callback:
                trace_callback(
                    "数据快照", "research_snapshot", "本次实际使用的数据快照已生成",
                    research_snapshot,
                    actor="orchestrator",
                )

            self._report(progress_callback, "正在写入临时会话结果", 98)
            saved_to_db = False
            db_error = None
            record_id = None
            try:
                record_id = self.repository.save_analysis(
                    symbol=stock_info.get("symbol", symbol),
                    stock_name=stock_info.get("name", ""),
                    period=period,
                    stock_info=stock_info,
                    agents_results=agents_results,
                    discussion_result=discussion_result,
                    final_decision=final_decision,
                    data_snapshot=research_snapshot,
                )
                saved_to_db = True
            except Exception as exc:
                db_error = str(exc)
                print(f"❌ {symbol} 保存到数据库失败: {db_error}")

            return {
                "symbol": symbol,
                "success": True,
                "stock_info": stock_info,
                "stock_data": stock_data,
                "indicators": indicators,
                "data_snapshot": research_snapshot,
                "agents_results": agents_results,
                "discussion_result": discussion_result,
                "final_decision": final_decision,
                "saved_to_db": saved_to_db,
                "db_error": db_error,
                "analysis_record_id": record_id,
            }
        except Exception as exc:
            return {"symbol": symbol, "error": str(exc), "success": False}

    def _analyze_market_environment(
        self,
        *,
        symbol: str,
        period: str,
        research_mode: str,
        research_context: dict[str, Any],
        enabled: dict[str, bool],
        selected_model: str,
        progress_callback: ProgressCallback | None,
        trace_callback: TraceCallback | None,
    ) -> dict[str, Any]:
        """执行不依赖个股代码的 A 股市场环境研究，并复用现有 Trace 与结果存储。"""
        self._report(progress_callback, "正在获取 A 股市场环境数据", 10)
        sentiment = self.sentiment_tool.execute_market()
        sentiment_result = sentiment.to_dict()
        if trace_callback:
            trace_callback(
                "数据获取", "tool_result", "A 股市场环境数据获取完成",
                sentiment_result,
                actor="orchestrator",
                status="completed" if sentiment.success else "failed",
            )
        if not sentiment.success:
            return {"symbol": symbol, "error": sentiment.error or "无法获取 A 股市场环境数据", "success": False}

        market_info = {
            "symbol": "CN_A_SHARE_MARKET",
            "name": "A 股市场",
            "asset_type": "market",
            "exchange": "CN",
        }
        workflow_result = self.workflow.run(
            model=selected_model,
            stock_info=market_info,
            stock_data=None,
            indicators={},
            financial_data=None,
            fund_flow_data=None,
            sentiment_data=sentiment.data,
            news_data=None,
            quarterly_data=None,
            risk_data=None,
            evidence=[item.to_dict() for item in sentiment.evidence],
            tool_results={"get_market_sentiment": sentiment_result},
            period=period,
            research_mode=research_mode,
            research_context=research_context,
            enabled_analysts=enabled,
            progress_callback=progress_callback,
            trace_callback=trace_callback,
        )
        agents_results = workflow_result["agents_results"]
        discussion_result = workflow_result["discussion_result"]
        final_decision = workflow_result["final_decision"]
        runtime_tools = workflow_result.get("tool_results", {})
        research_snapshot = build_research_snapshot(
            symbol="CN_A_SHARE_MARKET",
            period=period,
            research_mode=research_mode,
            research_context=research_context,
            stock_info=market_info,
            stock_data=None,
            indicators={},
            snapshot_result={},
            financial_result={},
            quarterly_result={},
            fund_flow_result={},
            sentiment_result=runtime_tools.get("get_market_sentiment", sentiment_result),
            news_result={},
            risk_result={},
            enabled_analysts=enabled,
            research_coverage={},
        )
        if trace_callback:
            trace_callback(
                "数据快照", "research_snapshot", "A 股市场环境快照已生成",
                research_snapshot,
                actor="orchestrator",
            )

        self._report(progress_callback, "正在写入临时会话结果", 98)
        saved_to_db = False
        db_error = None
        record_id = None
        try:
            record_id = self.repository.save_analysis(
                symbol="CN_A_SHARE_MARKET",
                stock_name="A 股市场",
                period=period,
                stock_info=market_info,
                agents_results=agents_results,
                discussion_result=discussion_result,
                final_decision=final_decision,
                data_snapshot=research_snapshot,
            )
            saved_to_db = True
        except Exception as exc:
            db_error = str(exc)

        return {
            "symbol": "CN_A_SHARE_MARKET",
            "success": True,
            "stock_info": market_info,
            "stock_data": None,
            "indicators": {},
            "data_snapshot": research_snapshot,
            "agents_results": agents_results,
            "discussion_result": discussion_result,
            "final_decision": final_decision,
            "saved_to_db": saved_to_db,
            "db_error": db_error,
            "analysis_record_id": record_id,
        }
