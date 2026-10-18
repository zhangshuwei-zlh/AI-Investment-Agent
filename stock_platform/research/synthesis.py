"""五维研究的确定性关系计算与受控最终报告生成。"""

from __future__ import annotations

import json
import re
from typing import Any

import prompts

from stock_platform.domain.research_models import AgentReport
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, DeepSeekClient


_STANCE_BY_POSITION = {
    "bullish": "support", "bearish": "oppose", "neutral": "neutral", "unknown": "unknown",
}
_DIMENSIONS = {"fundamental", "news", "technical", "fund_flow", "market_sentiment"}


class ResearchDecisionStateBuilder:
    """把不同时间尺度的研究结果组合成稳定的决策状态。

    它不比较哪个分析师更正确，只表达维度间的固定关系：基本面与事件形成
    长期逻辑，技术、资金和市场环境形成短期执行条件。
    """

    def build(self, reports: dict[str, AgentReport]) -> dict[str, Any]:
        thesis = self._thesis_state(reports)
        execution = self._execution_state(reports)
        rating, position = self._overall_state(thesis["status"], execution["status"])
        return {
            "schema_version": 1,
            "thesis": thesis,
            "execution": execution,
            "overall": {
                "rating": rating,
                "position": position,
                "action_condition_met": thesis["status"] == "supported" and execution["status"] == "confirmed",
            },
        }

    def _thesis_state(self, reports: dict[str, AgentReport]) -> dict[str, Any]:
        fundamental = self._stance(reports.get("fundamental"))
        news = self._stance(reports.get("news"))
        if fundamental == "oppose":
            status, reason = "invalid", "基本面证据不支持当前长期投资逻辑。"
        elif fundamental == "support" and news == "oppose":
            status, reason = "weakened", "基本面仍有支持，但近期事件对长期逻辑形成负面约束。"
        elif fundamental == "support":
            status, reason = "supported", "基本面支持长期逻辑，事件维度未提供明确破坏性反证。"
        elif fundamental == "neutral":
            status, reason = "weakened", "基本面正负信号并存，长期逻辑仍需后续数据确认。"
        else:
            status, reason = "uncertain", "缺少可用的基本面结论，不能确认长期投资逻辑。"
        return self._axis_payload(status, reason, reports, ("fundamental", "news"), "thesis")

    def _execution_state(self, reports: dict[str, AgentReport]) -> dict[str, Any]:
        technical = self._stance(reports.get("technical"))
        fund_flow = self._stance(reports.get("fund_flow"))
        market = self._stance(reports.get("market_sentiment"))
        if technical == "unknown":
            status, reason = "uncertain", "技术条件缺少可用结论，无法判断短期执行状态。"
        elif technical == "oppose":
            status, reason = "not_confirmed", "技术条件尚未成立，资金或市场环境不能单独产生执行建议。"
        elif technical == "neutral":
            status, reason = "not_confirmed", "技术结构尚未形成明确执行条件。"
        elif fund_flow == "oppose":
            status, reason = "not_confirmed", "技术信号存在，但资金维度未提供确认。"
        elif fund_flow in {"neutral", "unknown"}:
            status, reason = "partial", "技术条件有所改善，但资金确认仍不充分。"
        elif market == "oppose":
            status, reason = "partial", "技术与资金已有确认，但市场环境限制当前执行强度。"
        else:
            status, reason = "confirmed", "技术条件获得资金确认，市场环境未形成明确反向限制。"
        return self._axis_payload(
            status, reason, reports, ("technical", "fund_flow", "market_sentiment"), "execution"
        )

    @staticmethod
    def _stance(report: AgentReport | None) -> str:
        if report is None or report.failed or report.status != "completed":
            return "unknown"
        return _STANCE_BY_POSITION.get(str(report.position).lower(), "unknown")

    @classmethod
    def _axis_payload(
        cls,
        status: str,
        reason: str,
        reports: dict[str, AgentReport],
        dimensions: tuple[str, ...],
        horizon: str,
    ) -> dict[str, Any]:
        supporting: list[str] = []
        limiting: list[str] = []
        missing: list[str] = []
        for key in dimensions:
            report = reports.get(key)
            if report is None or report.failed or report.status != "completed":
                missing.append(key)
                continue
            for claim in report.claims:
                if claim.horizon and claim.horizon != horizon:
                    continue
                stance = claim.stance or _STANCE_BY_POSITION.get(report.position, "unknown")
                target = supporting if stance == "support" else limiting if stance == "oppose" else None
                if target is not None and claim.claim_id:
                    target.append(claim.claim_id)
        return {
            "status": status,
            "reason": reason,
            "supporting_claim_ids": list(dict.fromkeys(supporting)),
            "limiting_claim_ids": list(dict.fromkeys(limiting)),
            "missing_dimensions": missing,
        }

    @staticmethod
    def _overall_state(thesis: str, execution: str) -> tuple[str, str]:
        if thesis == "invalid":
            return "偏空", "bearish"
        if thesis == "supported" and execution == "confirmed":
            return "偏多", "bullish"
        return "观察", "neutral"


class FinalReportAnalyst:
    """仅解释后端决策状态，不拥有评级、风险或行动权限。"""

    def __init__(self, model: str, *, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient(model=model)

    def summarize(
        self,
        reports: dict[str, AgentReport],
        stock_info: dict[str, Any],
        research_context: dict[str, Any],
        decision_state: dict[str, Any],
        risk_gate: dict[str, Any],
        *,
        position_snapshot: dict[str, Any] | None = None,
        price_trend: dict[str, Any] | None = None,
        previous_review: dict[str, Any] | None = None,
        research_comparison: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        holding_context = research_context.get("holding_monitor") if isinstance(research_context, dict) else None
        holding_mode = isinstance(holding_context, dict) and bool(holding_context)
        allowed_evidence = {
            evidence_id for report in reports.values() for evidence_id in report.evidence_ids if evidence_id
        }
        known_claims = {
            key: {claim.claim_id for claim in report.claims if claim.claim_id}
            for key, report in reports.items()
        }
        known_evidence = {
            key: {evidence_id for evidence_id in report.evidence_ids if evidence_id}
            for key, report in reports.items()
        }
        public_reports = {
            key: {
                "status": report.status,
                "analysis": report.analysis,
                "position": report.position,
                "confidence": report.confidence,
                "claims": [claim.__dict__ for claim in report.claims],
                "risks": report.risks,
                "missing_data": report.missing_data,
                "evidence_ids": report.evidence_ids,
                "data_capability": report.data_capability,
            }
            for key, report in reports.items()
            if key in _DIMENSIONS and not report.failed
        }
        prompt_name = "portfolio.holding_review" if holding_mode else "stock.final_report"
        messages, params = prompts.render(
            prompt_name,
            stock=stock_info,
            research_context=research_context,
            analyst_reports=public_reports,
            decision_state=decision_state,
            risk_gate=risk_gate,
            allowed_evidence_ids=sorted(allowed_evidence),
            holding_context=holding_context or {},
            position_snapshot=position_snapshot or {},
            price_trend=price_trend or {},
            previous_review=previous_review or {},
            research_comparison=research_comparison or {},
        )
        try:
            raw = self.client.call_api(messages, **params)
        except Exception:
            return self._fallback(reports, decision_state, risk_gate, holding_mode=holding_mode, position_snapshot=position_snapshot, price_trend=price_trend)
        payload = self._parse(raw)
        if payload is None:
            return self._fallback(reports, decision_state, risk_gate, holding_mode=holding_mode, position_snapshot=position_snapshot, price_trend=price_trend)
        result = self._normalize(payload, allowed_evidence, known_claims, known_evidence, holding_mode=holding_mode, position_snapshot=position_snapshot, price_trend=price_trend)
        if not result["summary"] or self._violates_action_boundary(result, risk_gate, holding_mode=holding_mode):
            return self._fallback(reports, decision_state, risk_gate, holding_mode=holding_mode, position_snapshot=position_snapshot, price_trend=price_trend)
        return result

    @staticmethod
    def _parse(raw: str) -> dict[str, Any] | None:
        if not raw or raw.startswith(API_FAILURE_PREFIX):
            return None
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            start, end = raw.find("{"), raw.rfind("}")
            if start < 0 or end <= start:
                return None
            try:
                value = json.loads(raw[start:end + 1])
            except json.JSONDecodeError:
                return None
        return value if isinstance(value, dict) else None

    @classmethod
    def _normalize(
        cls,
        payload: dict[str, Any],
        allowed_evidence: set[str],
        known_claims: dict[str, set[str]],
        known_evidence: dict[str, set[str]],
        *,
        holding_mode: bool = False,
        position_snapshot: dict[str, Any] | None = None,
        price_trend: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        findings: list[dict[str, Any]] = []
        for item in payload.get("dimension_findings", []) or []:
            if not isinstance(item, dict):
                continue
            dimension = str(item.get("dimension") or "")
            finding = str(item.get("finding") or "").strip()
            if dimension not in _DIMENSIONS or not finding:
                continue
            findings.append({
                "dimension": dimension,
                "finding": finding[:500],
                "claim_ids": [str(value) for value in item.get("claim_ids", []) if str(value) in known_claims.get(dimension, set())],
                "evidence_ids": [
                    str(value)
                    for value in item.get("evidence_ids", [])
                    if str(value) in allowed_evidence
                    and str(value) in known_evidence.get(dimension, set())
                ],
            })
        result = {
            "summary": str(payload.get("summary") or "").strip()[:300],
            "thesis_interpretation": str(payload.get("thesis_interpretation") or "").strip()[:800],
            "execution_interpretation": str(payload.get("execution_interpretation") or "").strip()[:800],
            "dimension_findings": findings[:5],
            "watch_conditions": cls._text_list(payload.get("watch_conditions")),
            "invalidation_conditions": cls._text_list(payload.get("invalidation_conditions")),
            "risks": cls._text_list(payload.get("risks")),
            "remaining_uncertainties": cls._text_list(payload.get("remaining_uncertainties")),
        }
        if holding_mode:
            result.update({
                "holding_status_explanation": str(payload.get("holding_status_explanation") or "").strip()[:800],
                "position_snapshot_interpretation": str(payload.get("position_snapshot_interpretation") or "").strip()[:800],
                "price_trend_interpretation": str(payload.get("price_trend_interpretation") or "").strip()[:800],
                "thesis_assessment": payload.get("thesis_assessment") if isinstance(payload.get("thesis_assessment"), dict) else {},
                "changes_since_entry": cls._text_list(payload.get("changes_since_entry")),
                "changes_since_last_review": cls._text_list(payload.get("changes_since_last_review")),
                "holding_observation": str(payload.get("holding_observation") or "").strip()[:1000],
                "holding_recommendation": str(payload.get("holding_recommendation") or "").strip()[:500],
                "position_snapshot": position_snapshot or {},
                "price_trend": price_trend or {},
            })
        return result

    @staticmethod
    def _text_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip()[:300] for item in value[:6] if str(item).strip()]

    @staticmethod
    def _violates_action_boundary(result: dict[str, Any], risk_gate: dict[str, Any], *, holding_mode: bool = False) -> bool:
        if risk_gate.get("action_allowed") and not holding_mode:
            return False
        text_parts = [
            str(result.get("summary") or ""),
            str(result.get("thesis_interpretation") or ""),
            str(result.get("execution_interpretation") or ""),
            str(result.get("holding_recommendation") or ""),
            str(result.get("holding_observation") or ""),
        ]
        for field in (
            "dimension_findings", "watch_conditions", "invalidation_conditions",
            "risks", "remaining_uncertainties",
        ):
            value = result.get(field) or []
            for item in value:
                text_parts.append(str(item.get("finding") or "") if isinstance(item, dict) else str(item))
        text = " ".join(text_parts)
        # 明确的否定性表述不属于越权建议，先从检查文本中移除。
        text = re.sub(r"(?:不|不可|不宜|不得|暂不)(?:建议|可以|适合|考虑)?[^，。；]{0,8}(?:买入|建仓|加仓|布局|介入)", "", text)
        return bool(re.search(
            r"(?:建议|可以|适合|可考虑|应当|宜)(?:立即|主动|直接|分批|逢低|择机)?"
            r"(?:买入|建仓|加仓|布局|介入)",
            text,
        ))

    @classmethod
    def _fallback(
        cls,
        reports: dict[str, AgentReport],
        decision_state: dict[str, Any],
        risk_gate: dict[str, Any],
        *,
        holding_mode: bool = False,
        position_snapshot: dict[str, Any] | None = None,
        price_trend: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        thesis = decision_state.get("thesis") or {}
        execution = decision_state.get("execution") or {}
        analyses = [report.analysis for report in reports.values() if report.analysis and not report.failed]
        risks = [risk for report in reports.values() for risk in report.risks if risk]
        missing = [item for report in reports.values() for item in report.missing_data if item]
        constraints = [str(item) for item in risk_gate.get("constraints", []) if item]
        result = {
            "summary": f"{thesis.get('reason', '长期逻辑仍需确认')}{execution.get('reason', '短期执行条件仍需确认')}",
            "thesis_interpretation": str(thesis.get("reason") or "长期逻辑仍需确认。"),
            "execution_interpretation": str(execution.get("reason") or "短期执行条件仍需确认。"),
            "dimension_findings": [],
            "watch_conditions": constraints[:3],
            "invalidation_conditions": [],
            "risks": list(dict.fromkeys(risks))[:6],
            "remaining_uncertainties": list(dict.fromkeys([*missing, *constraints, *analyses[:1]]))[:6],
        }
        if holding_mode:
            result.update({
                "holding_status_explanation": "根据后端确定的研究状态和风险闸门，对已有持仓进行复核。",
                "position_snapshot_interpretation": "持仓金额与浮动盈亏由后端按成本价、数量和当前价格计算。",
                "price_trend_interpretation": str((price_trend or {}).get("trend_summary") or "价格趋势数据不足。"),
                "thesis_assessment": {"status": "uncertain", "explanation": str(thesis.get("reason") or "原持仓逻辑仍需确认。")},
                "changes_since_entry": [], "changes_since_last_review": [],
                "holding_observation": str(thesis.get("reason") or "原持仓逻辑仍需确认。"),
                "holding_recommendation": "保持跟踪并按观察条件复核。",
                "position_snapshot": position_snapshot or {}, "price_trend": price_trend or {},
            })
        return result
