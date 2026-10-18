"""macro_cycle + main_force 两个域的提示词迁移基线

macro_cycle：康波长波 / 美林时钟 / 中国政策 / 首席宏观策略师
main_force ：资金面整体 / 行业整体 / 基本面整体 / 精选个股

用法：
    venv/bin/python golden_macro_mainforce.py before
    venv/bin/python golden_macro_mainforce.py after
"""
import pandas as pd

from scripts.prompt_validation.prompt_migration import run

from stock_platform.agents.specialists.macro_cycle_agents import MacroCycleAgents
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient
from stock_platform.workflows.selection.main_force_analysis import MainForceAnalyzer

MACRO_TEXT = "（这里是格式化后的宏观数据）\nGDP同比: 5.2%\nCPI: 0.6%"

DF = pd.DataFrame([
    {"代码": "600000", "名称": "示例股A", "主力净流入": 1.2e8, "行业": "银行"},
    {"代码": "000001", "名称": "示例股B", "主力净流入": 8.0e7, "行业": "半导体"},
])
SUMMARY = "共2只股票，合计主力净流入2.0亿元"

_mc = MacroCycleAgents.__new__(MacroCycleAgents)
_mc.model = "stub"
_mc.deepseek_client = DeepSeekClient.__new__(DeepSeekClient)

_mf = MainForceAnalyzer.__new__(MainForceAnalyzer)
_mf.model = "stub"
_mf.deepseek_client = DeepSeekClient.__new__(DeepSeekClient)

CASES = {
    "kondratieff": lambda: _mc.kondratieff_wave_agent(MACRO_TEXT),
    "merrill":     lambda: _mc.merrill_lynch_clock_agent(MACRO_TEXT),
    "policy":      lambda: _mc.china_policy_agent(MACRO_TEXT),
    "chief_macro": lambda: _mc.chief_macro_strategist_agent(
                        "康波报告正文", "美林报告正文", "政策报告正文", MACRO_TEXT),

    "mf.fund":        lambda: _mf._fund_flow_overall_analysis(DF, SUMMARY),
    "mf.industry":    lambda: _mf._industry_overall_analysis(DF, SUMMARY),
    "mf.fundamental": lambda: _mf._fundamental_overall_analysis(DF, SUMMARY),
    "mf.select":      lambda: _mf._select_best_stocks(
                            DF, "资金分析正文", "行业分析正文", "基本面分析正文", 5),
}

if __name__ == "__main__":
    raise SystemExit(run("macro_mainforce", CASES))
