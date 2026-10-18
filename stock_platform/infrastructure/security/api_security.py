"""HTTP API 的轻量鉴权边界。"""

from __future__ import annotations

from dataclasses import dataclass
import hmac
import os
from typing import Optional

from fastapi import Header, HTTPException, status


@dataclass(frozen=True)
class ApiSecuritySettings:
    auth_enabled: bool
    api_token: str

    @classmethod
    def from_environment(cls) -> "ApiSecuritySettings":
        enabled = os.getenv("API_AUTH_ENABLED", "true").strip().lower() == "true"
        return cls(auth_enabled=enabled, api_token=os.getenv("API_AUTH_TOKEN", ""))


@dataclass(frozen=True)
class ApiPrincipal:
    subject: str


class ApiKeyAuthenticator:
    """验证写接口的 ``X-API-Key``，不记录或返回密钥内容。"""

    def __init__(self, settings: Optional[ApiSecuritySettings] = None) -> None:
        self.settings = settings or ApiSecuritySettings.from_environment()

    def require(self, x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> ApiPrincipal:
        if not self.settings.auth_enabled:
            return ApiPrincipal(subject="local-development")
        if not self.settings.api_token:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="API 写操作未配置 API_AUTH_TOKEN",
            )
        if not x_api_key:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少 X-API-Key")
        if not hmac.compare_digest(x_api_key, self.settings.api_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="X-API-Key 无效")
        return ApiPrincipal(subject="api-key")
