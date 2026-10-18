"""五项研究 + 独立风险审查的领域规则验证。"""

from stock_platform.domain.research_consensus import ConsensusEngine
from stock_platform.domain.research_models import AgentReport
from stock_platform.research.coverage import assess_research_coverage
from stock_platform.research.graph import StockResearchGraph
from stock_platform.research.risk_gate import ResearchRiskGate
from stock_platform.research.risk_review import RiskReviewAgent


def _report(key: str, *, status: str = "completed", position: str = "neutral") -> AgentReport:
    return AgentReport(agent=key, display_name=key, role="", analysis="ok", status=status, position=position, confidence=0.7)


def test_unavailable_special_risk_evidence_is_transparent_but_not_blocking():
    reports = {
        "technical": _report("technical"),
        "fundamental": _report("fundamental"),
        "news": _report("news"),
    }
    coverage = assess_research_coverage(
        reports,
        set(reports),
        {"get_risk_data": {"success": True, "data": {"data_success": False}}},
    )
    assert coverage.status == "complete"
    assert coverage.source_status["special_risk"] == "unavailable"
    gate = ResearchRiskGate().evaluate(reports, set(reports), coverage.to_dict())
    assert gate.level == "green"
    assert gate.action_allowed is True


def test_risk_reviewer_cannot_veto_for_unavailable_special_risk_source():
    class ConservativeReviewerClient:
        def call_api(self, *_args, **_kwargs):
            return '''{"risk_level":"yellow","action_allowed":false,"reasons":["专项风险未覆盖"],"constraints":["先补数据"],"evidence_ids":["ev-tech"]}'''

    reports = {"technical": _report("technical")}
    reports["technical"].evidence_ids = ["ev-tech"]
    review = RiskReviewAgent("test", client=ConservativeReviewerClient()).review(
        reports,
        {"symbol": "600519", "name": "贵州茅台"},
        risk_evidence={"success": False, "data": {"risk_verification_status": "unavailable"}},
        coverage={"status": "complete"},
    )
    assert review is not None
    assert review.level == "green"
    assert review.action_allowed is True
    assert review.reasons == []


def test_risk_direction_never_enters_research_consensus():
    result = ConsensusEngine().resolve({
        "technical": _report("technical", position="bullish").to_dict(),
        "fundamental": _report("fundamental", position="bullish").to_dict(),
        "risk_management": _report("risk_management", position="bearish").to_dict(),
    })
    assert result.distribution["bullish"] == 2
    assert result.distribution["bearish"] == 0


def test_limited_research_keeps_conditions_but_removes_price_commitment():
    decision = {"confidence_level": 7.4, "target_price": "1400 元", "action_plan": []}
    StockResearchGraph._limit_decision(
        decision,
        {"reasons": ["专用风险事实尚未完成可核验确认"]},
        blocked=False,
    )
    assert decision["confidence_level"] is None
    assert decision["research_confidence"] == 7.4
    assert "仅作技术观察" in decision["target_price"]
    assert decision["position_size"] == "暂不形成新增仓位建议"


if __name__ == "__main__":
    test_unavailable_special_risk_evidence_is_transparent_but_not_blocking()
    test_risk_reviewer_cannot_veto_for_unavailable_special_risk_source()
    test_risk_direction_never_enters_research_consensus()
    test_limited_research_keeps_conditions_but_removes_price_commitment()
    print("✅ 五项研究、风险审查与受限研究规则验证通过")
