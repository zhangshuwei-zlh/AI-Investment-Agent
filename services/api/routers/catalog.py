"""策略与选股目录路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from stock_platform.infrastructure.security.api_security import ApiPrincipal

from ..dependencies import audit_success
from ..schemas import SelectionRunRequest, StrategyRunRequest


def create_catalog_router(*, strategies: Any, selections: Any, security: Any, audit: Any) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["catalog"])

    @router.get("/strategies", tags=["strategies"])
    def list_strategies() -> list[dict[str, str]]:
        return strategies.list_strategies()

    @router.get("/selections", tags=["selections"])
    def list_selections() -> list[dict[str, Any]]:
        return selections.list_selections()

    @router.post("/selections/{selection_id}/run", tags=["selections"])
    def run_selection(
        selection_id: str,
        payload: SelectionRunRequest,
        request: Request,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        try:
            result = selections.run(selection_id, payload.top_n)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        audit_success(audit, principal, "selection.run", selection_id, request, {"success": result["success"]})
        return result

    @router.post("/strategies/{strategy_id}/run", tags=["strategies"])
    def run_strategy(
        strategy_id: str,
        payload: StrategyRunRequest,
        request: Request,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        try:
            result = strategies.run(strategy_id, payload.merged_options())
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        audit_success(audit, principal, "strategy.run", strategy_id, request, {"success": result.get("success")})
        return result

    return router
