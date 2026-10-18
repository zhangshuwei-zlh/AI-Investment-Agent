"""sector_strategy 域的提示词迁移基线

6 个提示词：宏观策略师 / 板块诊断师 / 资金流向 / 市场情绪（agents 层）
            首席策略官 / 预测引擎（engine 层——提示词写在 engine 里是分层破坏，
            本次迁移顺带纠正）

用法：
    venv/bin/python golden_sector_strategy.py before
    venv/bin/python golden_sector_strategy.py after
"""
from scripts.prompt_validation.prompt_migration import run

from stock_platform.agents.specialists.sector_strategy_agents import SectorStrategyAgents
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient
from stock_platform.workflows.strategy.sector_strategy_workflow import SectorStrategyEngine

MARKET = {
    "sh_index": {"close": 3200.12, "change_pct": 0.53},
    "sz_index": {"close": 10500.4, "change_pct": -0.82},
    "cyb_index": {"close": 2100.9, "change_pct": 1.24},
    "total_stocks": 5200, "up_count": 3100, "down_count": 1900,
    "up_ratio": 59.62, "limit_up": 48, "limit_down": 7,
}

def _sector(pct, turn, top, top_pct, up, down):
    return {"change_pct": pct, "turnover": turn, "top_stock": top,
            "top_stock_change": top_pct, "up_count": up, "down_count": down}

SECTORS = {
    "半导体": _sector(3.21, 4.5, "示例股A", 10.0, 60, 12),
    "银行": _sector(-1.05, 0.8, "示例股B", -3.2, 5, 35),
    "低空经济": _sector(2.10, 6.1, "示例股C", 9.9, 30, 8),
}
CONCEPTS = {
    "AI算力": _sector(4.02, 7.7, "示例股D", 20.0, 40, 5),
    "液冷": _sector(-2.20, 3.3, "示例股E", -6.0, 8, 22),
}

FUND_FLOW = {
    "update_time": "2026-08-16 15:00",
    "today": [
        {"sector": "半导体", "main_net_inflow": 128000.5, "main_net_inflow_pct": 3.2,
         "change_pct": 3.21, "super_large_net_inflow": 90000.0},
        {"sector": "银行", "main_net_inflow": -45000.25, "main_net_inflow_pct": -1.8,
         "change_pct": -1.05, "super_large_net_inflow": -30000.0},
    ],
}
NORTH = {
    "date": "2026-08-16", "north_net_inflow": 52000.5,
    "hgt_net_inflow": 30000.25, "sgt_net_inflow": 22000.25,
    "history": [{"date": "2026-08-15", "net_inflow": 41000.0}],
}
NEWS = [
    {"publish_time": "2026-08-16 09:00", "title": "央行开展MLF操作",
     "content": "为维护银行体系流动性合理充裕" + "，" * 120},
    {"publish_time": "2026-08-16 10:30", "title": "工信部发布算力行动方案"},
]

AGENTS_RESULTS = {
    "macro":     {"analysis": "宏观报告正文"},
    "sector":    {"analysis": "板块报告正文"},
    "fund":      {"analysis": "资金报告正文"},
    "sentiment": {"analysis": "情绪报告正文"},
}

_ag = SectorStrategyAgents.__new__(SectorStrategyAgents)
_ag.model = "stub"
_ag.deepseek_client = DeepSeekClient.__new__(DeepSeekClient)

_en = SectorStrategyEngine.__new__(SectorStrategyEngine)
_en.model = "stub"
_en.deepseek_client = DeepSeekClient.__new__(DeepSeekClient)

CASES = {
    "macro.full":      lambda: _ag.macro_strategist_agent(MARKET, NEWS),
    "macro.empty":     lambda: _ag.macro_strategist_agent({}, []),
    "diagnose.full":   lambda: _ag.sector_diagnostician_agent(SECTORS, CONCEPTS, MARKET),
    "diagnose.empty":  lambda: _ag.sector_diagnostician_agent({}, {}, {}),
    "fundflow.full":   lambda: _ag.fund_flow_analyst_agent(FUND_FLOW, NORTH, SECTORS),
    "fundflow.empty":  lambda: _ag.fund_flow_analyst_agent({}, {}, {}),
    "sentiment.full":  lambda: _ag.market_sentiment_decoder_agent(MARKET, SECTORS, CONCEPTS),
    "sentiment.empty": lambda: _ag.market_sentiment_decoder_agent({}, {}, {}),

    "chief":           lambda: _en._conduct_comprehensive_discussion(AGENTS_RESULTS),
    "predict.full":    lambda: _en._generate_final_predictions(
                            "综合研判正文", AGENTS_RESULTS, {"sectors": SECTORS}),
    "predict.nosector": lambda: _en._generate_final_predictions(
                            "综合研判正文", AGENTS_RESULTS, {}),
}

if __name__ == "__main__":
    raise SystemExit(run("sector_strategy", CASES))
