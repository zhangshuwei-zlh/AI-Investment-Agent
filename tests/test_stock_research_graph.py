"""LangGraph 单股研究生产线的离线验证。"""

from __future__ import annotations

import json

from stock_platform.research.graph import StockResearchGraph
from stock_platform.research.risk_gate import ResearchRiskGate
from stock_platform.research.agent_runtime import SpecialistAgentRuntime
from stock_platform.research.profiles import PROFILES
from stock_platform.domain.research_models import AgentReport
from stock_platform.domain.models import Evidence, ToolResult
from stock_platform.tools import ToolRegistry


def _tool(data, evidence_id):
    return {
        "success": True,
        "data": data,
        "source": "test_source",
        "quality": "available",
        "evidence": [{"evidence_id": evidence_id}],
    }


class FakeResearchClient:
    """按运行时阶段返回确定性 JSON，不产生外部模型调用。"""

    def call_api(self, messages, **_kwargs):
        joined = "\n".join(message["content"] for message in messages)
        if "最终报告分析师" in joined:
            return json.dumps({
                "summary": "长期逻辑仍需确认，技术信号存在但资金未确认，当前继续观察。",
                "thesis_interpretation": "缺少基本面结论，长期逻辑仍需确认。",
                "execution_interpretation": "技术偏强，但资金确认不足。",
                "dimension_findings": [], "watch_conditions": ["等待资金确认"],
                "invalidation_conditions": [], "risks": [],
                "remaining_uncertainties": ["缺少基本面结论"],
            }, ensure_ascii=False)
        if "只完成交叉质询" in joined:
            target = "fund_flow" if '"agent": "fund_flow"' in joined else "technical"
            return json.dumps({"challenges": [{
                "target_agent": target,
                "challenge": "方向相反，请限定到当前证据、数据期间与失效条件。",
                "evidence_ids": ["ev_t"],
                "severity": "high",
            }]}, ensure_ascii=False)
        if "正在回应其他分析师" in joined:
            if "技术分析师" in joined:
                return json.dumps({"position": "neutral", "confidence": 0.65, "revised_analysis": "趋势存在但资金未确认，降级为中性。", "claims": [], "risks": ["量价确认不足"], "missing_data": []}, ensure_ascii=False)
            return json.dumps({"position": "neutral", "confidence": 0.62, "revised_analysis": "资金偏弱，需与趋势共同观察。", "claims": [], "risks": ["资金持续性待验证"], "missing_data": []}, ensure_ascii=False)
        if "技术分析师" in joined:
            return json.dumps({"action": "finalize", "report": {
                "analysis": "均线结构改善。", "position": "bullish", "confidence": 0.72,
                "claims": [{"statement": "价格位于 MA20 上方", "evidence_ids": ["ev_t"], "confidence": 0.72, "kind": "fact", "invalidation_conditions": ["跌回 MA20 下方"]}],
                "risks": [], "missing_data": []}}, ensure_ascii=False)
        if "资金面分析师" in joined or "资金流向分析师" in joined:
            return json.dumps({"action": "finalize", "report": {
                "analysis": "连续资金流未确认。", "position": "bearish", "confidence": 0.7,
                "claims": [{"statement": "近端资金流偏弱", "evidence_ids": ["ev_f"], "confidence": 0.7, "kind": "fact", "invalidation_conditions": ["连续净流入"]}],
                "risks": ["反弹缺乏资金确认"], "missing_data": []}}, ensure_ascii=False)
        if "风险管理师" in joined:
            return json.dumps({"action": "finalize", "report": {
                "analysis": "未发现硬风险，但应遵守观察纪律。", "position": "neutral", "confidence": 0.76,
                "claims": [{"statement": "风险数据未发现近期硬性事件", "evidence_ids": ["ev_r"], "confidence": 0.76, "kind": "fact"}],
                "risks": ["数据源覆盖有限"], "missing_data": [], "risk_level": "green",
                "risk_constraints": ["单次研究不构成自动建仓指令"], "action_allowed": True}}, ensure_ascii=False)
        raise AssertionError(f"未识别的调用：{joined[:200]}")


def test_graph_runs_specialists_then_constraint_synthesis_and_final_report():
    graph = StockResearchGraph(model="test", client_factory=FakeResearchClient)
    result = graph.run(
        stock_info={"symbol": "600519", "name": "贵州茅台", "current_price": 100.0},
        stock_data=[{"Close": 100.0, "High": 101.0, "Low": 99.0, "Volume": 1000}] * 120,
        indicators={"price": 100, "ma20": 95, "ma60": 90, "bb_upper": 110, "bb_lower": 88},
        financial_data=None,
        quarterly_data=None,
        fund_flow_data={"data_success": True, "fund_flow_data": {"data": [{"日期": f"2026-{index // 28 + 1:02d}-{index % 28 + 1:02d}", "主力净流入-净额": index} for index in range(120)]}},
        sentiment_data=None,
        news_data=None,
        risk_data={"data_success": True, "data_quality": "complete", "available_dimensions": ["events"]},
        tool_results={
            "get_stock_snapshot": _tool({"stock_info": {}, "stock_data": [{"Close": 100.0}] * 120, "indicators": {"price": 100}}, "ev_t"),
            "get_fund_flow": _tool({"data_success": True, "fund_flow_data": {"data": [{"日期": f"2026-{index // 28 + 1:02d}-{index % 28 + 1:02d}"} for index in range(120)]}}, "ev_f"),
            "get_risk_data": _tool({"data_success": True, "data_quality": "complete"}, "ev_r"),
        },
        enabled_analysts={"technical": True, "fundamental": False, "fund_flow": True, "risk": True, "sentiment": False, "news": False},
        period="1y",
    )

    reports = result["agents_results"]
    assert set(reports) == {"technical", "fund_flow"}
    assert "risk_management" not in result["discussion_result"]["consensus_input"]
    assert result["discussion_result"]["mode"] == "constraint_synthesis"
    assert result["discussion_result"]["challenges"] == []
    assert result["discussion_result"]["decision_state"]["execution"]["status"] == "not_confirmed"
    assert result["discussion_result"]["research_governance"]["risk_gate"]["level"] == "green"
    assert result["discussion_result"]["research_governance"]["risk_gate"]["action_allowed"] is False
    assert result["final_decision"]["research_status"] == "limited_research"
    assert result["final_decision"]["final_report"]["execution_interpretation"]


def test_unknown_risk_light_never_allows_action():
    reports = {
        "technical": AgentReport(agent="technical", display_name="技术", role="", analysis="", status="completed"),
        "fundamental": AgentReport(agent="fundamental", display_name="基本面", role="", analysis="", status="completed"),
        "risk_management": AgentReport(agent="risk_management", display_name="风险", role="", analysis="", status="completed", risk_level="unknown"),
    }
    result = ResearchRiskGate().evaluate(reports, set(reports))
    assert result.level == "yellow"
    assert result.action_allowed is False


def test_unconfirmed_execution_is_conservatively_limited_without_debate():
    graph = StockResearchGraph(model="test", client_factory=FakeResearchClient)
    result = graph.run(
        stock_info={"symbol": "600519", "name": "贵州茅台", "current_price": 100.0},
        stock_data=None,
        indicators={"price": 100, "ma20": 95, "ma60": 90, "bb_upper": 110, "bb_lower": 88},
        financial_data=None,
        quarterly_data=None,
        fund_flow_data={"data_success": False},
        sentiment_data=None,
        news_data=None,
        risk_data={"data_success": True, "data_quality": "complete", "available_dimensions": ["events"]},
        tool_results={
            "get_stock_snapshot": _tool({"stock_info": {}, "stock_data": None, "indicators": {}}, "ev_t"),
            "get_fund_flow": _tool({"data_success": False}, "ev_f"),
            "get_risk_data": _tool({"data_success": True, "data_quality": "complete"}, "ev_r"),
        },
        enabled_analysts={"technical": True, "fundamental": False, "fund_flow": True, "risk": True, "sentiment": False, "news": False},
        period="1y",
    )
    discussion = result["discussion_result"]
    assert discussion["challenges"] == []
    assert discussion["decision_state"]["execution"]["status"] in {"not_confirmed", "partial", "uncertain"}
    assert discussion["research_governance"]["risk_gate"]["level"] in {"green", "yellow"}
    assert discussion["research_governance"]["risk_gate"]["action_allowed"] is False
    assert result["final_decision"]["research_status"] == "limited_research"


def test_specialist_runtime_collects_only_its_authorized_required_tools():
    calls = []

    class Tool:
        def __init__(self, name, data, evidence_id):
            self.name, self.data, self.evidence_id = name, data, evidence_id

        def execute(self, *_args):
            calls.append(self.name)
            return ToolResult(
                success=True, data=self.data, source=self.name, quality="available",
                evidence=[Evidence(source=self.name, evidence_id=self.evidence_id)],
            )

    registry = ToolRegistry()
    registry.register("get_financial_data", Tool("get_financial_data", {"financial_ratios": {}}, "ev_fin"), allowed_agents={"fundamental"})
    registry.register("get_quarterly_reports", Tool("get_quarterly_reports", {"data_success": False}, "ev_quarter"), allowed_agents={"fundamental"})

    class Client:
        def call_api(self, _messages, **_kwargs):
            return json.dumps({"action": "finalize", "report": {
                "analysis": "财务数据已核对。", "position": "neutral", "confidence": 0.7,
                "claims": [{"statement": "当前财务口径可用", "evidence_ids": ["ev_fin"], "confidence": 0.7, "kind": "fact"}],
                "risks": [], "missing_data": []}}, ensure_ascii=False)

    report = SpecialistAgentRuntime(PROFILES["fundamental"], client=Client(), tool_registry=registry).run({
        "symbol": "600519", "period": "1y", "stock_info": {"symbol": "600519", "name": "贵州茅台"},
        "stock_data": None, "indicators": {}, "financial_data": None, "quarterly_data": None,
        "tool_results": {}, "evidence_ids_by_agent": {"fundamental": []},
    })
    assert calls == ["get_financial_data", "get_quarterly_reports"]
    # 工具调用权限已验证；空财报内容不能再被软门禁误标为完整研究。
    assert report.status == "insufficient_data"
    assert report.claims[0].evidence_ids == ["ev_fin"]


def test_fundamental_capability_returns_directly_without_debate_or_risk_gate():
    graph = StockResearchGraph(model="test")
    state = {
        "research_context": {"routing": {"workflow": {"key": "fundamental_quality"}}},
        "reports": {
            "fundamental": AgentReport(
                agent="fundamental", display_name="基本面分析师", role="公司经营",
                analysis="盈利改善，但现金流仍需验证。", status="completed",
                structured_result={"fundamental_conclusion": {"status": "neutral", "summary": "经营趋势仍需验证"}},
                risks=["现金流延续性待验证"], missing_data=[], evidence_ids=["ev_fin"],
            ),
        },
    }

    assert graph._route_after_specialists(state) == "direct_answer"
    result = graph._compose_capability_answer(state)["final_decision"]
    assert result["response_type"] == "capability_answer"
    assert result["workflow_key"] == "fundamental_quality"
    assert result["rating"] == "基本面中性"
    assert "risk_gate" not in result


def test_market_sentiment_capability_returns_directly_without_debate_or_risk_gate():
    graph = StockResearchGraph(model="test")
    state = {
        "research_context": {"routing": {"workflow": {"key": "market_environment"}}},
        "reports": {
            "market_sentiment": AgentReport(
                agent="market_sentiment", display_name="市场情绪分析师", role="市场情绪",
                analysis="市场热度中性，个股活跃度暂未过热。", status="completed",
                risks=["情绪数据只用于短期辅助"], missing_data=[], evidence_ids=["ev_sentiment"],
            ),
        },
    }

    assert graph._route_after_specialists(state) == "direct_answer"
    result = graph._compose_capability_answer(state)["final_decision"]
    assert result["response_type"] == "capability_answer"
    assert result["workflow_key"] == "market_environment"
    assert result["rating"] == "情绪分析已完成"
    assert "risk_gate" not in result


def test_event_impact_capability_returns_news_directly_without_team_debate():
    graph = StockResearchGraph(model="test")
    state = {
        "research_context": {"routing": {"workflow": {"key": "event_impact"}}},
        "reports": {
            "news": AgentReport(
                agent="news", display_name="事件与预期分析师", role="事件影响",
                analysis="公告属于经营信息更新，短期影响仍需后续数据验证。", status="completed",
                risks=["事件影响可能被市场提前反映"], missing_data=[], evidence_ids=["ev_news"],
            ),
        },
    }

    assert graph._route_after_specialists(state) == "direct_answer"
    result = graph._compose_capability_answer(state)["final_decision"]
    assert result["workflow_key"] == "event_impact"
    assert result["rating"] == "事件分析已完成"
    assert "公告属于经营信息更新" in result["operation_advice"]


def test_stock_sentiment_capability_returns_fund_flow_result_only():
    graph = StockResearchGraph(model="test")
    state = {
        "research_context": {"routing": {"workflow": {"key": "stock_sentiment"}}},
        "reports": {
            "fund_flow": AgentReport(
                agent="fund_flow", display_name="资金面分析师", role="资金确认",
                analysis="连续资金流暂未形成一致方向。", status="completed", evidence_ids=["ev_flow"],
            ),
        },
    }

    result = graph._compose_capability_answer(state)["final_decision"]
    assert "连续资金流暂未形成一致方向" in result["operation_advice"]
    assert result["evidence_ids"] == ["ev_flow"]


def test_composite_capability_workflows_skip_full_research_after_specialists():
    graph = StockResearchGraph(model="test")
    for workflow_key in (
        "fundamental_quality_with_risk",
        "event_impact_with_risk",
    ):
        state = {"research_context": {"routing": {"workflow": {"key": workflow_key}}}}
        assert graph._route_after_specialists(state) == "direct_answer"


def test_compiled_fundamental_workflow_skips_team_research_nodes():
    class Tool:
        def __init__(self, data, evidence_id):
            self.data, self.evidence_id = data, evidence_id

        def execute(self, *_args):
            return ToolResult(
                success=True, data=self.data, source="test", quality="available",
                evidence=[Evidence(source="test", evidence_id=self.evidence_id)],
            )

    registry = ToolRegistry()
    registry.register("get_financial_data", Tool({"financial_ratios": {"报告期": "20260630", "净资产收益率(ROE)": "10"}}, "ev_fin"), allowed_agents={"fundamental"})
    registry.register("get_quarterly_reports", Tool({"income_statement": {"data": []}, "cash_flow": {"data": []}, "balance_sheet": {"data": []}, "financial_indicators": {"data": []}}, "ev_quarter"), allowed_agents={"fundamental"})

    class Client:
        def call_api(self, _messages, **_kwargs):
            return json.dumps({"action": "finalize", "report": {
                "analysis": "经营质量中性，仍需观察趋势。", "position": "neutral",
                "claims": [], "risks": ["趋势数据不足"], "missing_data": [],
                "structured_result": {"fundamental_conclusion": {"status": "neutral", "summary": "经营趋势仍需验证"}},
            }}, ensure_ascii=False)

    trace_titles = []
    graph = StockResearchGraph(
        model="test", tool_registry=registry, client_factory=Client,
        trace_callback=lambda _phase, _event, title, _payload, **_kwargs: trace_titles.append(title),
    )
    result = graph.run(
        stock_info={"symbol": "688836", "name": "测试公司"}, stock_data=None, indicators={},
        financial_data=None, quarterly_data=None, fund_flow_data=None, sentiment_data=None,
        news_data=None, risk_data=None, tool_results={},
        enabled_analysts={"technical": False, "fundamental": True, "fund_flow": False, "risk": False, "sentiment": False, "news": False},
        period="1y", research_context={"routing": {"workflow": {"key": "fundamental_quality"}}},
    )

    assert result["final_decision"]["response_type"] == "capability_answer"
    assert result["discussion_result"]["mode"] == "not_applicable"
    assert "关键冲突检测完成" not in trace_titles
    assert not any("Risk Gate" in title for title in trace_titles)
    assert "公司经营分析结果已生成并返回会话" in trace_titles


if __name__ == "__main__":
    test_graph_runs_specialists_then_constraint_synthesis_and_final_report()
    test_unknown_risk_light_never_allows_action()
    test_unconfirmed_execution_is_conservatively_limited_without_debate()
    test_specialist_runtime_collects_only_its_authorized_required_tools()
    test_fundamental_capability_returns_directly_without_debate_or_risk_gate()
    test_market_sentiment_capability_returns_directly_without_debate_or_risk_gate()
    test_event_impact_capability_returns_news_directly_without_team_debate()
    test_stock_sentiment_capability_returns_fund_flow_result_only()
    test_composite_capability_workflows_skip_full_research_after_specialists()
    test_compiled_fundamental_workflow_skips_team_research_nodes()
    print("✅ LangGraph 独立研究、跨维度综合、最终报告和风险闸门验证通过")
