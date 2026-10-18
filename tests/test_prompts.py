"""提示词的常驻测试（不消耗API额度）

改造前，提示词写错一个变量名要跑完整条链路、烧掉真实额度才发现。
现在这个测试遍历 prompts/ 下全部 .toml，在本地把每个提示词的
每个分支都渲染一遍。

新增提示词后若没在 FIXTURES 里登记，test_every_prompt_has_fixture
会失败——这是故意的：没有渲染样例的提示词等于没被测过。

运行：venv/bin/python test_prompts.py
"""
import re
import sys

import prompts

STOCK = {
    "symbol": "600547", "name": "山东黄金", "current_price": 29.34,
    "change_percent": 1.23, "market_cap": "1300亿", "sector": "有色金属",
    "industry": "黄金", "pe_ratio": 35.2, "pb_ratio": 3.1, "ps_ratio": 5.4,
    "beta": 0.85, "52_week_high": 33.5, "52_week_low": 21.0,
    "dividend_yield": "0.5%",
}
IND = {
    "price": 29.34, "ma5": 29.0, "ma10": 28.6, "ma20": 28.1, "ma60": 27.2,
    "rsi": 58.3, "macd": 0.21, "macd_signal": 0.18,
    "bb_upper": 30.28, "bb_lower": 27.0, "k_value": 62.1, "d_value": 55.4,
    "volume_ratio": 1.15,
}
TECHNICAL_META = {
    "as_of": "2026-09-01", "timeframe": "daily", "lookback": "近一年日线（最多240个交易日）",
    "data_quality": "ready", "quality_notes": ["成交量相对20日均量，不是盘中量比"],
}
TECHNICAL_GUARDRAILS = {"allowed_statuses": ["strong", "constructive", "neutral", "weak"], "hard_risk_flags": []}
TECHNICAL_STRUCTURE = {
    "current_price": 29.34, "recent_swing_high": 30.2, "recent_swing_low": 27.8,
    "high_20d": 30.5, "low_20d": 27.5, "high_60d": 31.0, "low_60d": 26.8,
    "structure_flag": "range", "breakout_flag": "仍在20日区间内", "support_zone": 27.8, "resistance_zone": 30.2,
}
TECHNICAL_TREND = {"ma5": 29.0, "ma10": 28.6, "ma20": 28.1, "ma60": 27.2, "ma20_slope": "向上", "ma60_slope": "向上", "trend_flag": "偏强"}
TECHNICAL_VOLUME = {"current_volume": 120, "avg_volume_20d": 100, "volume_vs_avg_20d": 1.2, "volume_state": "成交活跃", "price_volume_state": "上涨且成交活跃"}
TECHNICAL_MOMENTUM = {"rsi": 58.3, "rsi_state": "中性", "macd": 0.21, "macd_signal": 0.18, "macd_histogram": 0.03, "macd_histogram_change": 0.01, "k_value": 62.1, "d_value": 55.4, "j_value": 75.5, "divergence": "未计算", "signal": "动能增强"}
TECHNICAL_VOLATILITY = {"atr14": 0.8, "atr_percent": 2.7, "bb_upper": 30.28, "bb_middle": 28.1, "bb_lower": 27.0, "bb_width_state": "波动稳定"}
TECHNICAL_ENTRY_POLICY = {"status": "eligible", "setup_type": "breakout_confirmation", "conclusion": "已满足放量突破确认规则。", "rules_met": ["向上突破20日区间", "趋势偏强", "成交量达到20日均量1.2倍"], "rules_unmet": [], "watch_zone": {"low": 30.0, "high": 30.3, "basis": "前20日高点 ± min(0.5×ATR14, 1%)"}, "confirmation": "回踩观察带后保持突破位上方。", "invalidation": "跌回前20日高点下方且无法收回时失效。"}
TECHNICAL_CONTEXT = dict(stock=STOCK, meta=TECHNICAL_META, guardrails=TECHNICAL_GUARDRAILS, structure=TECHNICAL_STRUCTURE, trend=TECHNICAL_TREND, volume=TECHNICAL_VOLUME, momentum=TECHNICAL_MOMENTUM, volatility=TECHNICAL_VOLATILITY, entry_policy=TECHNICAL_ENTRY_POLICY, technical_series=[])
RATIOS = {"报告期": "2026Q2", "净资产收益率ROE": "12.3%", "资产负债率": "45%", "EPS": "0.82"}
DATA = "（此处是格式化后的数据）"
FUNDAMENTAL_META = {
    "as_of": "2026-09-01", "latest_report_period": "2026Q2",
    "financial_source": "AkShare 财务摘要", "quarterly_source": "AkShare 调用新浪财务季度报表",
    "currency_unit": "保留数据源原始单位，未跨来源换算", "data_quality": "ready",
    "quality_notes": ["利润表按累计口径还原为单季"],
}
FUNDAMENTAL_GUARDRAILS = {
    "allowed_statuses": ["support", "neutral", "oppose"], "hard_risk_flags": [],
    "watch_conditions": ["下一期经营现金流对净利润的覆盖是否改善"],
}
FUNDAMENTAL_PROFITABILITY = {
    "roe": {"value": 12.3, "change": 0.5, "period": "2026Q2"},
    "roa": {"value": 6.2, "change": 0.1, "period": "2026Q2"},
    "gross_margin": {"value": 45.0, "change": 0.2, "period": "2026Q2"},
    "net_margin": {"value": 22.0, "change": 0.1, "period": "2026Q2"},
    "signal": "已取得部分盈利能力指标",
}
FUNDAMENTAL_EARNINGS = {
    "quarterly_series": [{"period": "2026Q2", "revenue": 100, "revenue_yoy": 8,
                            "revenue_qoq": 2, "net_profit": 20, "net_profit_yoy": 10,
                            "net_profit_qoq": 3}],
    "revenue_trend_4q": "数据不足", "profit_trend_4q": "数据不足",
    "anomaly_flags": [], "signal": "正向：营收与利润同比均为正",
}
FUNDAMENTAL_CASHFLOW = {
    "operating_cashflow": 18, "operating_cashflow_yoy": 4, "cfo_to_net_profit": 0.9,
    "profit_cash_match": "经营现金流未完全覆盖当期净利润", "signal": "需观察：经营现金流未完全覆盖利润",
}
FUNDAMENTAL_BALANCE = {
    "debt_to_asset": 45, "debt_to_asset_change": -1, "current_ratio": 1.5,
    "quick_ratio": 1.2, "interest_bearing_debt": 30, "interest_bearing_debt_change": 2,
    "short_term_debt_flag": "未设置跨行业统一阈值；仅展示后端计算值",
    "signal": "已提供负债与流动性指标，需结合行业口径解释",
}
FUNDAMENTAL_CONTEXT = dict(
    stock=STOCK, meta=FUNDAMENTAL_META, guardrails=FUNDAMENTAL_GUARDRAILS,
    profitability=FUNDAMENTAL_PROFITABILITY, earnings=FUNDAMENTAL_EARNINGS,
    cashflow=FUNDAMENTAL_CASHFLOW, balance_sheet=FUNDAMENTAL_BALANCE,
)
MACRO_DATA = "（此处是格式化后的宏观经济、政策和市场数据）"
MAIN_FORCE_SUMMARY = "主力资金净流入与候选股票统计摘要"
MAIN_FORCE_TABLE = "股票代码 股票简称 主力净流入 行业 市盈率\n600000 示例股A 1000000 银行 8.5"
MACRO_ANALYSIS_CONTEXT = "（宏观分析上下文）"
MACRO_RULE_JSON = '{"market_view":"结构性机会","watch_signals":["流动性"]}'
MACRO_SECTOR_POOL = ["银行", "半导体", "公用事业", "房地产", "消费"]
MACRO_SECTOR_VIEW_JSON = '{"sector_views":[{"sector":"半导体","direction":"利好"}]}'
MACRO_CANDIDATES_JSON = '[{"code":"600000","name":"示例股A","sector":"银行"}]'
SMART_MARKET = {
    "name": "示例股A", "current_price": 12.34, "change_pct": 1.2,
    "change_amount": 0.15, "high": 12.5, "low": 12.0, "open": 12.1,
    "pre_close": 12.19, "volume": 123456, "amount": 987654.3,
    "ma5": 12.2, "ma20": 11.8, "ma60": 11.0, "trend": "up",
    "macd_dif": 0.12, "macd_dea": 0.08, "macd": 0.04,
    "rsi6": 62, "rsi12": 58, "rsi24": 54,
    "kdj_k": 65, "kdj_d": 60, "kdj_j": 75,
    "boll_upper": 12.8, "boll_mid": 11.9, "boll_lower": 11.0,
    "boll_position": "中轨上方", "vol_ma5": 100000,
    "volume_ratio": 1.3, "turnover_rate": 2.4,
}
SMART_ACCOUNT = {"available_cash": 100000, "total_value": 300000, "positions_count": 3}
SMART_SESSION = {"session": "上午盘", "volatility": "high",
                 "recommendation": "交易活跃", "beijing_hour": 10, "can_trade": True}

# ── news_flow 域的假数据 ──────────────────────────────────────────
TOPICS = [{"topic": "AI算力需求爆发", "heat": 9800, "cross_platform": 5}]
NEWS = [{"platform_name": "东方财富", "title": "多家算力厂商上调全年指引"}]
FLOW = {"total_score": 720, "level": "高热", "social_score": 380, "finance_score": 340}
SENTIMENT = {"sentiment_index": 78, "sentiment_class": "乐观", "flow_stage": "发酵期"}
SECTORS = [{"name": "AI算力", "impact": "利好", "confidence": 88,
            "reason": "订单能见度提升", "leader_characteristics": "高市占率"}]

# ── longhubang 域的假数据 ─────────────────────────────────────────
LHB_DATA = "（格式化后的龙虎榜明细）"
LHB_SUMMARY = {"total_records": 128, "total_stocks": 46, "total_youzi": 31,
               "total_buy_amount": 1234567890.5, "total_sell_amount": 987654321.25,
               "total_net_inflow": 246913569.25}
LHB_EMPTY = {"total_records": 0, "total_stocks": 0, "total_youzi": 0}
TOP_YOUZI = [("华鑫证券上海分公司", 88000000.0)]
TOP_STOCKS = [{"name": "示例股A", "code": "600000", "net_inflow": 55000000.0}]
LHB_ANALYSES = [{"agent_name": "游资行为分析师", "agent_role": "分析游资操作特征",
                 "analysis": "分析正文"}]

# ── sector_strategy 域的假数据 ────────────────────────────────────
MARKET = {"sh_index": {"close": 3200.12, "change_pct": 0.53},
          "sz_index": {"close": 10500.4, "change_pct": -0.82},
          "cyb_index": {"close": 2100.9, "change_pct": 1.24},
          "total_stocks": 5200, "up_count": 3100, "down_count": 1900,
          "up_ratio": 59.62, "limit_up": 48, "limit_down": 7}
SS_NEWS = [{"publish_time": "2026-08-16 09:00", "title": "央行开展MLF操作",
            "content": "为维护流动性合理充裕"},
           {"publish_time": "2026-08-16 10:30", "title": "工信部发布算力方案"}]
_SI = {"change_pct": 3.21, "turnover": 4.5, "top_stock": "示例股A",
       "top_stock_change": 10.0, "up_count": 60, "down_count": 12}
SS_SORTED = [("半导体", _SI), ("银行", dict(_SI, change_pct=-1.05))]
SS_FLOW = [{"sector": "半导体", "main_net_inflow": 128000.5, "main_net_inflow_pct": 3.2,
            "change_pct": 3.21, "super_large_net_inflow": 90000.0}]
NORTH = {"date": "2026-08-16", "north_net_inflow": 52000.5,
         "hgt_net_inflow": 30000.25, "sgt_net_inflow": 22000.25,
         "history": [{"date": "2026-08-15", "net_inflow": 41000.0}]}

# 每个提示词至少登记两个分支：有数据 / 无数据。
# key 是提示词名，value 是 [(分支名, 渲染上下文), ...]
FIXTURES = {
    "investment.conversation_task_router": [
        ("个股研究加知识问答", dict(
            conversation_history=[{"role": "assistant", "content": "你好，我是 AI 投资研究助手。"}],
            recent_confirmed_security="无",
            user_query="帮我研究茅台，并告诉我股票要怎么看。",
        )),
        ("同一标的多维度", dict(
            conversation_history=[],
            recent_confirmed_security="600519",
            session_report="无",
            user_query="茅台经营怎么样，现在能买吗？",
        )),
        ("报告追问", dict(
            conversation_history=[{"role": "assistant", "content": "贵州茅台研究报告已生成。"}],
            recent_confirmed_security="600519",
            session_report="报告：贵州茅台（600519）研究报告\n数据截至：2026-09-08T20:00:00\n整体结论：当前倾向观望",
            user_query="根据刚才报告，现在能买吗？",
        )),
    ],
    "investment.primary_intent_router": [
        ("规则未命中", dict(
            conversation_history=[{"role": "user", "content": "我想了解最近该关注什么"}],
            recent_confirmed_security="无",
            session_report="无",
            user_query="白酒龙头值不值得研究？",
        )),
        ("带上下文追问", dict(
            conversation_history=[{"role": "user", "content": "我刚买了贵州茅台"}],
            recent_confirmed_security="600519",
            session_report="无",
            user_query="接下来应该怎么处理？",
        )),
    ],
    "investment.stock_research_router": [
        ("单股研究", dict(
            conversation_history=[{"role": "user", "content": "帮我看看茅台"}],
            recent_confirmed_security="600519",
            user_query="茅台基本面怎么样，现在能买吗？",
        )),
        ("无上下文追问", dict(
            conversation_history=[],
            recent_confirmed_security="无",
            user_query="它现在值得关注吗？",
        )),
    ],
    "investment.knowledge_qa": [
        ("投资方法", dict(
            conversation_history=[{"role": "user", "content": "我是投资新手"}],
            sub_intents=["investment_method"],
            user_query="股票要怎么看？",
        )),
        ("指标解释", dict(
            conversation_history=[],
            sub_intents=["indicator_explanation"],
            user_query="ROE 是什么意思？",
        )),
    ],
    "investment.report_follow_up_qa": [
        ("报告结论追问", dict(
            conversation_history=[{"role": "user", "content": "根据报告能买吗？"}],
            session_report="报告：贵州茅台（600519）研究报告\n数据截至：2026-09-08T20:00:00\n整体结论：当前倾向观望",
            user_query="根据刚才报告，现在能买吗？",
        )),
    ],
    "investment.user_profile_extractor": [
        ("明确偏好", dict(
            conversation_history=[], user_query="我主要关注科技行业，风险偏好稳健，只做长期投资。",
            industries=["科技", "医药", "消费"], risk_values=["保守", "稳健", "进取"],
            horizon_values=["短期", "中期", "长期"],
        )),
        ("单次研究不算偏好", dict(
            conversation_history=[{"role": "user", "content": "帮我看看宁德时代"}], user_query="分析一下这只股票。",
            industries=["科技", "医药", "消费"], risk_values=["保守", "稳健", "进取"],
            horizon_values=["短期", "中期", "长期"],
        )),
    ],
    "stock.technical": [
        ("后端技术事实", TECHNICAL_CONTEXT),
        ("字段缺失", dict(TECHNICAL_CONTEXT, stock={},
            meta=dict(TECHNICAL_META, data_quality="partial", quality_notes=["行情不足"]),
            guardrails={"allowed_statuses": ["insufficient"], "hard_risk_flags": []})),
    ],
    "stock.fundamental": [
        ("后端基本面事实", FUNDAMENTAL_CONTEXT),
        ("数据不足", dict(FUNDAMENTAL_CONTEXT,
            meta=dict(FUNDAMENTAL_META, data_quality="partial", quality_notes=["未取得利润表"]),
            guardrails=dict(FUNDAMENTAL_GUARDRAILS, allowed_statuses=["insufficient"]),
            earnings=dict(FUNDAMENTAL_EARNINGS, quarterly_series=[]))),
    ],
    "stock.fund_flow": [
        ("无资金数据", dict(stock=STOCK, ind=IND, fund_flow=None)),
        ("有资金数据", dict(stock=STOCK, ind=IND, fund_flow=DATA)),
    ],
    "stock.risk": [
        ("无风险数据", dict(stock=STOCK, ind=IND, risk=None)),
        ("有风险数据", dict(stock=STOCK, ind=IND, risk=DATA)),
    ],
    "stock.sentiment": [
        ("无情绪数据", dict(stock=STOCK, sentiment=None)),
        ("有情绪数据", dict(stock=STOCK, sentiment=DATA)),
        ("A股市场环境", dict(
            stock={"symbol": "CN_A_SHARE_MARKET", "name": "A股市场", "asset_type": "market"},
            sentiment=DATA,
            market_only=True,
        )),
    ],
    "stock.news": [
        ("无新闻", dict(stock=STOCK, news=None)),
        ("有新闻", dict(stock=STOCK, news=DATA)),
    ],
    "stock.cross_challenge": [
        ("有公开报告", dict(
            stock=STOCK,
            agent={"key": "technical", "display_name": "技术分析师", "role": "趋势与指标"},
            report="MA20 上方，趋势暂时偏强。",
            reports=[{"agent": "fundamental", "display_name": "基本面分析师", "role": "财务质量", "analysis": "估值偏高", "evidence_ids": ["E-1"]},
                     {"agent": "risk_management", "display_name": "风险管理师", "role": "风险约束", "analysis": "解禁风险待核验", "evidence_ids": ["E-2"]}],
        )),
    ],
    "stock.revision": [
        ("有质询", dict(
            stock=STOCK,
            agent={"key": "technical", "display_name": "技术分析师", "role": "趋势与指标"},
            report="MA20 上方，趋势暂时偏强。",
            challenges=[{"from_agent": "risk_management", "challenge": "请说明解禁风险是否改变趋势判断", "evidence_ids": ["E-2"], "severity": "high"}],
        )),
        ("无质询", dict(
            stock=STOCK,
            agent={"key": "news", "display_name": "新闻分析师", "role": "事件影响"},
            report="未发现重大公告。",
            challenges=[],
        )),
    ],
    "stock.risk_review": [
        ("完整研究", dict(
            stock=STOCK,
            risk_report={"kind": "special_risk_evidence", "tool_success": True, "data_success": True,
                         "data_quality": "complete", "evidence_ids": ["E-risk"]},
            reports=[{"agent": "technical", "position": "neutral", "claims": [], "risks": [],
                      "missing_data": [], "status": "completed", "evidence_ids": ["E-tech"]}],
        )),
        ("专用风险未核验", dict(
            stock=STOCK,
            risk_report={"kind": "special_risk_evidence", "tool_success": True, "data_success": False,
                         "data_quality": "unknown", "missing_dimensions": ["解禁", "减持"]},
            reports=[],
        )),
    ],
    "stock.final_report": [
        ("允许条件跟踪", dict(
            stock=STOCK,
            research_context={"as_of": "2026-09-01", "execution_horizon": "未来5至20个交易日"},
            analyst_reports={"technical": {"position": "bullish", "claims": [], "evidence_ids": ["E-tech"]}},
            decision_state={"thesis": {"status": "supported"}, "execution": {"status": "confirmed"}, "overall": {"rating": "偏多"}},
            risk_gate={"level": "green", "action_allowed": True, "constraints": []},
            allowed_evidence_ids=["E-tech"],
        )),
        ("限制行动建议", dict(
            stock=STOCK,
            research_context={"as_of": "2026-09-01"},
            analyst_reports={"fund_flow": {"position": "bearish", "missing_data": ["连续资金数据"]}},
            decision_state={"thesis": {"status": "supported"}, "execution": {"status": "partial"}, "overall": {"rating": "观察"}},
            risk_gate={"level": "yellow", "action_allowed": False, "constraints": ["只能输出观察条件"]},
            allowed_evidence_ids=[],
        )),
    ],
    "portfolio.holding_review": [
        ("持仓复盘", dict(
            stock=STOCK,
            holding_context={"opened_at": "2026-09-01", "cost_price": 29.0, "quantity": 100},
            position_snapshot={"cost_price": 29.0, "current_price": 29.34, "quantity": 100, "total_cost": 2900, "market_value": 2934, "unrealized_pnl": 34, "unrealized_pnl_percent": 1.17},
            price_trend={"direction": "震荡偏强", "change_since_entry_pct": 1.17, "trend_summary": "建仓以来价格震荡偏强"},
            previous_review={}, research_comparison={},
            analyst_reports={}, decision_state={}, risk_gate={"action_allowed": False}, allowed_evidence_ids=[],
        )),
    ],
    "legacy_stock.discussion": [
        ("全员到齐", dict(stock=STOCK, participants=["技术分析师", "基本面分析师"],
                          reports="【技术分析师报告】\n正文", absent=[])),
        ("有人缺席", dict(stock=STOCK, participants=["技术分析师"],
                          reports="【技术分析师报告】\n正文", absent=["新闻分析师"])),
    ],
    "legacy_stock.decision": [
        ("常规", dict(stock=STOCK, ind=IND, discussion="讨论正文")),
    ],

    # ── macro_cycle 域 ───────────────────────────────────────────
    "macro_cycle.kondratieff": [
        ("常规", dict(macro_data_text=MACRO_DATA)),
    ],
    "macro_cycle.merrill_clock": [
        ("常规", dict(macro_data_text=MACRO_DATA)),
    ],
    "macro_cycle.china_policy": [
        ("常规", dict(macro_data_text=MACRO_DATA)),
    ],
    "macro_cycle.chief_strategist": [
        ("常规", dict(macro_data_text=MACRO_DATA,
                        kondratieff="康波周期分析正文",
                        merrill="美林时钟分析正文",
                        policy="中国政策分析正文")),
    ],

    # ── main_force 域 ────────────────────────────────────────────
    "main_force.fund_flow": [
        ("常规", dict(summary=MAIN_FORCE_SUMMARY, row_count=1,
                      data_table=MAIN_FORCE_TABLE)),
    ],
    "main_force.industry": [
        ("常规", dict(summary=MAIN_FORCE_SUMMARY, row_count=1,
                      data_table=MAIN_FORCE_TABLE)),
    ],
    "main_force.fundamental": [
        ("常规", dict(summary=MAIN_FORCE_SUMMARY, row_count=1,
                      data_table=MAIN_FORCE_TABLE)),
    ],
    "main_force.select_best": [
        ("常规", dict(row_count=1, final_n=1,
                      data_table=MAIN_FORCE_TABLE,
                      fund_analysis="资金分析正文",
                      industry_analysis="行业分析正文",
                      fundamental_analysis="基本面分析正文")),
    ],

    # ── macro_analysis 域 ────────────────────────────────────────
    "macro_analysis.macro": [
        ("常规", dict(context_text=MACRO_ANALYSIS_CONTEXT)),
    ],
    "macro_analysis.policy": [
        ("常规", dict(context_text=MACRO_ANALYSIS_CONTEXT)),
    ],
    "macro_analysis.sector_select": [
        ("常规", dict(context_text=MACRO_ANALYSIS_CONTEXT,
                      rule_view_json=MACRO_RULE_JSON,
                      sector_pool=MACRO_SECTOR_POOL)),
    ],
    "macro_analysis.sector_report": [
        ("常规", dict(structured_json=MACRO_SECTOR_VIEW_JSON)),
    ],
    "macro_analysis.stock_select": [
        ("常规", dict(context_text=MACRO_ANALYSIS_CONTEXT,
                      sector_view_json=MACRO_SECTOR_VIEW_JSON,
                      candidates_json=MACRO_CANDIDATES_JSON)),
    ],
    "macro_analysis.stock_report": [
        ("常规", dict(structured_json=MACRO_CANDIDATES_JSON)),
    ],
    "macro_analysis.chief_strategist": [
        ("常规", dict(context_text=MACRO_ANALYSIS_CONTEXT,
                      macro_report="宏观报告正文",
                      policy_report="政策报告正文",
                      sector_view_json=MACRO_SECTOR_VIEW_JSON,
                      stock_view_json=MACRO_CANDIDATES_JSON)),
    ],

    # ── smart_monitor 域 ─────────────────────────────────────────
    "smart_monitor.decision": [
        ("无持仓", dict(stock_code="600000", market=SMART_MARKET,
                       account=SMART_ACCOUNT, session=SMART_SESSION,
                       position=None)),
        ("有持仓", dict(stock_code="600000", market=SMART_MARKET,
                       account=SMART_ACCOUNT, session=SMART_SESSION,
                       position={"quantity": 1000, "cost": 11.5,
                                 "current_price": 12.34, "total": 12340,
                                 "profit_loss": 840, "profit_loss_pct": 7.3})),
    ],

    # ── news_flow 域 ──────────────────────────────────────────────
    "news_flow.sector_impact": [
        ("无流量数据", dict(topics=TOPICS, news=NEWS, flow=None)),
        ("有流量数据", dict(topics=TOPICS, news=NEWS, flow=FLOW)),
        ("空列表", dict(topics=[], news=[], flow=None)),
    ],
    "news_flow.stock_recommend": [
        ("有概念", dict(sectors=SECTORS, concepts=["算力租赁", "液冷"],
                        flow_stage="发酵期", sentiment_class="乐观")),
        ("无概念", dict(sectors=SECTORS, concepts=[],
                        flow_stage="退潮期", sentiment_class="谨慎")),
    ],
    "news_flow.risk_assess": [
        ("常规", dict(flow_stage="发酵期", sentiment=SENTIMENT,
                      viral_k=1.8, flow_type="社交驱动")),
    ],
    "news_flow.investment_advisor": [
        ("常规", dict(flow=FLOW, sentiment=SENTIMENT,
                      sectors_text="AI算力, 低空经济", stocks_text="示例股A(600000)",
                      risks_text="情绪过热", opportunity_assessment="关注龙头补涨",
                      risk_level="中等", risk_score=62)),
    ],
    "news_flow.sector_deep": [
        ("常规", dict(sector_name="AI算力", news=NEWS, topics=TOPICS)),
        ("空列表", dict(sector_name="低空经济", news=[], topics=[])),
    ],

    # ── longhubang 域 ─────────────────────────────────────────────
    "longhubang.youzi_behavior": [
        ("有游资统计", dict(summary=LHB_SUMMARY, top_youzi=TOP_YOUZI, data=LHB_DATA)),
        ("无游资统计", dict(summary=LHB_EMPTY, top_youzi=[], data=LHB_DATA)),
    ],
    "longhubang.stock_potential": [
        ("有热门股", dict(summary=LHB_SUMMARY, top_stocks=TOP_STOCKS, data=LHB_DATA)),
        ("无热门股", dict(summary=LHB_EMPTY, top_stocks=[], data=LHB_DATA)),
    ],
    "longhubang.theme_tracker": [
        ("有概念", dict(summary=LHB_SUMMARY, hot_concepts=[("AI算力", 12)], data=LHB_DATA)),
        ("无概念", dict(summary=LHB_EMPTY, hot_concepts=[], data=LHB_DATA)),
    ],
    "longhubang.risk_control": [
        ("常规", dict(summary=LHB_SUMMARY, data=LHB_DATA)),
    ],
    "longhubang.chief_strategist": [
        ("两份报告", dict(analyses=LHB_ANALYSES)),
        ("空报告", dict(analyses=[])),
    ],

    # ── sector_strategy 域 ────────────────────────────────────────
    "sector_strategy.macro_strategist": [
        ("有数据", dict(market=MARKET, news=SS_NEWS)),
        ("无数据", dict(market={}, news=[])),
    ],
    "sector_strategy.sector_diagnostician": [
        ("有板块", dict(market_overview="上证指数: 3200 (+0.53%)\n",
                        sectors_sorted=SS_SORTED, sector_count=2,
                        concepts_sorted=SS_SORTED, concept_count=2)),
        ("无板块", dict(market_overview="暂无市场数据",
                        sectors_sorted=[], sector_count=0,
                        concepts_sorted=[], concept_count=0)),
    ],
    "sector_strategy.fund_flow": [
        ("有资金", dict(update_time="2026-08-16 15:00", inflow_top=SS_FLOW,
                        outflow_top=SS_FLOW, north=NORTH)),
        ("无资金", dict(update_time="N/A", inflow_top=[], outflow_top=[], north={})),
    ],
    "sector_strategy.market_sentiment": [
        ("有数据", dict(market=MARKET, sectors_by_heat=SS_SORTED,
                        concepts_by_heat=SS_SORTED)),
        ("无数据", dict(market={}, sectors_by_heat=[], concepts_by_heat=[])),
    ],
    "sector_strategy.chief_officer": [
        ("常规", dict(macro="宏观正文", sector="板块正文",
                      fund="资金正文", sentiment="情绪正文")),
    ],
    "sector_strategy.predictions": [
        ("有板块", dict(comprehensive_report="研判正文", sectors_str="半导体, 银行")),
        ("无板块", dict(comprehensive_report="研判正文", sectors_str="未知板块")),
    ],
}

# Jinja 语法残留：渲染完还留着 {{ }} 或 {% %} 说明模板写错了。
# 注意 decision 提示词正文里有 JSON 示例的单层花括号，那是合法的。
LEFTOVER = re.compile(r"\{\{|\{%|%\}|\}\}")


def test_every_prompt_has_fixture():
    """新增提示词必须同时登记渲染样例，否则它没被任何测试覆盖"""
    declared = set(prompts.all_names())
    covered = set(FIXTURES)
    missing = declared - covered
    stale = covered - declared
    assert not missing, f"这些提示词没有登记 FIXTURES，等于没被测过: {sorted(missing)}"
    assert not stale, f"FIXTURES 里登记了不存在的提示词: {sorted(stale)}"
    print(f"✅ {len(declared)} 个提示词全部登记了渲染样例")


def test_structure():
    """每个 .toml 的元数据完整、name 与路径一致、参数在合理范围"""
    for name in prompts.all_names():
        d = prompts.load(name)
        assert d.get("name") == name, f"{name}: name 字段是 {d.get('name')!r}，与路径不符"
        assert isinstance(d.get("version"), int), f"{name}: 缺少整数 version"
        assert d.get("description"), f"{name}: 缺少 description"

        p = d.get("params", {})
        assert isinstance(p.get("max_tokens"), int) and 0 < p["max_tokens"] <= 32000, \
            f"{name}: max_tokens 不合理: {p.get('max_tokens')}"
        assert isinstance(p.get("temperature"), (int, float)) and 0 <= p["temperature"] <= 2, \
            f"{name}: temperature 不合理: {p.get('temperature')}"

        assert d["system"].strip(), f"{name}: system 为空"
        assert d["user"].strip(), f"{name}: user 为空"
    print(f"✅ {len(prompts.all_names())} 个提示词元数据完整")


def test_render_all_branches():
    """所有提示词的所有分支都能渲染，且不残留 Jinja 语法

    prompts 用 StrictUndefined，模板里写错的变量名会在这里抛
    UndefinedError，而不是静默渲染成空串发给模型。
    """
    total = 0
    for name, cases in FIXTURES.items():
        for branch, ctx in cases:
            messages, params = prompts.render(name, **ctx)
            total += 1

            assert len(messages) == 2, f"{name}/{branch}: messages 应为 system+user"
            assert messages[0]["role"] == "system" and messages[1]["role"] == "user"

            for msg in messages:
                content = msg["content"]
                assert content.strip(), f"{name}/{branch}: {msg['role']} 渲染成空"
                m = LEFTOVER.search(content)
                assert not m, (f"{name}/{branch}: {msg['role']} 残留 Jinja 语法 "
                               f"{content[max(0,m.start()-40):m.start()+40]!r}")

            assert "max_tokens" in params and "temperature" in params
    print(f"✅ {total} 个渲染分支全部通过，无未解析插槽")


def test_undefined_variable_raises():
    """拼写错误的变量必须报错，不能静默渲染成空串"""
    from jinja2 import UndefinedError
    try:
        prompts.render("stock.technical", stock=STOCK)   # 少传 ind
    except UndefinedError:
        print("✅ 漏传变量会抛 UndefinedError（不会静默发出残缺提示词）")
    else:
        raise AssertionError("漏传 ind 却渲染成功了，StrictUndefined 没生效")


def test_unknown_prompt_raises():
    try:
        prompts.render("stock.不存在的提示词")
    except prompts.PromptNotFound:
        print("✅ 不存在的提示词名抛 PromptNotFound")
    else:
        raise AssertionError("应抛 PromptNotFound")


def test_conditional_sections_actually_switch():
    """有数据/无数据两个分支必须渲染出不同内容——否则 {% if %} 写错了"""
    pairs = [
        ("stock.risk", dict(stock=STOCK, ind=IND, risk=None),
         dict(stock=STOCK, ind=IND, risk=DATA), "问财"),
        ("stock.sentiment", dict(stock=STOCK, sentiment=None),
         dict(stock=STOCK, sentiment=DATA), "情绪"),
        ("stock.news", dict(stock=STOCK, news=None),
         dict(stock=STOCK, news=DATA), "新闻数据"),
    ]
    for name, without, with_, keyword in pairs:
        a = prompts.render(name, **without)[0][1]["content"]
        b = prompts.render(name, **with_)[0][1]["content"]
        assert a != b, f"{name}: 有无数据渲染结果相同，条件块没生效"
        assert DATA in b and DATA not in a, f"{name}: 数据未按预期注入"
        assert len(b) > len(a), f"{name}: 有数据的版本反而更短"
    print(f"✅ {len(pairs)} 个提示词的条件分支确实切换")


if __name__ == "__main__":
    fns = [test_every_prompt_has_fixture, test_structure, test_render_all_branches,
           test_undefined_variable_raises, test_unknown_prompt_raises,
           test_conditional_sections_actually_switch]
    failed = 0
    for fn in fns:
        try:
            fn()
        except AssertionError as e:
            failed += 1
            print(f"❌ {fn.__name__}: {e}")
    print("\n全部通过" if not failed else f"\n{failed}/{len(fns)} 项失败")
    sys.exit(1 if failed else 0)
