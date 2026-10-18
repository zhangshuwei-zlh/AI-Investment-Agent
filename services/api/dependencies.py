"""API 横切依赖：审计、认证和服务装配的公共辅助函数。"""

from __future__ import annotations

from typing import Any

from fastapi import Request

from stock_platform.infrastructure.persistence.api_audit_repository import ApiAuditRepository
from stock_platform.infrastructure.security.api_security import ApiPrincipal


def audit_success(
    repository: ApiAuditRepository,
    principal: ApiPrincipal,
    action: str,
    target: str | None,
    request: Request,
    metadata: dict[str, Any] | None = None,
) -> None:
    repository.record(
        actor=principal.subject,
        action=action,
        target=target,
        outcome="success",
        request_path=request.url.path,
        metadata=metadata,
    )
