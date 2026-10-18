"""端到端真实验证：600547 全6分析师并发（会消耗真实API额度）

复刻 app.py run_stock_analysis 的数据获取与智能体调用路径，
但不经过 HTTP 页面层，便于观察耗时与顺序。

运行：venv/bin/python verify_e2e.py
"""
import time
import json
from pathlib import Path

SYMBOL = "600547"

t_total = time.time()

# 1. 行情与技术指标（等价于 app.py 的 get_stock_data，绕开 st.cache_data）
from stock_platform.data_sources.adapters.stock_data import StockDataFetcher
print("📈 获取行情与技术指标...")
fetcher = StockDataFetcher()
stock_info = fetcher.get_stock_info(SYMBOL)
_raw = fetcher.get_stock_data(SYMBOL, "1y")
stock_data = fetcher.calculate_technical_indicators(_raw)
indicators = fetcher.get_latest_indicators(stock_data)
print(f"   {stock_info.get('name')} 现价 {stock_info.get('current_price')} "
      f"K线 {len(stock_data) if stock_data is not None else 0} 根")

# 2. 各分析师所需的数据切片（失败不阻断，与 app.py 一致）
def safe(label, fn):
    t = time.time()
    try:
        d = fn()
        ok = bool(d and d.get('data_success')) if isinstance(d, dict) else bool(d)
        print(f"   {'✓' if ok else '✗'} {label} ({time.time()-t:.1f}s)")
        return d
    except Exception as e:
        print(f"   ✗ {label} 异常: {str(e)[:80]}")
        return None

print("📦 获取各分析师数据...")
financial_data = safe("财务数据", lambda: fetcher.get_financial_data(SYMBOL))

def _quarterly():
    from stock_platform.data_sources.adapters.quarterly_report_data import QuarterlyReportDataFetcher
    return QuarterlyReportDataFetcher().get_quarterly_reports(SYMBOL)
quarterly_data = safe("季报数据", _quarterly)

def _fund_flow():
    from stock_platform.data_sources.adapters.fund_flow_akshare import FundFlowAkshareDataFetcher
    return FundFlowAkshareDataFetcher().get_fund_flow_data(SYMBOL)
fund_flow_data = safe("资金流向", _fund_flow)

def _sentiment():
    from stock_platform.data_sources.adapters.market_sentiment_data import MarketSentimentDataFetcher
    return MarketSentimentDataFetcher().get_market_sentiment_data(SYMBOL, stock_data)
sentiment_data = safe("市场情绪", _sentiment)

def _news():
    from stock_platform.data_sources.adapters.qstock_news_data import QStockNewsDataFetcher
    return QStockNewsDataFetcher().get_stock_news(SYMBOL)
news_data = safe("新闻数据", _news)

risk_data = safe("风险数据", lambda: fetcher.get_risk_data(SYMBOL))

# 3. 并发跑6个分析师
from stock_platform.agents.stock_analysis_agents import StockAnalysisAgents
from stock_platform.infrastructure.configuration import runtime as config
import os
agents = StockAnalysisAgents(model=config.DEFAULT_MODEL_NAME)

# 逐个分析师计时：包一层壳记录起止时刻，不改 ai_agents.py。
# 有了每次调用的真实耗时，才能验证"并发后=最慢一次"这个结论。
timings = {}
_tlock = __import__('threading').Lock()

def _timed(name, fn):
    def wrapper(*a, **kw):
        t = time.time()
        try:
            return fn(*a, **kw)
        finally:
            with _tlock:
                timings[name] = time.time() - t
    return wrapper

for _m in ("technical_analyst_agent", "fundamental_analyst_agent",
           "fund_flow_analyst_agent", "risk_management_agent",
           "market_sentiment_agent", "news_analyst_agent"):
    setattr(agents, _m, _timed(_m, getattr(agents, _m)))

# 分析师结果落盘缓存：讨论/决策若因额度中断，重跑不必再付一次分析师的钱
CACHE = Path(__file__).resolve().parents[2] / "data" / "verification" / "verify_agents_cache.json"
CACHE.parent.mkdir(parents=True, exist_ok=True)
if os.path.exists(CACHE):
    print(f"\n♻️  复用已缓存的分析师结果 {CACHE}（跳过6次API调用）")
    agents_results = json.load(open(CACHE, encoding="utf-8"))
    t_analysts = 0.0
else:
    t0 = time.time()
    agents_results = agents.run_multi_agent_analysis(
        stock_info, stock_data, indicators, financial_data,
        fund_flow_data, sentiment_data, news_data, quarterly_data, risk_data,
        enabled_analysts={'technical': True, 'fundamental': True, 'fund_flow': True,
                          'risk': True, 'sentiment': True, 'news': True})
    t_analysts = time.time() - t0
    json.dump(agents_results, open(CACHE, "w", encoding="utf-8"),
              ensure_ascii=False, default=str)
    print(f"\n💾 分析师结果已缓存至 {CACHE}")

print(f"\n⏱ 分析师阶段墙钟耗时 {t_analysts:.1f}s")
if timings:
    serial = sum(timings.values())
    slowest = max(timings.values())
    print(f"   各次调用耗时: " + ", ".join(f"{k.split('_')[0]}={v:.1f}s"
                                           for k, v in timings.items()))
    print(f"   串行需 {serial:.1f}s（各次之和），最慢单次 {slowest:.1f}s")
    print(f"   实测提速 {serial / t_analysts:.2f}×（并发上限4，理论下限={slowest:.1f}s）")
print(f"   结果键序: {list(agents_results.keys())}")

for k, v in agents_results.items():
    a = v.get('analysis') or ''
    flag = "失败" if v.get('failed') else f"{len(a)}字"
    print(f"   - {v.get('agent_name')}: {flag}")

# 4. 讨论 + 决策
t0 = time.time()
discussion = agents.conduct_team_discussion(agents_results, stock_info)
t_disc = time.time() - t0
print(f"\n⏱ 团队讨论 {t_disc:.1f}s，{len(discussion)}字")

t0 = time.time()
decision = agents.make_final_decision(discussion, stock_info, indicators)
t_dec = time.time() - t0
print(f"⏱ 最终决策 {t_dec:.1f}s")
print("   " + json.dumps(decision, ensure_ascii=False)[:300])

serial_est = t_disc + t_dec
print(f"\n{'='*56}")
print(f"总耗时 {time.time()-t_total:.1f}s（分析师 {t_analysts:.1f}s + 讨论决策 {serial_est:.1f}s + 取数）")
print(f"若串行，分析师阶段约需各次调用之和；当前为最慢一次 {t_analysts:.1f}s")
print('='*56)
