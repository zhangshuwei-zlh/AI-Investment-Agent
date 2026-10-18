"""软门禁：有限数据可做范围内观察，但不能伪装为完整研究。"""

from stock_platform.research.data_capability import DataCapabilityEvaluator
from stock_platform.research.coverage import assess_research_coverage
from stock_platform.research.agent_runtime import SpecialistAgentRuntime
from stock_platform.research.contracts import QualityGateResult
from stock_platform.research.profiles import PROFILES
from stock_platform.domain.research_models import AgentReport


def _tool(data):
    return {"success": True, "data": data, "quality": "available"}


def test_thirteen_days_of_fund_flow_is_snapshot_not_failure():
    context = {
        "fund_flow_data": {
            "data_success": True,
            "fund_flow_data": {"data": [{"日期": f"2026-09-{index + 1:02d}"} for index in range(13)]},
        },
        "tool_results": {"get_fund_flow": _tool({"ok": True})},
    }
    result = DataCapabilityEvaluator().evaluate("fund_flow", context)
    assert result.level == "snapshot"
    assert result.confidence_multiplier == 0.55
    assert "当日及已有交易日的资金表现" in result.allowed_scope
    assert "近20日持续资金趋势" in result.restricted_scope


def test_short_history_is_snapshot_but_not_hard_blocked_for_technical():
    context = {
        "stock_data": [{"Close": 100.0}] * 13,
        "indicators": {"price": 100.0},
        "tool_results": {"get_stock_snapshot": _tool({"ok": True})},
    }
    result = DataCapabilityEvaluator().evaluate("technical", context)
    assert result.level == "snapshot"
    assert not result.is_hard_blocked
    assert "中长期趋势" in result.restricted_scope


def test_market_environment_with_partial_indicators_is_limited_but_usable():
    context = {
        "sentiment_data": {
            "available_dimensions": ["arbr_data", "limit_up_down", "fear_greed_index"],
        },
        "tool_results": {"get_market_sentiment": _tool({"ok": True})},
    }
    result = DataCapabilityEvaluator().evaluate("market_sentiment", context)
    assert result.level == "limited"
    assert not result.is_hard_blocked
    assert result.allowed_scope == ["已覆盖维度的市场情绪观察"]


def test_limited_market_environment_does_not_block_core_research_coverage():
    reports = {
        key: AgentReport(agent=key, display_name=key, role="", analysis="ok", status="completed", data_capability={"level": "full"})
        for key in ("technical", "fundamental", "news")
    }
    reports["market_sentiment"] = AgentReport(
        agent="market_sentiment", display_name="大盘环境", role="", analysis="有限观察", status="completed",
        data_capability={"level": "limited", "reasons": ["市场情绪仅覆盖3项维度"]},
    )
    coverage = assess_research_coverage(
        reports, set(reports), {"get_risk_data": {"success": True, "data": {"data_success": True}}},
    )
    assert coverage.status == "complete"
    assert "market_sentiment" in coverage.completed_roles
    assert "market_sentiment" not in coverage.limited_roles


def test_missing_auxiliary_fund_flow_does_not_block_core_research_coverage():
    reports = {
        key: AgentReport(agent=key, display_name=key, role="", analysis="ok", status="completed", data_capability={"level": "full"})
        for key in ("technical", "fundamental", "news")
    }
    reports["fund_flow"] = AgentReport(
        agent="fund_flow", display_name="资金流向", role="", analysis="无数据", status="insufficient_data",
        data_capability={"level": "unavailable"},
    )
    coverage = assess_research_coverage(
        reports, set(reports), {"get_risk_data": {"success": True, "data": {"data_success": True}}},
    )
    assert coverage.status == "complete"
    assert coverage.completeness == 1.0


def test_auxiliary_observation_is_preserved_when_model_marks_partial_data_insufficient():
    for profile_key, capability_level, reason in (
        ("market_sentiment", "limited", "未取得融资融券数据"),
        ("fund_flow", "snapshot", "未取得20日资金流明细"),
    ):
        runtime = SpecialistAgentRuntime(PROFILES[profile_key], client=object())
        runtime.subject = "600519"
        quality = QualityGateResult(
            passed=True,
            status=capability_level,
            capability={"level": capability_level, "confidence_multiplier": 0.65},
        )
        report = runtime._report_from_payload({
            "action": "insufficient_data",
            "reason": reason,
            "report": {
                "analysis": "已取得指标显示短线环境中性。",
                "position": "neutral",
                "claims": [],
                "missing_data": [],
            },
        }, ["ev_auxiliary"], quality, [])
        assert report.status == "completed"
        assert report.data_quality == capability_level
        assert reason in report.missing_data


def test_coverage_uses_data_capability_not_only_finished_agent_count():
    reports = {
        "technical": AgentReport(
            agent="technical", display_name="技术", role="", analysis="ok", status="completed",
            data_capability={"level": "snapshot", "reasons": ["仅13个交易日"]},
        ),
        "fundamental": AgentReport(
            agent="fundamental", display_name="基本面", role="", analysis="ok", status="completed",
            data_capability={"level": "full"},
        ),
        "news": AgentReport(
            agent="news", display_name="新闻", role="", analysis="ok", status="completed",
            data_capability={"level": "full"},
        ),
    }
    coverage = assess_research_coverage(reports, set(reports), {"get_risk_data": {"success": True, "data": {"data_success": True}}})
    assert coverage.status == "limited"
    assert coverage.completeness == 0.8
    assert "technical" in coverage.limited_roles


if __name__ == "__main__":
    test_thirteen_days_of_fund_flow_is_snapshot_not_failure()
    test_short_history_is_snapshot_but_not_hard_blocked_for_technical()
    test_market_environment_with_partial_indicators_is_limited_but_usable()
    test_limited_market_environment_does_not_block_core_research_coverage()
    test_missing_auxiliary_fund_flow_does_not_block_core_research_coverage()
    test_auxiliary_observation_is_preserved_when_model_marks_partial_data_insufficient()
    test_coverage_uses_data_capability_not_only_finished_agent_count()
    print("✅ 软门禁数据能力分级验证通过")
