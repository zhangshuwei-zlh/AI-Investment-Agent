"""五项研究观点的确定性共识计算，不使用第六个模型拍板。"""

from __future__ import annotations

from typing import Any

from stock_platform.domain.research_models import ConsensusResult


class ConsensusEngine:
    WEIGHTS = {
        "technical": 0.20,
        "fundamental": 0.25,
        "fund_flow": 0.20,
        "market_sentiment": 0.10,
        "news": 0.15,
    }

    def resolve(self, reports: dict[str, dict[str, Any]]) -> ConsensusResult:
        distribution = {"bullish": 0, "neutral": 0, "bearish": 0, "unknown": 0}
        weighted = {"bullish": 0.0, "neutral": 0.0, "bearish": 0.0}
        confidence_values: list[float] = []
        evidence_ids: list[str] = []
        dissenting: list[str] = []

        # 风险审查器只决定研究是否允许转化为行动，不是方向研究员，绝不能
        # 进入多空分布、异议清单或模型置信度统计。
        research_reports = {
            key: report for key, report in reports.items()
            if key in self.WEIGHTS
        }

        for key, report in research_reports.items():
            position = str(report.get("position", "unknown")).lower()
            if position not in distribution:
                position = "unknown"
            distribution[position] += 1
            evidence_ids.extend(str(item) for item in report.get("evidence_ids", []) if item)
            try:
                confidence = max(0.0, min(1.0, float(report.get("confidence", 0))))
            except (TypeError, ValueError):
                confidence = 0.0
            confidence_values.append(confidence)
            weight = self.WEIGHTS.get(key, 0.0)
            capability = report.get("data_capability") or {}
            try:
                capability_multiplier = max(0.0, min(1.0, float(capability.get("confidence_multiplier", 1.0))))
            except (TypeError, ValueError):
                capability_multiplier = 1.0
            if position in weighted:
                # 即使模型因 Prompt 遗漏置信度而返回 0，也不能让快照级证据
                # 获得与完整数据相同的最低投票权。
                weighted[position] += weight * max(confidence, 0.25) * capability_multiplier

        position = max(weighted, key=weighted.get) if any(weighted.values()) else "unknown"
        if position == "bullish" and weighted["bullish"] >= weighted["bearish"] + 0.12:
            rating = "偏多"
        elif position == "bearish" and weighted["bearish"] >= weighted["bullish"] + 0.12:
            rating = "偏空"
        else:
            position = "neutral"
            rating = "观察"
        for key, report in research_reports.items():
            if report.get("position") not in (position, "unknown"):
                dissenting.append(f"{report.get('display_name', report.get('agent_name', key))}：{report.get('position')}")

        confidence = sum(confidence_values) / len(confidence_values) if confidence_values else 0.0
        explanation = f"五项研究观点分布：{distribution}；加权方向：{position}。风险审查结果独立决定行动边界。"
        return ConsensusResult(
            rating=rating,
            position=position,
            confidence=confidence,
            distribution=distribution,
            dissenting_opinions=dissenting,
            risk_level="unknown",
            risk_constraints=[],
            evidence_ids=sorted(set(evidence_ids)),
            explanation=explanation,
        )

    def to_decision(self, result: ConsensusResult) -> dict[str, Any]:
        return {
            "rating": result.rating,
            "target_price": None,
            "operation_advice": result.explanation,
            "position_size": "待结合用户风险偏好决定" if result.rating == "偏多" else "暂不建议主动加仓",
            "confidence_level": round(result.confidence * 10, 1),
            "risk_warning": "；".join(result.risk_constraints) or "未发现明确的高等级风险，但仍需核对数据来源",
            "consensus": result.to_dict(),
            "evidence_ids": result.evidence_ids,
        }
