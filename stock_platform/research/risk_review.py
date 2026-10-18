"""研究完成后的独立风险审查。"""

from __future__ import annotations

import json
import re
from typing import Any

import prompts

from stock_platform.domain.research_models import AgentReport
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, DeepSeekClient
from stock_platform.research.contracts import RiskGateResult


class RiskReviewAgent:
    """第二道防线：只读取公开 Claim 与专用风险事实，不参与方向投票。"""

    def __init__(self, model: str, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient(model=model)

    def review(
        self,
        reports: dict[str, AgentReport],
        stock_info: dict[str, Any],
        *,
        risk_evidence: dict[str, Any] | None = None,
        coverage: dict[str, Any] | None = None,
    ) -> RiskGateResult | None:
        """审查五项 Research View。

        ``risk_evidence`` 是专用风险采集器的结果，而不是第六位方向分析师的
        报告。这样风险审查既能看减持/解禁等硬事实，也不会重复搜索新闻。
        """
        public_reports = [
            {
                "agent": key,
                "position": report.position,
                "claims": [claim.__dict__ for claim in report.claims],
                "risks": report.risks,
                "missing_data": report.missing_data,
                "status": report.status,
                "evidence_ids": report.evidence_ids,
            }
            for key, report in reports.items()
            if not report.failed
        ]
        risk_context = self._risk_context(risk_evidence, coverage)
        messages, params = prompts.render(
            "stock.risk_review",
            stock=stock_info,
            risk_report=risk_context,
            reports=public_reports,
        )
        payload = self._parse(self.client.call_api(messages, **params))
        if not payload:
            return None
        level = self._normalize_level(payload.get("risk_level"))
        if level == "unknown":
            return None
        allowed_ids = {item for report in reports.values() for item in report.evidence_ids}
        special_risk_ids = self._evidence_ids(risk_evidence)
        allowed_ids.update(special_risk_ids)
        ids = [str(item) for item in payload.get("evidence_ids", []) if item in allowed_ids]
        reasons = [str(item) for item in payload.get("reasons", []) if item]
        constraints = [str(item) for item in payload.get("constraints", []) if item]
        # 风险复核不是“数据缺口即否决”的第六位分析师。若没有采集到可
        # 核验的专项风险事件，它只能补充展示信息，不能把中性研究降成黄灯。
        # 这条规则放在代码层，不能只依赖模型遵守 Prompt。
        # 必须实际引用专项风险工具产生的证据；复用技术/新闻证据不能把
        # 常规研究分歧伪装成专项硬风险。
        if not self._has_verified_special_risk(risk_evidence) or not any(item in special_risk_ids for item in ids):
            return RiskGateResult("green", True, [], [])
        return RiskGateResult(level, bool(payload.get("action_allowed")) and level == "green", reasons, constraints)

    @staticmethod
    def _has_verified_special_risk(result: dict[str, Any] | None) -> bool:
        """只有已核验的解禁、减持或重要事项才能收紧最终风险闸门。"""
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            return False
        dimensions = data.get("dimension_status")
        if isinstance(dimensions, dict):
            return any(value == "verified_event" for value in dimensions.values())
        return data.get("risk_verification_status") == "verified_event"

    @staticmethod
    def _evidence_ids(result: dict[str, Any] | None) -> set[str]:
        if not isinstance(result, dict):
            return set()
        return {
            str(item.get("evidence_id"))
            for item in result.get("evidence", []) or []
            if isinstance(item, dict) and item.get("evidence_id")
        }

    @classmethod
    def _risk_context(
        cls,
        result: dict[str, Any] | None,
        coverage: dict[str, Any] | None,
    ) -> dict[str, Any]:
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            data = {}
        return {
            "kind": "special_risk_evidence",
            "source": result.get("source") if isinstance(result, dict) else "not_collected",
            "tool_success": bool(result and result.get("success")),
            "data_success": bool(data.get("data_success")),
            "data_quality": data.get("data_quality") or (result or {}).get("quality", "unknown"),
            "verification_status": data.get("risk_verification_status") or "unavailable",
            "available_dimensions": data.get("available_dimensions", []),
            "verified_empty_dimensions": data.get("verified_empty_dimensions", []),
            "missing_dimensions": data.get("missing_dimensions", []),
            "dimension_status": data.get("dimension_status", {}),
            "error": (result or {}).get("error") or data.get("error"),
            "evidence_ids": sorted(cls._evidence_ids(result)),
            "research_coverage": coverage or {},
        }

    @staticmethod
    def _parse(raw: str) -> dict[str, Any] | None:
        if not raw or raw.startswith(API_FAILURE_PREFIX):
            return None
        match = re.search(r"\{[\s\S]*\}", raw)
        if not match:
            return None
        try:
            value = json.loads(match.group())
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None

    @staticmethod
    def _normalize_level(value: Any) -> str:
        text = str(value or "").lower().strip()
        return {
            "green": "green", "low": "green", "低": "green",
            "yellow": "yellow", "medium": "yellow", "中": "yellow", "中等": "yellow",
            "red": "red", "high": "red", "高": "red",
        }.get(text, "unknown")
