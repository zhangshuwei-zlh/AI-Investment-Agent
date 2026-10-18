"""单股研究新架构的纯本地验证，不调用真实数据源或模型 API。"""

from stock_platform.application.consensus_engine import ConsensusEngine
from stock_platform.tools import ToolPermissionError, ToolRegistry
from stock_platform.workflows.stock_debate import StockDebate


class FakeClient:
    def __init__(self, payloads):
        self.payloads = payloads

    def call_api(self, messages, **_kwargs):
        agent_text = messages[0]["content"]
        for key, payload in self.payloads.items():
            if key in agent_text:
                return payload
        return "API调用失败: 未找到测试角色"


def test_tool_permission_is_enforced():
    class DummyTool:
        def execute(self, value):
            return value

    registry = ToolRegistry()
    registry.register("get_financial_data", DummyTool(), domain="fundamental", allowed_agents={"fundamental"})
    assert registry.execute("fundamental", "get_financial_data", "600519") == "600519"
    try:
        registry.execute("technical", "get_financial_data", "600519")
    except ToolPermissionError:
        pass
    else:
        raise AssertionError("跨领域 Tool 调用没有被拒绝")


def test_debate_reads_reports_and_returns_structured_challenges():
    payloads = {
        "技术分析师": '{"position":"bullish","confidence":0.8,"revised_analysis":"趋势仍偏多","claims":[],"risks":[],"challenges":[{"target_agent":"fund_flow","challenge":"资金是否持续流入","evidence_ids":["ev_price"]}]}',
        "基本面分析师": '{"position":"neutral","confidence":0.7,"revised_analysis":"估值中性","claims":[],"risks":[],"challenges":[]}',
        "资金面分析师": '{"position":"bearish","confidence":0.8,"revised_analysis":"资金偏弱","claims":[],"risks":["资金连续流出"],"challenges":[]}',
        "风险管理师": '{"position":"neutral","confidence":0.9,"revised_analysis":"存在风险","claims":[],"risks":["高风险事件"],"challenges":[]}',
    }
    results = {
        "technical": {"agent_name": "技术分析师", "analysis": "趋势向上"},
        "fundamental": {"agent_name": "基本面分析师", "analysis": "估值中性"},
        "fund_flow": {"agent_name": "资金面分析师", "analysis": "资金偏弱"},
        "risk_management": {"agent_name": "风险管理师", "analysis": "存在风险"},
    }
    debate = StockDebate("test", client=FakeClient(payloads)).run(
        results,
        {"symbol": "600519", "name": "贵州茅台"},
        [{"evidence_id": "ev_price", "source": "stock_data"}],
    )
    assert len(debate["rounds"]) == 3
    assert debate["reports"]["technical"]["revised"] is True
    assert debate["challenges"][0]["target_agent"] == "fund_flow"

    decision = ConsensusEngine().resolve(debate["consensus_input"])
    assert decision.rating == "观察"
    # 风险审查已从方向合议中拆出；旧 StockDebate 的 risk_management 文本
    # 不再有权直接写入共识风险等级，正式图由独立 Risk Reviewer 处理。
    assert decision.risk_level == "unknown"
