"""抓取重构前的提示词黄金样本

把 8 个提示词在「有数据 / 无数据」两种分支下渲染出的完整 messages 落盘。
重构成模板后再跑一次，逐字节 diff，确保提示词内容零漂移。

数据格式化函数被替换成哨兵字符串——本次重构改的是模板拼装，
不是数据格式化，把后者隔离掉才能看清真正的差异。

用法：
    venv/bin/python capture_golden_prompts.py before   # 重构前
    venv/bin/python capture_golden_prompts.py after    # 重构后（自动 diff）
"""
import json
import sys
import difflib
from pathlib import Path

SENTINEL = "<<FORMATTED_DATA>>"
OUT_DIR = Path("/tmp/prompt_golden")
OUT_DIR.mkdir(exist_ok=True)


def _patch_formatters():
    """把所有 format_*_for_ai 换成哨兵，隔离数据格式化的影响"""
    from stock_platform.data_sources.adapters import (
        fund_flow_akshare,
        market_sentiment_data,
        qstock_news_data,
        quarterly_report_data,
        risk_data_fetcher,
    )
    quarterly_report_data.QuarterlyReportDataFetcher.format_quarterly_reports_for_ai = \
        lambda self, d: SENTINEL
    fund_flow_akshare.FundFlowAkshareDataFetcher.format_fund_flow_for_ai = \
        lambda self, d: SENTINEL
    risk_data_fetcher.RiskDataFetcher.format_risk_data_for_ai = \
        lambda self, d: SENTINEL
    market_sentiment_data.MarketSentimentDataFetcher.format_sentiment_data_for_ai = \
        lambda self, d: SENTINEL
    qstock_news_data.QStockNewsDataFetcher.format_news_for_ai = \
        lambda self, d: SENTINEL


STOCK_INFO = {
    "symbol": "600547", "name": "山东黄金", "current_price": 29.34,
    "change_percent": 1.23, "market_cap": "1300亿", "sector": "有色金属",
    "industry": "黄金", "pe_ratio": 35.2, "pb_ratio": 3.1, "ps_ratio": 5.4,
    "beta": 0.85, "52_week_high": 33.5, "52_week_low": 21.0,
    "dividend_yield": "0.5%",
}
INDICATORS = {
    "price": 29.34, "ma5": 29.0, "ma10": 28.6, "ma20": 28.1, "ma60": 27.2,
    "rsi": 58.3, "macd": 0.21, "macd_signal": 0.18,
    "bb_upper": 30.28, "bb_lower": 27.0, "k_value": 62.1, "d_value": 55.4,
    "volume_ratio": 1.15,
}
FINANCIAL = {"financial_ratios": {"报告期": "2026Q2", "净资产收益率ROE": "12.3%",
                                  "资产负债率": "45%", "EPS": "0.82"}}
HAS = {"data_success": True}


def capture():
    _patch_formatters()
    from stock_platform.agents.stock_analysis_agents import StockAnalysisAgents
    from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient

    captured = {}

    def fake_call_api(self, messages, model=None, temperature=0.7, max_tokens=2000):
        captured.setdefault(_current[0], {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        })
        return "桩响应"

    DeepSeekClient.call_api = fake_call_api
    _current = [None]

    client = DeepSeekClient.__new__(DeepSeekClient)
    client.model = "stub"
    agents = StockAnalysisAgents.__new__(StockAnalysisAgents)
    agents.model = "stub"
    agents.deepseek_client = client

    # (样本名, 调用)
    cases = [
        ("technical",
         lambda: client.technical_analysis(STOCK_INFO, None, INDICATORS)),

        ("fundamental.no_data",
         lambda: client.fundamental_analysis(STOCK_INFO, None, None)),
        ("fundamental.with_data",
         lambda: client.fundamental_analysis(STOCK_INFO, FINANCIAL, HAS)),

        ("fund_flow.no_data",
         lambda: client.fund_flow_analysis(STOCK_INFO, INDICATORS, None)),
        ("fund_flow.with_data",
         lambda: client.fund_flow_analysis(STOCK_INFO, INDICATORS, HAS)),

        ("risk.no_data",
         lambda: agents.risk_management_agent(STOCK_INFO, INDICATORS, None)),
        ("risk.with_data",
         lambda: agents.risk_management_agent(STOCK_INFO, INDICATORS, HAS)),

        ("sentiment.no_data",
         lambda: agents.market_sentiment_agent(STOCK_INFO, None)),
        ("sentiment.with_data",
         lambda: agents.market_sentiment_agent(STOCK_INFO, HAS)),

        ("news.no_data",
         lambda: agents.news_analyst_agent(STOCK_INFO, None)),
        ("news.with_data",
         lambda: agents.news_analyst_agent(
             STOCK_INFO, {"data_success": True, "source": "东方财富",
                          "news_data": {"count": 12}})),

        ("discussion.all_ok",
         lambda: agents.conduct_team_discussion(_results(), STOCK_INFO)),
        ("discussion.some_absent",
         lambda: agents.conduct_team_discussion(_results(fail={"news"}), STOCK_INFO)),

        ("decision",
         lambda: client.final_decision("讨论内容占位", STOCK_INFO, INDICATORS)),
    ]

    for name, fn in cases:
        _current[0] = name
        try:
            fn()
        except Exception as e:
            captured[name] = {"error": f"{type(e).__name__}: {e}"}
    return captured


def _results(fail=frozenset()):
    from stock_platform.agents.stock_analysis_agents import StockAnalysisAgents
    out = {}
    for key, _sw, _d, disp in StockAnalysisAgents.ANALYST_ORDER:
        r = {"agent_name": disp, "analysis": f"{disp}的报告正文"}
        if key in fail:
            r.update(failed=True, error="模拟失败", analysis="⚠️ 未完成")
        out[key] = r
    return out


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "before"
    data = capture()
    path = OUT_DIR / f"{mode}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已抓取 {len(data)} 个样本 → {path}")
    for k, v in data.items():
        if "error" in v:
            print(f"  ⚠️ {k}: {v['error']}")
        else:
            n = sum(len(m["content"]) for m in v["messages"])
            print(f"  {k:<26} {n:>6} 字符  max_tokens={v['max_tokens']} temp={v['temperature']}")

    if mode == "after":
        before = json.loads((OUT_DIR / "before.json").read_text(encoding="utf-8"))
        _diff(before, data)


def _diff(before, after):
    print("\n" + "=" * 60)
    bad = 0
    for key in before:
        b, a = before.get(key, {}), after.get(key, {})
        if b == a:
            continue
        bad += 1
        print(f"\n❌ {key} 有差异:")
        bt = "\n".join(m["content"] for m in b.get("messages", []))
        at = "\n".join(m["content"] for m in a.get("messages", []))
        if b.get("max_tokens") != a.get("max_tokens") or b.get("temperature") != a.get("temperature"):
            print(f"   参数: max_tokens {b.get('max_tokens')}→{a.get('max_tokens')}, "
                  f"temperature {b.get('temperature')}→{a.get('temperature')}")
        for line in list(difflib.unified_diff(
                bt.splitlines(), at.splitlines(),
                fromfile="before", tofile="after", lineterm="", n=1))[:40]:
            print("   " + line)
    print("\n" + "=" * 60)
    print("✅ 全部 %d 个样本逐字节一致" % len(before) if not bad
          else f"⚠️ {bad}/{len(before)} 个样本存在差异（见上）")


if __name__ == "__main__":
    main()
