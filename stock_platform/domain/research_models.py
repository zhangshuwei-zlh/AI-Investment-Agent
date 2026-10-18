"""单股研究工作流使用的结构化领域契约。

这些对象是五项研究岗位之间交换信息的边界。分析师可以交换主张和证据
引用，但不应该把其他领域的原始工具响应直接塞进自己的上下文。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


POSITIONS = {"bullish", "neutral", "bearish", "unknown"}


@dataclass
class Claim:
    """一条可核验的研究主张。

    ``statement`` 仍保留以兼容历史报告；新增字段让主张能被质询器和
    前端准确定位，而不必把整段分析文本当作讨论对象。
    """

    statement: str
    evidence_ids: list[str] = field(default_factory=list)
    confidence: float = 0.0
    claim_id: str = ""
    kind: str = "inference"  # fact | inference | assumption
    data_period: str | None = None
    invalidation_conditions: list[str] = field(default_factory=list)
    # 可比较的标准命题。讨论系统只有在 proposition、subject 和 horizon
    # 对齐后才会把方向相反的观点视作真实冲突。
    proposition: str = ""
    subject: str = ""
    horizon: str = ""
    stance: str = "unknown"  # support | oppose | neutral | unknown
    version: int = 1
    supersedes_claim_id: str | None = None


@dataclass
class AgentReport:
    agent: str
    display_name: str
    role: str
    analysis: str
    position: str = "unknown"
    score: float | None = None
    confidence: float = 0.0
    claims: list[Claim] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    missing_data: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    failed: bool = False
    error: str | None = None
    revised: bool = False
    status: str = "completed"  # completed | insufficient_data | failed
    data_quality: str = "unknown"
    # 由后端按岗位的数据契约计算，不由模型自行声称。用于前端解释本次
    # 研究能分析到什么范围，以及共识器如何降低该岗位的影响力。
    data_capability: dict[str, Any] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    risk_level: str = "unknown"  # risk agent: green | yellow | red
    risk_constraints: list[str] = field(default_factory=list)
    action_allowed: bool | None = None
    # 岗位自己的结构化结论。它与历史 ``analysis`` 并存，前者用于新界面，
    # 后者保持旧报告、讨论与持久化读取兼容。
    structured_result: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Challenge:
    from_agent: str
    target_agent: str
    challenge: str
    evidence_ids: list[str] = field(default_factory=list)
    severity: str = "medium"
    response: str = ""
    accepted: bool | None = None
    challenge_id: str = ""
    source_claim_id: str = ""
    target_claim_id: str = ""
    proposition: str = ""
    subject: str = ""
    horizon: str = ""
    issue_type: str = "logical_conflict"
    resolution_rule: str = "补充证据、修订主张，或明确撤回主张"
    status: str = "pending"  # pending | resolved | unresolved | invalid
    round_count: int = 0
    resolution_reason: str = ""
    requested_evidence: list[str] = field(default_factory=list)
    response_evidence_ids: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DebateAction:
    """分析师在一次定向质询中的受控动作。"""

    action: str  # answer | request_evidence | revise_claim | withdraw_claim | maintain_claim | mark_unresolved
    agent: str
    challenge_id: str
    target_claim_id: str = ""
    reason: str = ""
    tool: str | None = None
    response: str = ""
    evidence_ids: list[str] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DebateResolution:
    """一项冲突的可审计停止结果。"""

    challenge_id: str
    status: str  # resolved | unresolved | invalid
    reason: str
    rounds: int = 0
    remaining_uncertainty: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConsensusResult:
    rating: str
    position: str
    confidence: float
    distribution: dict[str, int]
    dissenting_opinions: list[str] = field(default_factory=list)
    risk_level: str = "unknown"
    risk_constraints: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
