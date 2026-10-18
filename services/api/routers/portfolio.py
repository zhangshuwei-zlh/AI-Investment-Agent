"""持仓与持仓分析任务路由。"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from stock_platform.infrastructure.security.api_security import ApiPrincipal

from ..dependencies import audit_success
from ..schemas import (
    PortfolioAnalysisTaskCreate,
    PortfolioAnalysisTaskResponse,
    PortfolioStockCreate,
    PortfolioStockResponse,
    PortfolioStockUpdate,
)


def create_portfolio_router(*, portfolio: Any, portfolio_tasks: Any, holding_reviews: Any, security: Any, audit: Any) -> APIRouter:
    router = APIRouter(prefix="/api/v1/portfolio", tags=["portfolio"])

    @router.get("/stocks", response_model=list[PortfolioStockResponse])
    def list_portfolio_stocks(query: Optional[str] = None) -> list[dict[str, Any]]:
        return portfolio.search_stocks(query.strip()) if query and query.strip() else portfolio.get_all_stocks()

    @router.post("/stocks", response_model=PortfolioStockResponse, status_code=status.HTTP_201_CREATED)
    def create_portfolio_stock(payload: PortfolioStockCreate, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        success, message, stock_id = portfolio.add_stock(
            code=payload.code, name=payload.name, cost_price=payload.cost_price,
            quantity=payload.quantity, note=payload.note, auto_monitor=payload.auto_monitor,
            opened_at=payload.opened_at,
        )
        if not success or stock_id is None:
            raise HTTPException(status_code=409, detail=message)
        stock = portfolio.get_stock(stock_id)
        if stock is None:
            raise HTTPException(status_code=500, detail="持仓已创建但无法读取")
        audit_success(audit, principal, "portfolio_stock.create", str(stock_id), request, {"code": stock["code"]})
        return stock

    @router.get("/stocks/{stock_id}", response_model=PortfolioStockResponse)
    def get_portfolio_stock(stock_id: int) -> dict[str, Any]:
        stock = portfolio.get_stock(stock_id)
        if stock is None:
            raise HTTPException(status_code=404, detail="持仓股票不存在")
        return stock

    @router.put("/stocks/{stock_id}", response_model=PortfolioStockResponse)
    def update_portfolio_stock(stock_id: int, payload: PortfolioStockUpdate, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        if portfolio.get_stock(stock_id) is None:
            raise HTTPException(status_code=404, detail="持仓股票不存在")
        success, message = portfolio.update_stock(stock_id, **payload.model_dump(exclude_unset=True))
        if not success:
            raise HTTPException(status_code=409, detail=message)
        stock = portfolio.get_stock(stock_id)
        if stock is None:
            raise HTTPException(status_code=409, detail="持仓更新后无法读取")
        audit_success(audit, principal, "portfolio_stock.update", str(stock_id), request)
        return stock

    @router.delete("/stocks/{stock_id}")
    def delete_portfolio_stock(stock_id: int, request: Request, principal: ApiPrincipal = Depends(security.require)) -> Response:
        success, message = portfolio.delete_stock(stock_id)
        if not success:
            raise HTTPException(status_code=404, detail=message)
        audit_success(audit, principal, "portfolio_stock.delete", str(stock_id), request)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/stocks/{stock_id}/analysis-history", response_model=list[dict[str, Any]])
    def get_portfolio_analysis_history(stock_id: int, limit: int = 10) -> list[dict[str, Any]]:
        if limit < 1 or limit > 100:
            raise HTTPException(status_code=422, detail="limit 必须在 1 到 100 之间")
        if portfolio.get_stock(stock_id) is None:
            raise HTTPException(status_code=404, detail="持仓股票不存在")
        return portfolio.get_analysis_history(stock_id, limit)

    @router.get("/stocks/{stock_id}/holding-reviews")
    def get_holding_reviews(stock_id: int, limit: int = 20) -> list[dict[str, Any]]:
        if limit < 1 or limit > 100:
            raise HTTPException(status_code=422, detail="limit 必须在 1 到 100 之间")
        if portfolio.get_stock(stock_id) is None:
            raise HTTPException(status_code=404, detail="持仓股票不存在")
        return portfolio.db.list_holding_reviews(stock_id, limit)

    @router.get("/holding-alerts")
    def get_holding_alerts(limit: int = 30) -> list[dict[str, Any]]:
        if limit < 1 or limit > 100:
            raise HTTPException(status_code=422, detail="limit 必须在 1 到 100 之间")
        return portfolio.db.list_holding_alerts(limit=limit)

    @router.post("/stocks/{stock_id}/holding-reviews", status_code=status.HTTP_202_ACCEPTED)
    def submit_holding_review(stock_id: int, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        try:
            task_id = holding_reviews.submit(stock_id, trigger_type="manual")
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        task = portfolio.db.get_holding_review_task(task_id)
        if task is None:
            raise HTTPException(status_code=500, detail="盯仓复盘已创建但无法读取")
        audit_success(audit, principal, "holding_review.submit", str(task_id), request, {"stock_id": stock_id})
        return task

    @router.get("/holding-review-tasks/{task_id}")
    def get_holding_review_task(task_id: int) -> dict[str, Any]:
        task = portfolio.db.get_holding_review_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="盯仓复盘任务不存在")
        return task

    @router.post("/analysis-tasks", response_model=PortfolioAnalysisTaskResponse, status_code=status.HTTP_202_ACCEPTED)
    def submit_portfolio_analysis_task(payload: PortfolioAnalysisTaskCreate, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        try:
            task_id = portfolio_tasks.submit(
                mode=payload.mode, period=payload.period, selected_agents=payload.selected_agents,
                max_workers=payload.max_workers, sync_monitor=payload.sync_monitor,
                send_notification=payload.send_notification,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        task = portfolio_tasks.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=500, detail="任务已创建但无法读取状态")
        audit_success(audit, principal, "portfolio_analysis_task.submit", str(task_id), request)
        return task

    @router.get("/analysis-tasks/{task_id}", response_model=PortfolioAnalysisTaskResponse)
    def get_portfolio_analysis_task(task_id: int) -> dict[str, Any]:
        task = portfolio_tasks.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="持仓分析任务不存在")
        return task

    return router
