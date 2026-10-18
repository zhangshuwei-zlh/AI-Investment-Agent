"""longhubang 域的提示词迁移基线

5 个提示词：游资行为 / 个股潜力 / 题材追踪 / 风险控制 / 首席策略师

用法：
    venv/bin/python golden_longhubang.py before
    venv/bin/python golden_longhubang.py after
"""
from scripts.prompt_validation.prompt_migration import run

from stock_platform.agents.specialists.longhubang_agents import LonghubangAgents
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient

DATA = "（这里是格式化后的龙虎榜明细）" * 3

FULL_SUMMARY = {
    "total_records": 128,
    "total_stocks": 46,
    "total_youzi": 31,
    "total_buy_amount": 1234567890.5,
    "total_sell_amount": 987654321.25,
    "total_net_inflow": 246913569.25,
    "top_youzi": {"华鑫证券上海分公司": 88000000.0, "东方财富拉萨团结路": -12345678.9},
    "top_stocks": [
        {"name": "示例股A", "code": "600000", "net_inflow": 55000000.0},
        {"name": "示例股B", "code": "000001", "net_inflow": -8800000.0},
    ],
    "hot_concepts": {"AI算力": 12, "低空经济": 7},
}

# 空 summary：验证 top_youzi / top_stocks / hot_concepts 缺失时的分支
EMPTY_SUMMARY = {"total_records": 0, "total_stocks": 0, "total_youzi": 0}

ANALYSES = [
    {"agent_name": "游资行为分析师", "agent_role": "分析游资操作特征、意图和目标股票",
     "analysis": "游资分析正文"},
    {"agent_name": "个股潜力分析师", "agent_role": "挖掘次日大概率上涨的股票",
     "analysis": "个股分析正文"},
]

_a = LonghubangAgents.__new__(LonghubangAgents)
_a.model = "stub"
_a.deepseek_client = DeepSeekClient.__new__(DeepSeekClient)

CASES = {
    "youzi.full":      lambda: _a.youzi_behavior_analyst(DATA, FULL_SUMMARY),
    "youzi.empty":     lambda: _a.youzi_behavior_analyst(DATA, EMPTY_SUMMARY),
    "potential.full":  lambda: _a.stock_potential_analyst(DATA, FULL_SUMMARY),
    "potential.empty": lambda: _a.stock_potential_analyst(DATA, EMPTY_SUMMARY),
    "theme.full":      lambda: _a.theme_tracker_analyst(DATA, FULL_SUMMARY),
    "theme.empty":     lambda: _a.theme_tracker_analyst(DATA, EMPTY_SUMMARY),
    "risk":            lambda: _a.risk_control_specialist(DATA, FULL_SUMMARY),
    "chief":           lambda: _a.chief_strategist(ANALYSES),
}

if __name__ == "__main__":
    raise SystemExit(run("longhubang", CASES))
