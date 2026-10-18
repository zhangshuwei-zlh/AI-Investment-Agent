"""单股分析任务与历史记录路由。"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from stock_platform.infrastructure.security.api_security import ApiPrincipal

from ..dependencies import audit_success
from ..schemas import (
    AnalysisRecordDetail,
    AnalysisRecordSummary,
    AnalysisTaskCreate,
    AnalysisTaskResponse,
    AnalysisTraceEventResponse,
    ResearchFeedbackCreate,
    ResearchFeedbackResponse,
    ResearchMemoryResponse,
    StockChartResponse,
)


def create_analysis_router(*, service: Any, history: Any, charts: Any, security: Any, audit: Any) -> APIRouter:
    router = APIRouter(prefix="/api/v1/analysis", tags=["analysis"])

    @router.post("/tasks", response_model=AnalysisTaskResponse, status_code=status.HTTP_202_ACCEPTED)
    def submit_analysis_task(
        payload: AnalysisTaskCreate,
        request: Request,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        task_id = service.submit(
            symbol=payload.symbol.strip(),
            period=payload.period,
            research_mode=payload.research_mode,
            enabled_analysts_config=payload.enabled_analysts,
            selected_model=payload.selected_model,
        )
        task = service.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=500, detail="任务已创建但无法读取状态")
        audit_success(audit, principal, "analysis_task.submit", str(task_id), request, {"symbol": task["symbol"]})
        return task

    @router.get("/tasks", response_model=list[AnalysisTaskResponse])
    def list_analysis_tasks(
        active_only: bool = False,
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        return service.list_tasks(active_only=active_only, limit=limit)

    @router.get("/tasks/{task_id}", response_model=AnalysisTaskResponse)
    def get_analysis_task(task_id: int) -> dict[str, Any]:
        task = service.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="分析任务不存在")
        return task

    @router.get("/tasks/{task_id}/trace", response_model=list[AnalysisTraceEventResponse], tags=["research-console"])
    def get_analysis_trace(
        task_id: int,
        principal: ApiPrincipal = Depends(security.require),
    ) -> list[dict[str, Any]]:
        # Trace 内含模型输入输出和数据详情，仅管理员 API Key 可读取。
        if service.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="分析任务不存在")
        return service.list_trace_events(task_id)

    @router.get("/memories/{symbol}", response_model=list[ResearchMemoryResponse], tags=["research-memory"])
    def list_research_memories(
        symbol: str,
        limit: int = Query(default=20, ge=1, le=100),
        principal: ApiPrincipal = Depends(security.require),
    ) -> list[dict[str, Any]]:
        """查看当前用户在指定股票上的历史研究记忆索引。

        返回的是召回索引而非完整报告；客户端可再使用其中的
        ``analysis_record_id`` 获取可追溯的历史报告。
        """
        return service.list_research_memories(
            owner_id=principal.subject,
            symbol=symbol,
            limit=limit,
        )

    @router.get("/charts/{symbol}", response_model=StockChartResponse, tags=["analysis"])
    def get_stock_chart(symbol: str, period: str = Query(default="1y", pattern="^(3y|1y|6mo|3mo|1mo)$")) -> dict[str, Any]:
        try:
            return charts.load(symbol.strip(), period)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except Exception as error:
            raise HTTPException(status_code=502, detail=f"行情图表加载失败: {error}") from error

    @router.get("/records", response_model=list[AnalysisRecordSummary], tags=["history"])
    def list_analysis_records(query: Optional[str] = None) -> list[dict[str, Any]]:
        return history.list_records(query)

    @router.get("/records/{record_id}", response_model=AnalysisRecordDetail, tags=["history"])
    def get_analysis_record(record_id: int) -> dict[str, Any]:
        record = history.get_record(record_id)
        if record is None:
            raise HTTPException(status_code=404, detail="分析记录不存在")
        return record

    @router.post("/records/{record_id}/save", response_model=AnalysisRecordDetail, tags=["history"])
    def save_analysis_record(
        record_id: int,
        request: Request,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        if not history.save_record(record_id):
            raise HTTPException(status_code=404, detail="分析记录不存在")
        record = history.get_record(record_id)
        audit_success(audit, principal, "analysis_record.save", str(record_id), request)
        return record

    @router.get("/records/{record_id}/feedback", response_model=ResearchFeedbackResponse, tags=["feedback"])
    def get_research_feedback(record_id: int) -> dict[str, Any]:
        feedback = history.get_feedback(record_id)
        if feedback is None:
            raise HTTPException(status_code=404, detail="该报告尚无反馈或报告不存在")
        return feedback

    @router.put("/records/{record_id}/feedback", response_model=ResearchFeedbackResponse, tags=["feedback"])
    def save_research_feedback(
        record_id: int,
        payload: ResearchFeedbackCreate,
        request: Request,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        feedback = history.save_feedback(record_id, **payload.model_dump())
        if feedback is None:
            raise HTTPException(status_code=404, detail="分析记录不存在或已过期")
        audit_success(audit, principal, "analysis_record.feedback", str(record_id), request, {"issue_tags": payload.issue_tags})
        return feedback

    @router.delete("/records/{record_id}", tags=["history"])
    def delete_analysis_record(
        record_id: int,
        request: Request,
        principal: ApiPrincipal = Depends(security.require),
    ) -> Response:
        if not history.delete_record(record_id):
            raise HTTPException(status_code=404, detail="分析记录不存在")
        audit_success(audit, principal, "analysis_record.delete", str(record_id), request)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
