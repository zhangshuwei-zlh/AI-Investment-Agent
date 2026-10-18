"""news_flow 域的提示词迁移基线

5 个提示词：板块影响 / 股票推荐 / 风险评估 / 投资建议 / 板块深度分析

用法：
    venv/bin/python golden_news_flow.py before   # 改造前
    venv/bin/python golden_news_flow.py after    # 改造后比对
"""
from scripts.prompt_validation.prompt_migration import run

from stock_platform.agents.specialists.news_flow_agents import NewsFlowAgents

# ── 假数据 ────────────────────────────────────────────────────────────
# related_concepts 在原实现里经过 set() 去重，顺序随进程变化。
# 这里各板块只给同一个概念，让去重结果唯一，比对才有意义。
HOT_TOPICS = [
    {"topic": "AI算力需求爆发", "heat": 9800, "cross_platform": 5},
    {"topic": "低空经济试点扩容", "heat": 7200, "cross_platform": 3},
]
STOCK_NEWS = [
    {"platform_name": "东方财富", "title": "多家算力厂商上调全年指引"},
    {"platform_name": "同花顺", "title": "低空经济配套政策落地"},
]
FLOW_DATA = {"total_score": 720, "level": "高热", "social_score": 380, "finance_score": 340}
SENTIMENT_DATA = {"sentiment_index": 78, "sentiment_class": "乐观", "flow_stage": "发酵期"}

HOT_SECTORS = [
    {"name": "AI算力", "impact": "利好", "confidence": 88,
     "reason": "订单能见度提升", "leader_characteristics": "高市占率+产能弹性",
     "related_concepts": ["算力租赁"]},
    {"name": "低空经济", "impact": "利好", "confidence": 72,
     "reason": "政策落地", "leader_characteristics": "整机总装",
     "related_concepts": ["算力租赁"]},
]

SECTOR_ANALYSIS = {
    "benefited_sectors": HOT_SECTORS,
    "opportunity_assessment": "题材轮动加速，关注龙头补涨",
}
STOCK_RECOMMEND = {
    "recommended_stocks": [
        {"code": "600000", "name": "示例股A"},
        {"code": "000001", "name": "示例股B"},
    ]
}
RISK_ASSESS = {
    "risk_level": "中等", "risk_score": 62,
    "risk_factors": ["情绪过热", "获利盘兑现", "题材分歧"],
}
RELATED_NEWS = [
    {"platform_name": "证券时报", "title": "AI算力订单排至下半年"},
]

_a = NewsFlowAgents.__new__(NewsFlowAgents)      # 跳过 __init__，避免真建客户端
_a.model = "stub"
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient
_a.deepseek_client = DeepSeekClient.__new__(DeepSeekClient)

CASES = {
    "sector_impact.no_flow":
        lambda: _a.sector_impact_agent(HOT_TOPICS, STOCK_NEWS, None),
    "sector_impact.with_flow":
        lambda: _a.sector_impact_agent(HOT_TOPICS, STOCK_NEWS, FLOW_DATA),

    "stock_recommend":
        lambda: _a.stock_recommend_agent(HOT_SECTORS, "发酵期", "乐观"),
    "stock_recommend.no_concepts":
        lambda: _a.stock_recommend_agent(
            [{"name": "空概念板块", "impact": "利好", "confidence": 50,
              "reason": "无", "leader_characteristics": "无"}], "退潮期", "谨慎"),

    "risk_assess":
        lambda: _a.risk_assess_agent("发酵期", SENTIMENT_DATA, 1.8, "社交驱动"),

    "investment_advisor":
        lambda: _a.investment_advisor_agent(
            SECTOR_ANALYSIS, STOCK_RECOMMEND, RISK_ASSESS, FLOW_DATA, SENTIMENT_DATA),

    "sector_deep":
        lambda: _a.analyze_sector_deep("AI算力", RELATED_NEWS, HOT_TOPICS),
}

if __name__ == "__main__":
    raise SystemExit(run("news_flow", CASES))
