"""最终结论编排器的本地验证：不调用模型，也不生成脱离数据的价格预测。"""

from stock_platform.domain.investment_conclusion import InvestmentConclusionComposer
from stock_platform.domain.research_models import ConsensusResult


CONSENSUS = ConsensusResult(
    rating="观察",
    position="neutral",
    confidence=0.57,
    distribution={"bullish": 0, "neutral": 4, "bearish": 1, "unknown": 1},
    risk_level="medium",
    risk_constraints=["资金确认不足"],
    evidence_ids=["ev-price"],
)
STOCK = {"symbol": "600519", "current_price": 1304.66}
INDICATORS = {"ma5": 1294.97, "ma20": 1323.43, "ma60": 1262.75, "bb_lower": 1272.66, "bb_upper": 1374.20}


def test_neutral_conclusion_is_conditional_and_complete():
    technical_result = {
        "entry_assessment": {
            "status": "not_ready", "conclusion": "趋势尚未完成确认，不生成关注区间。",
            "confirmation": "等待放量站稳关键压力位。",
            "invalidation": "跌破 1262.75 元且无法收回时重新评估风险。",
        }
    }
    decision = InvestmentConclusionComposer().compose(CONSENSUS, STOCK, INDICATORS, technical_result=technical_result)
    assert decision["rating"] == "观察"
    assert decision["execution_mode"] == "条件观察"
    assert "1374.20" in decision["target_price"]
    assert "不生成技术关注区间" in decision["entry_range"]
    assert "1262.75" in decision["stop_loss"]
    assert len(decision["action_plan"]) == 3
    assert "bullish" not in decision["rationale"]
    assert decision["evidence_ids"] == ["ev-price"]
    print("✅ 观察结论已生成条件计划、技术位和可追溯依据")


def test_eligible_technical_setup_is_labeled_as_watch_zone_not_buy_range():
    technical_result = {
        "entry_assessment": {
            "status": "eligible",
            "watch_zone": {"low": 1300.0, "high": 1308.0, "basis": "前20日高点 ± min(0.5×ATR14, 1%)"},
            "confirmation": "回踩观察带后保持在突破位上方。",
            "invalidation": "跌回前20日高点下方且无法收回时失效。",
        }
    }
    decision = InvestmentConclusionComposer().compose(CONSENSUS, STOCK, INDICATORS, technical_result=technical_result)
    assert "技术观察带：1300.00 元–1308.00 元" in decision["entry_range"]
    assert "并非自动买入区间" in decision["entry_range"]


if __name__ == "__main__":
    test_neutral_conclusion_is_conditional_and_complete()
    test_eligible_technical_setup_is_labeled_as_watch_zone_not_buy_range()
