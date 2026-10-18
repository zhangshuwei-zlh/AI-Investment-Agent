"""定向质询 Agent Loop 的离线行为验证。"""

from __future__ import annotations

import json

from stock_platform.domain.models import Evidence, ToolResult
from stock_platform.domain.research_models import AgentReport, Claim
from stock_platform.research.debate import ConflictDetector, DebateAgentLoop
from stock_platform.tools import ToolRegistry


def _report(agent: str, position: str, claim: Claim) -> AgentReport:
    names = {"technical": "技术分析师", "fund_flow": "资金面分析师", "fundamental": "基本面分析师"}
    return AgentReport(
        agent=agent,
        display_name=names[agent],
        role="测试岗位",
        analysis=claim.statement,
        position=position,
        confidence=claim.confidence,
        claims=[claim],
        evidence_ids=claim.evidence_ids,
        status="completed",
    )


def _execution_reports() -> dict[str, AgentReport]:
    return {
        "technical": _report("technical", "bullish", Claim(
            claim_id="cl_tech", statement="短期突破已经确认", proposition="execution_confirmation",
            horizon="execution", subject="600519", stance="support", confidence=0.8,
            evidence_ids=["ev_price"],
        )),
        "fund_flow": _report("fund_flow", "bearish", Claim(
            claim_id="cl_flow", statement="资金尚未确认突破", proposition="execution_confirmation",
            horizon="execution", subject="600519", stance="oppose", confidence=0.75,
            evidence_ids=["ev_flow"],
        )),
    }


def test_conflict_detector_requires_same_proposition_subject_and_horizon():
    reports = _execution_reports()
    conflicts = ConflictDetector().detect(reports)
    assert len(conflicts) == 1
    assert conflicts[0].source_claim_id == "cl_tech"
    assert conflicts[0].target_claim_id == "cl_flow"

    reports["fund_flow"].claims[0].horizon = "thesis"
    assert ConflictDetector().detect(reports) == []


class RevisionClient:
    def __init__(self, *, request_tool: bool = False):
        self.request_tool = request_tool
        self.revision_calls = 0

    def call_api(self, messages, **_kwargs):
        joined = "\n".join(message["content"] for message in messages)
        if "只完成交叉质询" in joined:
            return json.dumps({"challenges": [{
                "target_agent": "fund_flow",
                "target_claim_id": "cl_flow",
                "challenge": "资金证据是否足以否定短期突破？",
                "evidence_ids": ["ev_price"],
                "severity": "high",
            }]}, ensure_ascii=False)
        self.revision_calls += 1
        if self.request_tool and self.revision_calls == 1:
            return json.dumps({
                "action": "request_evidence",
                "tool": "get_fund_flow",
                "reason": "需要刷新资金连续性数据",
            }, ensure_ascii=False)
        return json.dumps({
            "action": "revise_claim",
            "target_claim_id": "cl_flow",
            "position": "neutral",
            "confidence": 0.55,
            "revised_analysis": "价格突破存在，但资金确认仍不足，改为等待验证。",
            "claims": [{
                "statement": "资金证据不足以否定突破，但尚不能确认",
                "proposition": "execution_confirmation",
                "horizon": "execution",
                "subject": "600519",
                "stance": "neutral",
                "evidence_ids": ["ev_flow_new" if self.request_tool else "ev_flow"],
                "confidence": 0.55,
            }],
            "risks": [],
            "missing_data": [],
        }, ensure_ascii=False)


def test_debate_loop_revises_claim_and_stops_when_conflict_resolves():
    reports = _execution_reports()
    candidates = ConflictDetector().detect(reports)
    loop = DebateAgentLoop("test", client=RevisionClient())
    state = loop.prepare(reports, {"symbol": "600519", "name": "贵州茅台"}, candidates)
    result = loop.step(reports, {"symbol": "600519", "name": "贵州茅台"}, state, {"tool_results": {}})
    assert result["debate_state"]["completed"] is True
    assert result["resolutions"][0]["status"] == "resolved"
    assert result["reports"]["fund_flow"].position == "neutral"
    assert result["reports"]["fund_flow"].claims[0].supersedes_claim_id == "cl_flow"


def test_debate_loop_can_request_authorized_evidence_before_revision():
    class FundFlowTool:
        def execute(self, *_args):
            return ToolResult(
                success=True,
                data={"data_success": True, "rows": [{"date": "2026-08-28", "main_net": -100}]},
                source="test_fund_flow",
                quality="complete",
                evidence=[Evidence(source="test_fund_flow", evidence_id="ev_flow_new")],
            )

    registry = ToolRegistry()
    registry.register("get_fund_flow", FundFlowTool(), allowed_agents={"fund_flow"})
    reports = _execution_reports()
    candidates = ConflictDetector().detect(reports)
    loop = DebateAgentLoop("test", client=RevisionClient(request_tool=True), tool_registry=registry)
    context = {"symbol": "600519", "period": "1y", "stock_info": {"symbol": "600519"}, "tool_results": {}}
    state = loop.prepare(reports, context["stock_info"], candidates)

    first = loop.step(reports, context["stock_info"], state, context)
    assert first["debate_state"]["completed"] is False
    assert first["round"]["name"] == "补充证据"
    assert "ev_flow_new" in first["reports"]["fund_flow"].evidence_ids

    second = loop.step(first["reports"], context["stock_info"], first["debate_state"], context)
    assert second["debate_state"]["completed"] is True
    assert second["resolutions"][0]["status"] == "resolved"
    assert second["debate_state"]["total_tool_calls"] == 1
