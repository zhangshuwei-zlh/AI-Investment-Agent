"""五项研究岗位与风险证据采集定义。

这里声明的是代码层职责、数据边界和质量规则，不是 Prompt 文案。原有
``prompts/stock`` 的业务内容保持原样，由运行时作为该岗位的分析材料使用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


PromptContextBuilder = Callable[[dict[str, Any]], dict[str, Any]]


# 五位研究岗位负责生产独立 Research View。风险不是第六个方向观点：
# 它在研究完成后由 Risk Reviewer 读取公开主张与专用风险证据，执行第二道
# 风险审查。保留 risk_management profile 仅兼容旧报告与旧调用方，不进入新的
# 并行研究队列。
RESEARCH_ROLE_KEYS = ("technical", "fundamental", "fund_flow", "market_sentiment", "news")


@dataclass(frozen=True)
class AnalystProfile:
    key: str
    display_name: str
    role: str
    prompt_name: str
    required_tools: tuple[str, ...]
    allowed_tools: tuple[str, ...]
    max_tool_rounds: int
    required_sources: tuple[str, ...]
    checklist: tuple[str, ...]
    # 岗位专属历史窗口：与全局 as_of/thesis/execution 共同构成完整时间口径。
    lookback_policy: dict[str, Any]
    context_builder: PromptContextBuilder
    challenge_targets: tuple[str, ...]
    risk_veto: bool = False


def _quarterly_text(data: Any) -> Any:
    if not isinstance(data, dict) or not data.get("data_success"):
        return None
    from stock_platform.data_sources.adapters.quarterly_report_data import QuarterlyReportDataFetcher
    return QuarterlyReportDataFetcher().format_quarterly_reports_for_ai(data)


def _fund_flow_text(data: Any) -> Any:
    if not isinstance(data, dict) or not data.get("data_success"):
        return None
    from stock_platform.data_sources.adapters.fund_flow_akshare import FundFlowAkshareDataFetcher
    return FundFlowAkshareDataFetcher().format_fund_flow_for_ai(data)


def _sentiment_text(data: Any) -> Any:
    if not isinstance(data, dict) or not data.get("data_success"):
        return None
    from stock_platform.data_sources.adapters.market_sentiment_data import MarketSentimentDataFetcher
    return MarketSentimentDataFetcher().format_sentiment_data_for_ai(data)


def _news_text(data: Any) -> Any:
    if not isinstance(data, dict) or not data.get("data_success"):
        return None
    from stock_platform.data_sources.adapters.qstock_news_data import QStockNewsDataFetcher
    return QStockNewsDataFetcher().format_news_for_ai(data)


def _risk_text(data: Any) -> Any:
    if not isinstance(data, dict) or not data.get("data_success"):
        return None
    from stock_platform.data_sources.adapters.risk_data_fetcher import RiskDataFetcher
    return RiskDataFetcher().format_risk_data_for_ai(data)


def _technical(ctx: dict[str, Any]) -> dict[str, Any]:
    from stock_platform.research.technical_facts import build_technical_prompt_context
    return build_technical_prompt_context(ctx)


def _fundamental(ctx: dict[str, Any]) -> dict[str, Any]:
    # 基本面岗位只接收后端已完成口径对齐与计算的财务事实，避免把原始
    # 累计季报直接交给模型后让模型自行计算环比、同比或现金流覆盖。
    from stock_platform.research.fundamental_facts import build_fundamental_prompt_context
    return build_fundamental_prompt_context(ctx)


def _fund_flow(ctx: dict[str, Any]) -> dict[str, Any]:
    return {"stock": ctx["stock_info"], "ind": ctx["indicators"], "fund_flow": _fund_flow_text(ctx.get("fund_flow_data"))}


def _sentiment(ctx: dict[str, Any]) -> dict[str, Any]:
    stock = ctx["stock_info"]
    return {
        "stock": stock,
        "sentiment": _sentiment_text(ctx.get("sentiment_data")),
        "market_only": stock.get("asset_type") == "market",
    }


def _news(ctx: dict[str, Any]) -> dict[str, Any]:
    return {"stock": ctx["stock_info"], "news": _news_text(ctx.get("news_data"))}


def _risk(ctx: dict[str, Any]) -> dict[str, Any]:
    return {"stock": ctx["stock_info"], "ind": ctx["indicators"], "risk": _risk_text(ctx.get("risk_data"))}


PROFILES: dict[str, AnalystProfile] = {
    "technical": AnalystProfile(
        key="technical", display_name="技术分析师", role="价格结构、趋势确认与技术性介入条件",
        prompt_name="stock.technical", required_tools=("get_stock_snapshot",), allowed_tools=("get_stock_snapshot",),
        max_tool_rounds=1, required_sources=("stock_data",),
        checklist=("检查近一年日线数据", "后端识别价格结构与量能确认", "给出观察区间与失效条件"),
        lookback_policy={"日线": "近一年（最多240个交易日）", "执行周期": "未来5–20个交易日", "约束": "不作长期趋势或资金意图判断"},
        context_builder=_technical, challenge_targets=("fund_flow", "market_sentiment"),
    ),
    "fundamental": AnalystProfile(
        key="fundamental", display_name="基本面分析师", role="财务质量、经营趋势、现金流与财务安全性",
        prompt_name="stock.fundamental", required_tools=("get_financial_data", "get_quarterly_reports"),
        allowed_tools=("get_financial_data", "get_quarterly_reports"), max_tool_rounds=2,
        required_sources=("financial_data", "quarterly_report_data"),
        checklist=("核对财报期与单位", "后端计算单季趋势与现金流覆盖", "明确缺失财务口径"),
        lookback_policy={"季度": "最近 8 期已披露财报", "单季口径": "A 股累计值还原", "约束": "不承担估值判断"},
        context_builder=_fundamental, challenge_targets=("news",),
    ),
    "fund_flow": AnalystProfile(
        key="fund_flow", display_name="资金流向分析师", role="资金状态、量价确认与流动性",
        prompt_name="stock.fund_flow", required_tools=("get_fund_flow",), allowed_tools=("get_fund_flow",),
        max_tool_rounds=1, required_sources=("fund_flow_akshare",),
        checklist=("检查连续性而非单日信号", "区分资金现象与主力意图", "与价格趋势交叉验证"),
        lookback_policy={"资金窗口": "20/60/120 个交易日", "约束": "需与量价趋势交叉验证"},
        context_builder=_fund_flow, challenge_targets=("technical", "market_sentiment"),
    ),
    "market_sentiment": AnalystProfile(
        key="market_sentiment", display_name="大盘环境分析师", role="市场环境、风险偏好与短期交易确认",
        prompt_name="stock.sentiment", required_tools=("get_market_sentiment",), allowed_tools=("get_market_sentiment",),
        max_tool_rounds=1, required_sources=("market_sentiment_data",),
        checklist=("区分个股与市场情绪", "识别拥挤风险", "不得单独给出买卖建议"),
        lookback_policy={"情绪窗口": "7/30/90 天", "约束": "只辅助短期执行，不单独定方向"},
        context_builder=_sentiment, challenge_targets=("technical", "fund_flow"),
    ),
    "news": AnalystProfile(
        key="news", display_name="事件与预期分析师", role="公告、新闻可信度、预期差和事件影响窗口",
        prompt_name="stock.news", required_tools=("get_stock_news",), allowed_tools=("get_stock_news",),
        max_tool_rounds=1, required_sources=("qstock_news_data",),
        checklist=("按来源可信度分级", "建立事件时间线", "区分事实、传闻与待核验项"),
        lookback_policy={"重点窗口": "近 90 天", "重大事件": "近 1 年"},
        context_builder=_news, challenge_targets=("fundamental",),
    ),
    "risk_management": AnalystProfile(
        key="risk_management", display_name="风险证据采集（兼容）", role="专用风险事实采集；不参与方向研究",
        prompt_name="stock.risk", required_tools=("get_risk_data",), allowed_tools=("get_risk_data",),
        max_tool_rounds=1, required_sources=("risk_data_fetcher",),
        checklist=("识别硬风险与数据缺口", "输出红黄绿风险灯", "给出禁止操作条件"),
        lookback_policy={"审查范围": "全量已采集证据", "重点": "新鲜度、缺失、冲突与重大事件"},
        context_builder=_risk, challenge_targets=("technical", "fundamental", "fund_flow", "market_sentiment", "news"),
        risk_veto=True,
    ),
}


def active_profiles(enabled: dict[str, bool] | None) -> list[AnalystProfile]:
    enabled = enabled or {}
    aliases = {"risk_management": "risk", "market_sentiment": "sentiment"}
    profiles = []
    for key in RESEARCH_ROLE_KEYS:
        profile = PROFILES[key]
        enabled_key = aliases.get(key, key)
        if enabled.get(enabled_key, True):
            profiles.append(profile)
    return profiles
