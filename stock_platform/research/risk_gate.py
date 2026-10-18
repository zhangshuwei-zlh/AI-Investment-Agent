"""研究风险闸门。

风险审查器不与研究岗位做多空投票。此处只判断研究覆盖与风险审查是否允许
形成行动建议；方向只来自五项可验证的 Research View。
"""

from __future__ import annotations

from stock_platform.domain.research_models import AgentReport
from stock_platform.research.contracts import RiskGateResult


class ResearchRiskGate:
    CORE_ROLES = ("technical", "fundamental", "news")
    AUXILIARY_ROLES = ("fund_flow", "market_sentiment")

    def evaluate(
        self,
        reports: dict[str, AgentReport],
        active_roles: set[str],
        coverage: dict[str, object] | None = None,
    ) -> RiskGateResult:
        reasons: list[str] = []
        constraints: list[str] = []
        missing_core = [key for key in self.CORE_ROLES if key in active_roles and (key not in reports or reports[key].failed)]
        if missing_core:
            reasons.append(f"关键研究岗位未完成：{'、'.join(missing_core)}")
            constraints.append("关键岗位缺失，本次不得形成主动建仓建议。")
            return RiskGateResult("red", False, reasons, constraints)

        incomplete = [
            report.display_name for key, report in reports.items()
            if key not in self.AUXILIARY_ROLES and (report.status == "insufficient_data" or report.failed)
        ]
        coverage_status = str((coverage or {}).get("status", ""))
        coverage_reasons = [str(item) for item in (coverage or {}).get("reasons", []) if item]
        if coverage_status == "blocked":
            reasons.extend(coverage_reasons)
            constraints.append("核心研究或证据核验未完成，本次不得形成行动建议。")
            return RiskGateResult("red", False, list(dict.fromkeys(reasons)), constraints)
        if coverage_status == "limited" or incomplete:
            if incomplete:
                reasons.append(f"研究覆盖不完整：{'、'.join(incomplete)}")
            reasons.extend(coverage_reasons)
            return RiskGateResult(
                "yellow", False, list(dict.fromkeys(reasons)),
                constraints or ["研究处于受限状态，补齐关键数据后再评估行动条件。"],
            )

        # 保留旧调用方兼容：历史流程若仍传入 risk_management 报告，未知风险灯
        # 仍应阻断行动；新图不会创建该方向报告。
        risk = reports.get("risk_management")
        if risk is not None:
            constraints.extend(risk.risk_constraints or risk.risks)
            if risk.risk_level == "red" or risk.action_allowed is False:
                reasons.append("风险审查触发红灯或禁止操作条件")
                return RiskGateResult("red", False, reasons, constraints or ["风险红灯，禁止新增仓位。"])
            if risk.risk_level in {"yellow", "unknown"} or risk.action_allowed is not True:
                reasons.append("风险审查尚未明确允许形成行动建议")
                return RiskGateResult("yellow", False, reasons, constraints or ["等待风险或数据条件改善后复核。"])

        return RiskGateResult("green", True, reasons, constraints)
