"""平台内部共享的数据契约。

这里暂时不强制替换历史模块使用的 dict，而是为新代码提供稳定边界。
后续可以在不改变页面协议的前提下逐步增加更严格的领域模型。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Generic, Optional, TypeVar


T = TypeVar("T")


@dataclass
class Evidence:
    """一条可追溯的数据证据。"""

    source: str
    evidence_id: str = ""
    description: str = ""
    fetched_at: Optional[str] = None
    reference: Optional[str] = None
    data_period: Optional[str] = None
    quality: str = "unknown"
    freshness: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ToolResult(Generic[T]):
    """所有数据工具统一返回的结果。

    success 表示工具是否成功完成；quality 表示数据完整性，不等同于
    success。一个成功但部分缺失的结果可以标记为 ``partial``。
    """

    success: bool
    data: Optional[T] = None
    source: str = "unknown"
    fetched_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    latency_ms: int = 0
    quality: str = "unknown"
    fallback_chain: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    error: Optional[str] = None

    @classmethod
    def failure(cls, source: str, error: Exception | str, *, latency_ms: int = 0) -> "ToolResult[Any]":
        return cls(
            success=False,
            source=source,
            latency_ms=latency_ms,
            quality="failed",
            error=str(error),
        )

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["evidence"] = [item.to_dict() for item in self.evidence]
        return result
