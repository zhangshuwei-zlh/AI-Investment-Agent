"""数据工具注册表。

注册表让应用服务按能力名获取工具，后续可以在启动时替换数据源、注入
测试 double，或根据配置启用不同工具实现。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class ToolPermissionError(PermissionError):
    """Agent 试图调用不属于自己职责范围的工具。"""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str = ""
    domain: str = "general"
    allowed_agents: frozenset[str] = field(default_factory=frozenset)
    read_only: bool = True


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Any] = {}
        self._specs: dict[str, ToolSpec] = {}

    def register(
        self,
        name: str,
        tool: Any,
        *,
        description: str = "",
        domain: str = "general",
        allowed_agents: set[str] | frozenset[str] | None = None,
        read_only: bool = True,
    ) -> None:
        if not name or tool is None:
            raise ValueError("工具名称和工具实例不能为空")
        self._tools[name] = tool
        self._specs[name] = ToolSpec(
            name=name,
            description=description,
            domain=domain,
            allowed_agents=frozenset(allowed_agents or set()),
            read_only=read_only,
        )

    def get(self, name: str) -> Any:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise KeyError(f"未注册数据工具: {name}") from exc

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def spec(self, name: str) -> ToolSpec:
        try:
            return self._specs[name]
        except KeyError as exc:
            raise KeyError(f"未注册数据工具: {name}") from exc

    def allowed_tools(self, agent: str) -> tuple[str, ...]:
        return tuple(sorted(
            name for name, spec in self._specs.items()
            if not spec.allowed_agents or agent in spec.allowed_agents
        ))

    def execute(self, agent: str, name: str, *args: Any, **kwargs: Any) -> Any:
        spec = self.spec(name)
        if spec.allowed_agents and agent not in spec.allowed_agents:
            raise ToolPermissionError(
                f"{agent} 无权调用 {name}，允许角色: {', '.join(sorted(spec.allowed_agents))}"
            )
        return self.get(name).execute(*args, **kwargs)
