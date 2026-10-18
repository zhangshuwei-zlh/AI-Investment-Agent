"""单股研究的显式契约。

Prompt 只能说明岗位思考方式；这些对象才是 Agent 可以读取、修改和
审计的工作状态。所有跨岗位通信均应使用 ``Claim``、``Evidence`` 和
``Challenge``，不得共享其他岗位的完整原始工具响应。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


AgentActionName = Literal["request_tool", "finalize", "insufficient_data"]


@dataclass(frozen=True)
class ResearchRequest:
    symbol: str
    period: str
    objective: str = "pre_investment_research"
    horizon: str = "swing"
    enabled_analysts: dict[str, bool] = field(default_factory=dict)


@dataclass
class EvidencePacket:
    """一个岗位允许读取的证据包，而非全部原始数据。"""

    agent: str
    data: dict[str, Any] = field(default_factory=dict)
    evidence_ids: list[str] = field(default_factory=list)
    source_status: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AgentAction:
    """模型提出的下一步，但是否执行由运行时和权限规则决定。"""

    action: AgentActionName
    tool: str | None = None
    reason: str = ""


@dataclass
class QualityGateResult:
    passed: bool
    status: str
    missing_requirements: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # 软门禁输出：``passed`` 只表示不存在硬性阻断；历史窗口较短时仍可
    # 以 snapshot/limited 状态分析，范围和置信度由此对象明确约束。
    capability: dict[str, Any] = field(default_factory=dict)


@dataclass
class RiskGateResult:
    level: str  # green | yellow | red
    action_allowed: bool
    reasons: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
