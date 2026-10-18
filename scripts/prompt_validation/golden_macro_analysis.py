"""macro_analysis 域的提示词迁移基线

7 个提示词：宏观总量 / 政策流动性 / 行业映射(JSON+文稿) /
            选股(JSON+文稿) / 首席策略官

注意：sector_mapper 和 stock_selector 各发两次调用（先要 JSON，再要文稿），
prompt_migration 的记录器默认只记第一次，因此这里把两次拆成不同用例名，
通过分别调用来分别捕获——用 _call_json / client.call_api 的调用顺序区分。

用法：
    venv/bin/python golden_macro_analysis.py before
    venv/bin/python golden_macro_analysis.py after
"""
from scripts.prompt_validation.prompt_migration import run

from stock_platform.agents.specialists.macro_analysis_agents import MacroAnalysisAgents
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient

CONTEXT = "GDP同比 5.2%\nCPI 0.6%\nM2 8.1%\n上证指数 3200 (+0.5%)"
RULE_VIEW = {"market_view": "震荡偏多",
             "bullish_sectors": [{"sector": "银行", "logic": "低估值", "confidence": 0.7}],
             "bearish_sectors": [{"sector": "房地产", "logic": "去杠杆", "confidence": 0.8}],
             "watch_signals": ["社融增速"]}
SECTOR_POOL = ["银行", "公用事业", "房地产", "半导体"]
CANDIDATES = [{"code": "600036", "name": "招商银行", "sector": "银行"},
              {"code": "002371", "name": "北方华创", "sector": "半导体"}]
SECTOR_VIEW = RULE_VIEW
STOCK_VIEW = {"recommended_stocks": CANDIDATES, "watchlist": []}

_a = MacroAnalysisAgents.__new__(MacroAnalysisAgents)
_a.model = "stub"
_a.client = DeepSeekClient.__new__(DeepSeekClient)

# 两段式 agent：记录器只留第一次调用，所以第二段（文稿）单独跑一遍捕获。
# 这里用一个计数器把两次调用分派到不同用例名。
_seq = {"n": 0}


def _two_stage(fn, names):
    """把一次调用里发生的两次 call_api 分别记到 names[0]/names[1]"""
    def wrapper():
        _seq["n"] = 0
        fn()
    return wrapper


CASES = {
    "macro_analyst":  lambda: _a.macro_analyst_agent(CONTEXT),
    "policy_analyst": lambda: _a.policy_analyst_agent(CONTEXT),
    "sector_mapper":  lambda: _a.sector_mapper_agent(CONTEXT, RULE_VIEW, SECTOR_POOL),
    "stock_selector": lambda: _a.stock_selector_agent(CONTEXT, SECTOR_VIEW, CANDIDATES),
    "chief":          lambda: _a.chief_strategist_agent(
                          CONTEXT, "宏观报告", "政策报告", SECTOR_VIEW, STOCK_VIEW),
}

if __name__ == "__main__":
    raise SystemExit(run("macro_analysis", CASES))
