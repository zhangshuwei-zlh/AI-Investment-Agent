"""研究岗位的数据能力分级。

这不是二元的“数据质量门禁”。它只回答某个岗位在本次任务截止时点前
实际拥有多少可用证据，以及因此允许输出到什么粒度。只有标的错误、
必需工具完全不可用等硬问题才会阻止该岗位；历史太短或字段不全会被降级
为 ``limited`` / ``snapshot``，仍可输出被证据支持的观察。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class DataCapabilityAssessment:
    level: str  # full | limited | snapshot | unavailable
    confidence_multiplier: float
    allowed_scope: list[str] = field(default_factory=list)
    restricted_scope: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def is_hard_blocked(self) -> bool:
        return self.level == "unavailable"

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["is_hard_blocked"] = self.is_hard_blocked
        return value


def _records(value: Any) -> list[dict[str, Any]]:
    """兼容 DataFrame、records 和旧适配器嵌套的记录结构。"""
    if value is None:
        return []
    if hasattr(value, "to_dict"):
        try:
            result = value.to_dict("records")
            if isinstance(result, list):
                return [item for item in result if isinstance(item, dict)]
        except (TypeError, ValueError):
            pass
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        for key in ("data", "items", "records"):
            result = value.get(key)
            if isinstance(result, list):
                return [item for item in result if isinstance(item, dict)]
    return []


def _count_rows(value: Any) -> int:
    if value is None:
        return 0
    if hasattr(value, "__len__") and not isinstance(value, (str, bytes, dict)):
        try:
            return int(len(value))
        except TypeError:
            pass
    return len(_records(value))


def _nested_records(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = data.get(key)
    return _records(value)


def _available_tool(context: dict[str, Any], tool: str) -> bool:
    result = (context.get("tool_results") or {}).get(tool) or {}
    return bool(result.get("success") and result.get("data") is not None)


class DataCapabilityEvaluator:
    """按岗位专属数据契约评估“完整、受限、快照、不可用”。"""

    def evaluate(self, profile_key: str, context: dict[str, Any]) -> DataCapabilityAssessment:
        evaluators = {
            "technical": self._technical,
            "fundamental": self._fundamental,
            "fund_flow": self._fund_flow,
            "market_sentiment": self._market_sentiment,
            "news": self._news,
        }
        return evaluators.get(profile_key, self._generic)(context)

    @staticmethod
    def _unavailable(reason: str, *, metrics: dict[str, Any] | None = None) -> DataCapabilityAssessment:
        return DataCapabilityAssessment(
            level="unavailable", confidence_multiplier=0.0,
            allowed_scope=[], restricted_scope=["不得形成方向性结论"],
            reasons=[reason], metrics=metrics or {},
        )

    def _technical(self, context: dict[str, Any]) -> DataCapabilityAssessment:
        stock_data = context.get("stock_data")
        rows = _count_rows(stock_data)
        has_price = bool((context.get("indicators") or {}).get("price") is not None)
        metrics = {"trading_days": rows, "has_latest_price": has_price}
        if not _available_tool(context, "get_stock_snapshot") and not has_price:
            return self._unavailable("未取得有效行情或价格快照", metrics=metrics)
        if rows >= 120:
            return DataCapabilityAssessment("full", 1.0,
                ["中期趋势、均线结构、量价配合与技术失效条件"], [], [], metrics)
        if rows >= 20:
            return DataCapabilityAssessment("limited", 0.7,
                ["近20个交易日趋势、短期均线与量价变化"],
                ["长期趋势判断", "不足样本支持的技术形态"],
                [f"仅取得{rows}个交易日，未达到中期技术分析样本量"], metrics)
        if rows or has_price:
            return DataCapabilityAssessment("snapshot", 0.4,
                ["当前价格及上市后短期走势事实"],
                ["20日以上均线趋势", "中长期趋势", "完整技术形态判断"],
                [f"仅取得{rows}个交易日，不能把短期样本表述为趋势确认"], metrics)
        return self._unavailable("行情数据为空", metrics=metrics)

    def _fundamental(self, context: dict[str, Any]) -> DataCapabilityAssessment:
        financial = context.get("financial_data") if isinstance(context.get("financial_data"), dict) else {}
        quarterly = context.get("quarterly_data") if isinstance(context.get("quarterly_data"), dict) else {}
        income = _nested_records(quarterly, "income_statement")
        cash = _nested_records(quarterly, "cash_flow")
        balance = _nested_records(quarterly, "balance_sheet")
        ratios = financial.get("financial_ratios") if isinstance(financial.get("financial_ratios"), dict) else {}
        comparable_quarters = min(len(income), len(cash), len(balance)) if income and cash and balance else 0
        metrics = {
            "comparable_quarters": comparable_quarters,
            "income_rows": len(income), "cash_flow_rows": len(cash),
            "balance_sheet_rows": len(balance), "has_financial_ratios": bool(ratios),
        }
        if not (_available_tool(context, "get_financial_data") or _available_tool(context, "get_quarterly_reports")):
            return self._unavailable("未取得财务或季度报告数据", metrics=metrics)
        if comparable_quarters >= 8:
            return DataCapabilityAssessment("full", 1.0,
                ["连续季度经营趋势、盈利质量、现金流和财务安全性"], [], [], metrics)
        if comparable_quarters >= 4:
            return DataCapabilityAssessment("limited", 0.7,
                ["近四季度经营变化、已披露财务指标与现金流观察"],
                ["跨年度长期趋势", "缺少季度的同比或环比结论"],
                [f"仅有{comparable_quarters}个可比季度，未达到最近8季度目标"], metrics)
        if ratios or income or cash or balance:
            return DataCapabilityAssessment("snapshot", 0.45,
                ["最近已披露财务事实与单期经营观察"],
                ["连续季度趋势", "稳定性或拐点确认"],
                ["连续、可比的季度财务序列不足"], metrics)
        return self._unavailable("财务数据未包含可用报表或指标", metrics=metrics)

    def _fund_flow(self, context: dict[str, Any]) -> DataCapabilityAssessment:
        data = context.get("fund_flow_data") if isinstance(context.get("fund_flow_data"), dict) else {}
        payload = data.get("fund_flow_data") if isinstance(data.get("fund_flow_data"), dict) else data
        records = _records(payload)
        rows = len(records)
        metrics = {"trading_days": rows, "source": data.get("source") or payload.get("source") if isinstance(payload, dict) else None}
        if not _available_tool(context, "get_fund_flow"):
            return self._unavailable("未取得资金流数据", metrics=metrics)
        if rows >= 120:
            return DataCapabilityAssessment("full", 1.0,
                ["20/60/120日资金趋势、量价交叉验证与资金持续性"], [], [], metrics)
        if rows >= 60:
            return DataCapabilityAssessment("limited", 0.8,
                ["20日和60日资金趋势、量价交叉验证"],
                ["120日长期资金趋势"],
                [f"仅取得{rows}个交易日资金流，长期窗口不足"], metrics)
        if rows >= 20:
            return DataCapabilityAssessment("limited", 0.7,
                ["近20日累计净流入、资金趋势及量价配合"],
                ["60日或120日中长期资金趋势"],
                [f"仅取得{rows}个交易日资金流"], metrics)
        if rows:
            return DataCapabilityAssessment("snapshot", 0.55,
                ["当日及已有交易日的资金表现"],
                ["近20日持续资金趋势", "主力持续建仓或出货", "60日或120日趋势"],
                [f"仅取得{rows}个交易日资金流，不足以判断持续性"], metrics)
        return self._unavailable("资金流数据为空", metrics=metrics)

    def _market_sentiment(self, context: dict[str, Any]) -> DataCapabilityAssessment:
        data = context.get("sentiment_data") if isinstance(context.get("sentiment_data"), dict) else {}
        available = [str(value) for value in data.get("available_dimensions", []) if value]
        metrics = {"available_dimensions": available, "available_dimension_count": len(available)}
        if not _available_tool(context, "get_market_sentiment"):
            return self._unavailable("未取得市场情绪数据", metrics=metrics)
        if len(available) >= 5:
            return DataCapabilityAssessment("full", 1.0,
                ["市场环境、拥挤度、流动性和个股外部情绪影响"], [], [], metrics)
        if len(available) >= 3:
            return DataCapabilityAssessment("limited", 0.65,
                ["已覆盖维度的市场情绪观察"],
                ["未覆盖指标对应的情绪结论", "仅凭单日情绪判断牛熊"],
                [f"市场情绪仅覆盖{len(available)}项维度"], metrics)
        if available:
            return DataCapabilityAssessment("snapshot", 0.4,
                ["单项或少量市场情绪指标的当前状态"],
                ["完整市场情绪判断", "个股活跃度闭环判断", "牛熊市确认"],
                [f"市场情绪仅覆盖{len(available)}项维度"], metrics)
        return self._unavailable("市场情绪未返回有效维度", metrics=metrics)

    def _news(self, context: dict[str, Any]) -> DataCapabilityAssessment:
        data = context.get("news_data") if isinstance(context.get("news_data"), dict) else {}
        payload = data.get("news_data") if isinstance(data.get("news_data"), dict) else data
        items = _records(payload)
        count = len(items)
        metrics = {"news_count": count, "sources": payload.get("sources", []) if isinstance(payload, dict) else []}
        if not _available_tool(context, "get_stock_news"):
            return self._unavailable("未取得新闻或公告数据", metrics=metrics)
        if count >= 3:
            return DataCapabilityAssessment("full", 1.0,
                ["近期事件时间线、事件影响与待验证事项"], [], [], metrics)
        if count:
            return DataCapabilityAssessment("limited", 0.65,
                ["已取得新闻的事实梳理与可能影响"],
                ["新闻热度或完整事件时间线", "基于单条新闻判断长期影响"],
                [f"仅取得{count}条新闻，事件覆盖有限"], metrics)
        return DataCapabilityAssessment("snapshot", 0.35,
            ["说明本次数据源未检出新闻"],
            ["无新闻即无风险或无事件的判断"],
            ["本次新闻源未返回可分析事件"], metrics)

    def _generic(self, context: dict[str, Any]) -> DataCapabilityAssessment:
        return DataCapabilityAssessment("limited", 0.6, ["已取得数据范围内的观察"], ["超出数据范围的判断"], [], {})
