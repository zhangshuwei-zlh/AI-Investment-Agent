"""A 股市场环境任务不应依赖个股代码或个股快照。"""

from stock_platform.application.stock_analysis_service import StockAnalysisService
from stock_platform.domain.models import Evidence, ToolResult


class FakeRepository:
    def __init__(self):
        self.saved = None

    def save_analysis(self, **kwargs):
        self.saved = kwargs
        return 901


class ForbiddenStockSnapshot:
    def execute(self, *_args, **_kwargs):
        raise AssertionError("市场环境任务不得调用个股快照")


class FakeMarketSentimentTool:
    def execute(self, *_args, **_kwargs):
        raise AssertionError("市场环境任务不得伪造个股代码")

    def execute_market(self):
        return ToolResult(
            success=True,
            source="test_market_environment",
            quality="complete",
            data={
                "scope": "cn_a_share_market",
                "market_index": {"up_count": 3200, "down_count": 1500},
                "limit_up_down": {"limit_up_count": 80, "limit_down_count": 5},
                "data_success": True,
                "data_quality": "complete",
            },
            evidence=[Evidence(source="test_market_environment", evidence_id="ev_market")],
        )


class FakeWorkflow:
    def __init__(self):
        self.kwargs = None

    def bind_tool_registry(self, _registry):
        return None

    def run(self, **kwargs):
        self.kwargs = kwargs
        return {
            "agents_results": {"market_sentiment": {"analysis": "A 股市场情绪偏多。"}},
            "discussion_result": {"mode": "not_applicable"},
            "final_decision": {
                "response_type": "capability_answer",
                "workflow_key": "market_environment",
                "operation_advice": "A 股市场情绪偏多。",
            },
            "tool_results": kwargs["tool_results"],
        }


def test_market_environment_skips_stock_snapshot_and_persists_market_subject():
    repository = FakeRepository()
    workflow = FakeWorkflow()
    service = StockAnalysisService(
        repository=repository,
        snapshot_tool=ForbiddenStockSnapshot(),
        sentiment_tool=FakeMarketSentimentTool(),
        workflow=workflow,
    )

    result = service.analyze(
        symbol="CN_A_SHARE_MARKET",
        period="1y",
        research_context={"routing": {"workflow": {"key": "market_environment"}}},
        enabled_analysts_config={
            "technical": False, "fundamental": False, "fund_flow": False,
            "sentiment": True, "news": False, "risk": False,
        },
        selected_model="test",
    )

    assert result["success"] is True
    assert result["analysis_record_id"] == 901
    assert workflow.kwargs["stock_info"]["asset_type"] == "market"
    assert workflow.kwargs["stock_data"] is None
    assert workflow.kwargs["tool_results"]["get_market_sentiment"]["data"]["scope"] == "cn_a_share_market"
    assert repository.saved["symbol"] == "CN_A_SHARE_MARKET"
    assert repository.saved["stock_name"] == "A 股市场"


if __name__ == "__main__":
    test_market_environment_skips_stock_snapshot_and_persists_market_subject()
    print("✅ A 股市场环境 Workflow 验证通过")
