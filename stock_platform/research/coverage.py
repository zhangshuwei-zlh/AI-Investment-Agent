"""研究完整度的确定性判定。

研究完整度不是模型的主观置信度。它只回答：本次研究有哪些岗位、来源
和专用风险核验实际完成了，因此最终结论可被允许展示到什么程度。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from stock_platform.domain.research_models import AgentReport


CORE_ROLES = ("technical", "fundamental", "news")
# 大盘环境与资金流向均为单股研究的辅助确认层：有数据时可以形成受限观察，
# 但其数据覆盖不足不应否定经营、技术、事件等核心研究的可用结论。
AUXILIARY_ROLES = ("fund_flow", "market_sentiment")


@dataclass
class ResearchCoverage:
    status: str  # complete | limited | blocked
    completeness: float
    completed_roles: list[str] = field(default_factory=list)
    limited_roles: list[str] = field(default_factory=list)
    blocked_roles: list[str] = field(default_factory=list)
    source_status: dict[str, str] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    @property
    def action_eligible(self) -> bool:
        return self.status == "complete"

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["action_eligible"] = self.action_eligible
        return value


def _risk_source_status(result: dict[str, Any] | None) -> str:
    """返回专项风险的可审计核验状态，而不把不可用误判为风险。"""
    if not result:
        return "not_collected"
    if not result.get("success"):
        return "unavailable"
    data = result.get("data")
    if not isinstance(data, dict):
        return "unavailable"
    status = str(data.get("risk_verification_status") or "").strip()
    if status:
        return status
    if data.get("verified_empty") is True:
        return "verified_empty"
    if data.get("data_success"):
        return "partial" if data.get("data_quality") == "partial" else "verified_event"
    return "unavailable"


def assess_research_coverage(
    reports: dict[str, AgentReport],
    active_roles: set[str],
    tool_results: dict[str, dict[str, Any]] | None = None,
) -> ResearchCoverage:
    """根据岗位报告和专用风险核验得出可审计的研究状态。"""
    completed: list[str] = []
    limited: list[str] = []
    blocked: list[str] = []
    reasons: list[str] = []

    for key in sorted(active_roles):
        report = reports.get(key)
        if report is None or report.failed:
            blocked.append(key)
            reasons.append(f"{key} 研究岗位未完成")
        elif report.status != "completed" and key not in AUXILIARY_ROLES:
            limited.append(key)
            reasons.append(f"{report.display_name}数据不足")
        elif str((report.data_capability or {}).get("level", "full")) != "full" and key not in AUXILIARY_ROLES:
            limited.append(key)
            reasons.extend((report.data_capability or {}).get("reasons", []) or [f"{report.display_name}数据能力受限"])
        else:
            completed.append(key)

    tool_results = tool_results or {}
    risk_status = _risk_source_status(tool_results.get("get_risk_data"))
    source_status = {"special_risk": risk_status}

    # 核心岗位的 snapshot/limited 是可审计的受限研究，不等同于“岗位缺失”。
    # 只有未运行、运行失败或完全无数据时，才构成阻断。
    core_missing = [key for key in CORE_ROLES if key in active_roles and key in blocked]
    # 辅助岗位缺失不降低核心研究覆盖率；它们在各自报告卡片中仍展示
    # snapshot/limited/unavailable 状态和数据缺口。
    coverage_roles = [key for key in active_roles if key not in AUXILIARY_ROLES]
    total = len(coverage_roles) or 1
    # 完整度表达数据能力，而不再只是“岗位是否跑完”。没有数据能力对象的
    # 历史报告按 full 兼容；snapshot/limited 使用各自分值。
    score_by_level = {"full": 1.0, "limited": 0.7, "snapshot": 0.4, "unavailable": 0.0}
    score = 0.0
    for key in coverage_roles:
        report = reports.get(key)
        if report is None or report.failed:
            continue
        if report.status != "completed":
            continue
        level = str((report.data_capability or {}).get("level", "full"))
        score += score_by_level.get(level, 0.4)
    completeness = round(score / total, 2)
    if core_missing or blocked:
        status = "blocked"
    elif limited:
        status = "limited"
    else:
        status = "complete"
    return ResearchCoverage(
        status=status,
        completeness=completeness,
        completed_roles=completed,
        limited_roles=limited,
        blocked_roles=blocked,
        source_status=source_status,
        reasons=list(dict.fromkeys(reasons)),
    )
