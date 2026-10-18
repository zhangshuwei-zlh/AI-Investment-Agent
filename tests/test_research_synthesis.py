"""跨维度综合状态和最终报告约束的离线测试。"""

from __future__ import annotations

import json

from stock_platform.domain.research_models import AgentReport, Claim
from stock_platform.research.synthesis import FinalReportAnalyst, ResearchDecisionStateBuilder


def _report(agent: str, position: str, horizon: str, evidence_id: str) -> AgentReport:
    return AgentReport(
        agent=agent, display_name=agent, role=agent, analysis=f"{agent}:{position}",
        position=position, confidence=0.7, status="completed", evidence_ids=[evidence_id],
        claims=[Claim(
            claim_id=f"claim-{agent}", statement=f"{agent} conclusion", evidence_ids=[evidence_id],
            confidence=0.7, horizon=horizon,
            stance={"bullish": "support", "bearish": "oppose"}.get(position, "neutral"),
        )],
    )


def test_dimension_relationships_do_not_treat_time_horizons_as_a_debate():
    reports = {
        "fundamental": _report("fundamental", "bullish", "thesis", "ev-fundamental"),
        "news": _report("news", "neutral", "thesis", "ev-news"),
        "technical": _report("technical", "bullish", "execution", "ev-technical"),
        "fund_flow": _report("fund_flow", "bearish", "execution", "ev-flow"),
        "market_sentiment": _report("market_sentiment", "neutral", "execution", "ev-market"),
    }
    state = ResearchDecisionStateBuilder().build(reports)

    assert state["thesis"]["status"] == "supported"
    assert state["execution"]["status"] == "not_confirmed"
    assert state["overall"]["rating"] == "观察"
    assert state["overall"]["action_condition_met"] is False


def test_final_report_filters_unknown_claims_and_evidence_ids():
    reports = {
        "fundamental": _report("fundamental", "bullish", "thesis", "ev-known"),
        "technical": _report("technical", "neutral", "execution", "ev-technical"),
    }
    state = ResearchDecisionStateBuilder().build(reports)

    class Client:
        def call_api(self, _messages, **_kwargs):
            return json.dumps({
                "summary": "长期逻辑得到支持，但短期执行条件仍需确认。",
                "thesis_interpretation": "基本面提供支持。",
                "execution_interpretation": "技术和资金信息不足。",
                "dimension_findings": [{
                    "dimension": "fundamental", "finding": "基本面支持长期逻辑",
                    "claim_ids": ["claim-fundamental", "invented-claim"],
                    "evidence_ids": ["ev-known", "ev-technical", "invented-evidence"],
                }],
                "watch_conditions": [], "invalidation_conditions": [], "risks": [],
                "remaining_uncertainties": ["短期执行信息不足"],
            }, ensure_ascii=False)

    result = FinalReportAnalyst("test", client=Client()).summarize(
        reports, {"symbol": "600519"}, {}, state,
        {"level": "green", "action_allowed": False, "constraints": []},
    )
    assert result["dimension_findings"][0]["claim_ids"] == ["claim-fundamental"]
    assert result["dimension_findings"][0]["evidence_ids"] == ["ev-known"]


def test_final_report_falls_back_when_model_breaks_action_boundary():
    reports = {"fundamental": _report("fundamental", "bullish", "thesis", "ev-known")}
    state = ResearchDecisionStateBuilder().build(reports)

    class Client:
        def call_api(self, _messages, **_kwargs):
            return json.dumps({"summary": "现在可以买入并主动建仓。"}, ensure_ascii=False)

    result = FinalReportAnalyst("test", client=Client()).summarize(
        reports, {"symbol": "600519"}, {}, state,
        {"level": "yellow", "action_allowed": False, "constraints": ["只能观察"]},
    )
    assert "可以买入" not in result["summary"]
    assert result["watch_conditions"] == ["只能观察"]


def test_final_report_checks_action_boundary_in_every_explanatory_field():
    reports = {"fundamental": _report("fundamental", "bullish", "thesis", "ev-known")}
    state = ResearchDecisionStateBuilder().build(reports)

    class Client:
        def call_api(self, _messages, **_kwargs):
            return json.dumps({
                "summary": "长期逻辑得到支持，但执行条件仍需确认。",
                "watch_conditions": ["后续可以分批建仓"],
            }, ensure_ascii=False)

    result = FinalReportAnalyst("test", client=Client()).summarize(
        reports, {"symbol": "600519"}, {}, state,
        {"level": "yellow", "action_allowed": False, "constraints": ["只能观察"]},
    )
    assert result["watch_conditions"] == ["只能观察"]


if __name__ == "__main__":
    test_dimension_relationships_do_not_treat_time_horizons_as_a_debate()
    test_final_report_filters_unknown_claims_and_evidence_ids()
    test_final_report_falls_back_when_model_breaks_action_boundary()
    test_final_report_checks_action_boundary_in_every_explanatory_field()
    print("✅ 跨维度综合状态与最终报告约束验证通过")
