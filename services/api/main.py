"""FastAPI 应用工厂：只负责生命周期、横切中间件与 Router 装配。"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from stock_platform.application import AnalysisTaskService, HistoryService, MonitoringService, SelectionService, StockChartService, StrategyService
from stock_platform.application.portfolio import HoldingReviewService, PortfolioAnalysisTaskService
from stock_platform.application.portfolio.portfolio_manager import PortfolioManager
from stock_platform.infrastructure.jobs.holding_review_scheduler import HoldingReviewScheduler
from stock_platform.infrastructure.persistence.api_audit_repository import ApiAuditRepository
from stock_platform.infrastructure.security.api_security import ApiKeyAuthenticator
from stock_platform.data_sources.adapters.fund_flow_snapshot_cache import FundFlowSnapshotRefresher

from .routers.analysis import create_analysis_router
from .routers.catalog import create_catalog_router
from .routers.monitoring import create_monitoring_router
from .routers.portfolio import create_portfolio_router
from .routers.research_assistant import create_research_assistant_router
from .schemas import HealthResponse


def create_app(
    task_service: AnalysisTaskService | None = None,
    history_service: HistoryService | None = None,
    monitoring_service: MonitoringService | None = None,
    authenticator: ApiKeyAuthenticator | None = None,
    audit_repository: ApiAuditRepository | None = None,
    portfolio_manager: PortfolioManager | None = None,
    portfolio_task_service: PortfolioAnalysisTaskService | None = None,
    holding_review_service: HoldingReviewService | None = None,
    strategy_service: StrategyService | None = None,
    selection_service: SelectionService | None = None,
    chart_service: StockChartService | None = None,
) -> FastAPI:
    analysis = task_service or AnalysisTaskService()
    history = history_service or HistoryService()
    monitoring = monitoring_service or MonitoringService()
    security = authenticator or ApiKeyAuthenticator()
    audit = audit_repository or ApiAuditRepository()
    portfolio = portfolio_manager or PortfolioManager()
    portfolio_tasks = portfolio_task_service or PortfolioAnalysisTaskService(portfolio=portfolio)
    holding_reviews = holding_review_service or HoldingReviewService(portfolio=portfolio)
    holding_review_scheduler = HoldingReviewScheduler(holding_reviews)
    strategies = strategy_service or StrategyService()
    selections = selection_service or SelectionService()
    charts = chart_service or StockChartService()
    fund_flow_refresher = FundFlowSnapshotRefresher()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        analysis.recover_after_restart()
        recover_portfolio = getattr(portfolio_tasks, "recover_after_restart", None)
        if recover_portfolio is not None:
            recover_portfolio()
        # 免费同花顺资金流只能抓取全市场数据。后台预热并周期刷新缓存，分析请求
        # 仅做本地筛选，避免用户点击后被全量抓取阻塞。
        fund_flow_refresher.start()
        holding_review_scheduler.start()
        try:
            yield
        finally:
            fund_flow_refresher.stop()
            holding_review_scheduler.stop()
            holding_reviews.shutdown()

    app = FastAPI(title="AI Agents Stock API", version="v1", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health_check() -> HealthResponse:
        return HealthResponse(status="ok", service="aiagents-stock-api")

    app.include_router(create_catalog_router(strategies=strategies, selections=selections, security=security, audit=audit))
    app.include_router(create_analysis_router(service=analysis, history=history, charts=charts, security=security, audit=audit))
    app.include_router(create_research_assistant_router(service=analysis, security=security, audit=audit))
    app.include_router(create_monitoring_router(monitoring=monitoring, security=security, audit=audit))
    app.include_router(create_portfolio_router(portfolio=portfolio, portfolio_tasks=portfolio_tasks, holding_reviews=holding_reviews, security=security, audit=audit))
    return app


app = create_app()
