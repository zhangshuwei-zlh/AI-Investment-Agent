"""实时监测、调度与 MiniQMT 状态路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from stock_platform.infrastructure.security.api_security import ApiPrincipal

from ..dependencies import audit_success
from ..schemas import (
    MonitorCreate, MonitorNotificationResponse, MonitorResponse, MonitorUpdate,
    MonitoringRuntimeResponse, QuantConnectionResponse, SchedulerConfigUpdate, SchedulerStateResponse,
)


def create_monitoring_router(*, monitoring: Any, security: Any, audit: Any) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["monitoring"])

    @router.get("/monitors", response_model=list[MonitorResponse])
    def list_monitors() -> list[dict[str, Any]]: return monitoring.list_stocks()

    @router.post("/monitors", response_model=MonitorResponse, status_code=status.HTTP_201_CREATED)
    def create_monitor(payload: MonitorCreate, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        stock_id = monitoring.add_stock(symbol=payload.symbol, name=payload.name, rating=payload.rating, entry_range=payload.entry_range, take_profit=payload.take_profit, stop_loss=payload.stop_loss, check_interval=payload.check_interval, notification_enabled=payload.notification_enabled, quant_enabled=payload.quant_enabled, quant_config=payload.quant_config, refresh_price=payload.refresh_price)
        monitor = next((item for item in monitoring.list_stocks() if item["id"] == stock_id), None)
        if monitor is None: raise HTTPException(status_code=500, detail="监控已创建但无法读取")
        audit_success(audit, principal, "monitor.create", str(stock_id), request, {"symbol": monitor["symbol"]})
        return monitor

    @router.get("/monitors/{stock_id}", response_model=MonitorResponse)
    def get_monitor(stock_id: int) -> dict[str, Any]:
        monitor = monitoring.get_stock(stock_id)
        if monitor is None: raise HTTPException(status_code=404, detail="监控股票不存在")
        return monitor

    @router.put("/monitors/{stock_id}", response_model=MonitorResponse)
    def update_monitor(stock_id: int, payload: MonitorUpdate, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        if monitoring.get_stock(stock_id) is None: raise HTTPException(status_code=404, detail="监控股票不存在")
        if not monitoring.update_stock(stock_id=stock_id, rating=payload.rating, entry_range=payload.entry_range, take_profit=payload.take_profit, stop_loss=payload.stop_loss, check_interval=payload.check_interval, notification_enabled=payload.notification_enabled, quant_enabled=payload.quant_enabled, quant_config=payload.quant_config): raise HTTPException(status_code=409, detail="监控股票更新失败")
        monitor = monitoring.get_stock(stock_id)
        if monitor is None: raise HTTPException(status_code=409, detail="监控股票更新后无法读取")
        audit_success(audit, principal, "monitor.update", str(stock_id), request)
        return monitor

    @router.delete("/monitors/{stock_id}")
    def delete_monitor(stock_id: int, request: Request, principal: ApiPrincipal = Depends(security.require)) -> Response:
        if not monitoring.delete_stock(stock_id): raise HTTPException(status_code=404, detail="监控股票不存在")
        audit_success(audit, principal, "monitor.delete", str(stock_id), request)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/monitors/{stock_id}/refresh", response_model=MonitorResponse)
    def refresh_monitor(stock_id: int, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        if monitoring.get_stock(stock_id) is None: raise HTTPException(status_code=404, detail="监控股票不存在")
        if not monitoring.refresh_stock(stock_id): raise HTTPException(status_code=502, detail="行情刷新失败")
        monitor = monitoring.get_stock(stock_id)
        if monitor is None: raise HTTPException(status_code=409, detail="行情刷新后无法读取")
        audit_success(audit, principal, "monitor.refresh", str(stock_id), request)
        return monitor

    @router.get("/monitoring/notifications", response_model=list[MonitorNotificationResponse])
    def list_notifications(limit: int = 10) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100: raise HTTPException(status_code=422, detail="limit 必须在 1 到 100 之间")
        return monitoring.recent_notifications(limit=limit)

    @router.post("/monitoring/notifications/mark-read")
    def mark_notifications_read(request: Request, principal: ApiPrincipal = Depends(security.require)) -> Response:
        monitoring.mark_all_notifications_read(); audit_success(audit, principal, "monitor_notification.mark_read", None, request)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.delete("/monitoring/notifications")
    def clear_notifications(request: Request, principal: ApiPrincipal = Depends(security.require)) -> Response:
        monitoring.clear_notifications(); audit_success(audit, principal, "monitor_notification.clear", None, request)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/monitoring/runtime", response_model=MonitoringRuntimeResponse)
    def runtime() -> dict[str, Any]: return monitoring.summary()

    @router.post("/monitoring/start", response_model=MonitoringRuntimeResponse)
    def start(request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        monitoring.start_monitoring(); audit_success(audit, principal, "monitoring.start", None, request); return monitoring.summary()

    @router.post("/monitoring/stop", response_model=MonitoringRuntimeResponse)
    def stop(request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        monitoring.stop_monitoring(); audit_success(audit, principal, "monitoring.stop", None, request); return monitoring.summary()

    @router.get("/monitoring/scheduler", response_model=SchedulerStateResponse)
    def scheduler() -> dict[str, Any]: return monitoring.scheduler_state()

    @router.put("/monitoring/scheduler", response_model=SchedulerStateResponse)
    def update_scheduler(payload: SchedulerConfigUpdate, request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        monitoring.update_scheduler_config(**payload.model_dump()); audit_success(audit, principal, "monitoring_scheduler.update", None, request, {"market": payload.market}); return monitoring.scheduler_state()

    @router.post("/monitoring/scheduler/start", response_model=SchedulerStateResponse)
    def start_scheduler(request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        monitoring.start_scheduler(); audit_success(audit, principal, "monitoring_scheduler.start", None, request); return monitoring.scheduler_state()

    @router.post("/monitoring/scheduler/stop", response_model=SchedulerStateResponse)
    def stop_scheduler(request: Request, principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        monitoring.stop_scheduler(); audit_success(audit, principal, "monitoring_scheduler.stop", None, request); return monitoring.scheduler_state()

    @router.get("/monitoring/quant/status", response_model=dict[str, Any])
    def quant_status() -> dict[str, Any]: return monitoring.quant_status()

    @router.post("/monitoring/quant/connect", response_model=QuantConnectionResponse)
    def connect_quant(request: Request, principal: ApiPrincipal = Depends(security.require)) -> QuantConnectionResponse:
        success, message = monitoring.connect_quant(); audit_success(audit, principal, "monitoring_quant.connect", None, request, {"success": success})
        return QuantConnectionResponse(success=success, message=message)

    @router.post("/monitoring/quant/disconnect", response_model=QuantConnectionResponse)
    def disconnect_quant(request: Request, principal: ApiPrincipal = Depends(security.require)) -> QuantConnectionResponse:
        success = monitoring.disconnect_quant(); audit_success(audit, principal, "monitoring_quant.disconnect", None, request, {"success": success})
        return QuantConnectionResponse(success=success, message="MiniQMT 已断开" if success else "MiniQMT 断开失败")

    return router
