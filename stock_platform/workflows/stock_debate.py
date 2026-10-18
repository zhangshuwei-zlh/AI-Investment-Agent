"""六方股票研究讨论协议。

这里不再让一个模型模拟“团队对话”。每个已完成的分析师都会读取其他
分析师的结构化报告，独立提出质询并修正自己的立场，最后交给确定性的
共识引擎计算结果。
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from stock_platform.agents.stock_analysis_agents import StockAnalysisAgents
from stock_platform.domain.research_models import AgentReport, Challenge
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, DeepSeekClient
import prompts


AGENT_META = {
    "technical": ("技术分析师", "趋势、指标、支撑阻力和交易信号"),
    "fundamental": ("基本面分析师", "财务质量、成长性、行业地位和估值"),
    "fund_flow": ("资金面分析师", "资金流、量价关系、筹码和主力行为"),
    "risk_management": ("风险管理师", "风险事件、数据缺口、流动性和风险约束"),
    "market_sentiment": ("市场情绪分析师", "市场热度、活跃度和情绪变化"),
    "news": ("新闻分析师", "公告、新闻、事件可信度和影响窗口"),
}

AGENT_EVIDENCE_SOURCES = {
    "technical": {"stock_data"},
    "fundamental": {"financial_data", "quarterly_report_data"},
    "fund_flow": {"fund_flow_akshare", "fund_flow"},
    "risk_management": {"risk_data"},
    "market_sentiment": {"market_sentiment_data", "market_sentiment"},
    "news": {"qstock_news_data", "stock_news"},
}


class StockDebate:
    """运行“公开观点—交叉质询—回应修正”三阶段讨论。"""

    def __init__(self, model: str, client: DeepSeekClient | None = None):
        self.client = client or DeepSeekClient(model=model)

    def run(
        self,
        agents_results: dict[str, dict[str, Any]],
        stock_info: dict[str, Any],
        evidence: list[dict[str, Any]] | None = None,
        *,
        max_workers: int = 4,
        progress_callback: Callable[[str, int], None] | None = None,
    ) -> dict[str, Any]:
        reports = self._initial_reports(agents_results, evidence or [])
        active = {key: report for key, report in reports.items() if not report.failed}
        if not active:
            return {"rounds": [], "reports": {}, "challenges": [], "consensus_input": {}}

        self._report_progress(progress_callback, "正在整理六方公开报告", 81)
        public_reports = self._public_reports(active)
        challenge_payloads = self._parallel_round(
            active,
            lambda key, report: prompts.render(
                "stock.cross_challenge",
                agent=self._agent_context(key),
                stock=stock_info,
                report=report.analysis[:5000],
                reports=public_reports,
            ),
            max_workers,
            progress_callback=progress_callback,
            stage="六方交叉质询中",
            start_progress=82,
            end_progress=88,
        )
        challenges = self._collect_challenges(challenge_payloads)
        incoming = self._incoming_challenges(challenges)
        revised_payloads = self._parallel_round(
            active,
            lambda key, report: prompts.render(
                "stock.revision",
                agent=self._agent_context(key),
                stock=stock_info,
                report=report.analysis[:5000],
                challenges=incoming.get(key, []),
            ),
            max_workers,
            progress_callback=progress_callback,
            stage="分析师回应质询并复核中",
            start_progress=89,
            end_progress=95,
        )
        revised = {
            key: self._revised_report(active[key], revised_payloads.get(key, {"_failed": True, "error": "未收到复核结果"}))
            for key in active
        }

        ordered = {key: revised[key] for key in reports if key in revised}
        return {
            "rounds": [
                {"name": "独立分析", "reports": {key: item.to_dict() for key, item in active.items()}},
                {
                    "name": "交叉质询",
                    "challenges": [item.to_dict() for item in challenges],
                },
                {"name": "回应质询并修正", "reports": {key: item.to_dict() for key, item in ordered.items()}},
            ],
            "reports": {key: item.to_dict() for key, item in ordered.items()},
            "challenges": [item.to_dict() for item in challenges],
            "consensus_input": {key: item.to_dict() for key, item in ordered.items()},
        }

    def _initial_reports(self, results: dict[str, dict[str, Any]], evidence: list[dict[str, Any]]) -> dict[str, AgentReport]:
        reports: dict[str, AgentReport] = {}
        for key, (display_name, role) in AGENT_META.items():
            if key not in results:
                continue
            value = results.get(key) or {}
            allowed_sources = AGENT_EVIDENCE_SOURCES.get(key, set())
            evidence_ids = [
                str(item.get("evidence_id"))
                for item in evidence
                if item.get("evidence_id") and item.get("source") in allowed_sources
            ]
            reports[key] = AgentReport(
                agent=key,
                display_name=display_name,
                role=role,
                analysis=str(value.get("analysis", "")),
                evidence_ids=evidence_ids,
                failed=bool(value.get("failed")),
                error=value.get("error"),
            )
        return reports

    @staticmethod
    def _public_reports(reports: dict[str, AgentReport]) -> list[dict[str, Any]]:
        """交叉质询只看公开报告和证据编号，不暴露其他分析师的原始工具数据。"""
        return [
            {
                "agent": key,
                "display_name": report.display_name,
                "role": report.role,
                "analysis": report.analysis[:5000],
                "evidence_ids": report.evidence_ids,
            }
            for key, report in reports.items()
        ]

    @staticmethod
    def _agent_context(key: str) -> dict[str, str]:
        display_name, role = AGENT_META[key]
        return {"key": key, "display_name": display_name, "role": role}

    @staticmethod
    def _report_progress(
        callback: Callable[[str, int], None] | None, stage: str, progress: int
    ) -> None:
        if callback:
            callback(stage, progress)

    def _parallel_round(
        self,
        reports: dict[str, AgentReport],
        prompt_factory: Callable[[str, AgentReport], tuple[list[dict[str, str]], dict[str, Any]]],
        max_workers: int,
        *,
        progress_callback: Callable[[str, int], None] | None,
        stage: str,
        start_progress: int,
        end_progress: int,
    ) -> dict[str, dict[str, Any]]:
        def run_one(item):
            key, report = item
            try:
                messages, params = prompt_factory(key, report)
                response = self.client.call_api(messages, **params)
                return key, self._parse_response(response)
            except Exception as exc:
                return key, {"_failed": True, "error": str(exc), "position": "unknown"}

        output = {}
        with ThreadPoolExecutor(max_workers=min(max_workers, len(reports)), thread_name_prefix="stock-debate") as executor:
            futures = [executor.submit(run_one, item) for item in reports.items()]
            total = len(futures)
            for completed, future in enumerate(as_completed(futures), start=1):
                key, payload = future.result()
                output[key] = payload
                progress = start_progress + int((end_progress - start_progress) * completed / total)
                self._report_progress(progress_callback, f"{stage}（{completed}/{total}）", progress)
        return output

    @staticmethod
    def _collect_challenges(payloads: dict[str, dict[str, Any]]) -> list[Challenge]:
        challenges = []
        for key, payload in payloads.items():
            for item in payload.get("challenges", []) or []:
                if not isinstance(item, dict) or not item.get("challenge"):
                    continue
                challenges.append(Challenge(
                    from_agent=key,
                    target_agent=str(item.get("target_agent", "unknown")),
                    challenge=str(item["challenge"]),
                    evidence_ids=[str(value) for value in item.get("evidence_ids", []) if value],
                    severity=str(item.get("severity", "medium")),
                ))
        return challenges

    @staticmethod
    def _incoming_challenges(challenges: list[Challenge]) -> dict[str, list[dict[str, Any]]]:
        incoming: dict[str, list[dict[str, Any]]] = {}
        for challenge in challenges:
            incoming.setdefault(challenge.target_agent, []).append(challenge.to_dict())
        return incoming

    @staticmethod
    def _parse_response(response: str) -> dict[str, Any]:
        if not response or response.startswith(API_FAILURE_PREFIX):
            return {"_failed": True, "error": response or "分析师复核失败", "revised_analysis": response or "分析师复核失败", "position": "unknown", "confidence": 0}
        try:
            match = re.search(r"\{.*\}", response, re.DOTALL)
            if match:
                value = json.loads(match.group())
                return value if isinstance(value, dict) else {"revised_analysis": response}
        except (json.JSONDecodeError, TypeError):
            pass
        return {"revised_analysis": response, "position": "unknown", "confidence": 0}

    @staticmethod
    def _revised_report(base: AgentReport, payload: dict[str, Any]) -> AgentReport:
        if payload.get("_failed"):
            return AgentReport(
                agent=base.agent,
                display_name=base.display_name,
                role=base.role,
                analysis=base.analysis,
                position="unknown",
                confidence=0.0,
                evidence_ids=base.evidence_ids,
                failed=True,
                error=str(payload.get("error", "复核失败")),
                revised=False,
            )
        position = str(payload.get("position", "unknown")).lower()
        if position not in {"bullish", "neutral", "bearish", "unknown"}:
            position = "unknown"
        confidence = payload.get("confidence", 0.0)
        try:
            confidence = max(0.0, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            confidence = 0.0
        claims = []
        for claim in payload.get("claims", []) or []:
            if isinstance(claim, dict) and claim.get("statement"):
                claims.append({
                    "statement": str(claim["statement"]),
                    "evidence_ids": [str(value) for value in claim.get("evidence_ids", []) if value],
                    "confidence": claim.get("confidence", confidence),
                })
        return AgentReport(
            agent=base.agent,
            display_name=base.display_name,
            role=base.role,
            analysis=str(payload.get("revised_analysis") or base.analysis),
            position=position,
            confidence=confidence,
            claims=claims,
            risks=[str(item) for item in payload.get("risks", []) if item],
            missing_data=[str(item) for item in payload.get("missing_data", []) if item],
            evidence_ids=base.evidence_ids,
            failed=False,
            revised=True,
        )
