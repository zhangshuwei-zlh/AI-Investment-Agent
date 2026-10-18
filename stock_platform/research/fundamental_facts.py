"""可复核的基本面输入构建器。

基本面岗位不应把原始八期报表交给模型后，再让模型自行计算环比、同比或
现金流覆盖。此模块在进入 Prompt 前完成有限、可复算的计算，并把数据口径
和规则约束一并交给模型。模型只负责综合解释与结构化结论。

当前只覆盖 A 股可稳定取得的财务字段；没有跨行业可比口径的数据不作统一
阈值判断，而是明确标记为数据限制。
"""

from __future__ import annotations

import re
from typing import Any, Iterable


_PERIOD_RE = re.compile(r"(20\d{2})\D*?(\d{1,2})(?:\D|$)")
_COMPACT_PERIOD_RE = re.compile(r"^(20\d{2})(03|06|09|12)(?:\d{2})?$")


def _number(value: Any) -> float | None:
    """把数据源中的数字、百分比和千分位字符串转换为 float。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value else None
    text = str(value).strip().replace(",", "")
    if not text or text.upper() in {"N/A", "NA", "NONE", "--", "-"}:
        return None
    match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group())
    except ValueError:
        return None


def _rounded(value: float | None) -> float | None:
    return round(value, 4) if value is not None else None


def _period(value: Any) -> tuple[int, int] | None:
    """识别常见的 2026-03-31、2026/03/31、2026年3月31日等报告期。"""
    text = str(value or "")
    compact = _COMPACT_PERIOD_RE.fullmatch(re.sub(r"\s+", "", text))
    if compact:
        return int(compact.group(1)), int(compact.group(2))
    match = _PERIOD_RE.search(text)
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    return (year, month) if month in {3, 6, 9, 12} else None


def _row_period(row: dict[str, Any]) -> tuple[int, int] | None:
    """兼容行情源中并存的“报告期”和“报告日”字段。"""
    return _period(row.get("报告期") or row.get("报告日"))


def _period_label(value: tuple[int, int] | None) -> str | None:
    if not value:
        return None
    year, month = value
    return f"{year}Q{month // 3}"


def _records(data: Any, section: str) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    payload = data.get(section)
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return [item for item in payload["data"] if isinstance(item, dict)]
    return []


def _field(row: dict[str, Any], aliases: Iterable[str]) -> float | None:
    for name in aliases:
        if name in row:
            parsed = _number(row[name])
            if parsed is not None:
                return parsed
    return None


def _latest_and_change(rows: list[dict[str, Any]], aliases: Iterable[str]) -> dict[str, Any]:
    """按报告期选最新两期指标，输出值与变化量；无可比期时不臆造变化。"""
    values: list[tuple[tuple[int, int], float]] = []
    for row in rows:
        parsed_period = _row_period(row)
        value = _field(row, aliases)
        if parsed_period and value is not None:
            values.append((parsed_period, value))
    values.sort(reverse=True)
    latest = values[0] if values else None
    previous = values[1] if len(values) > 1 else None
    change = latest[1] - previous[1] if latest and previous else None
    return {
        "value": _rounded(latest[1]) if latest else None,
        "change": _rounded(change),
        "period": _period_label(latest[0]) if latest else None,
    }


def _ratio_metric(ratios: dict[str, Any], indicators: list[dict[str, Any]], aliases: Iterable[str]) -> dict[str, Any]:
    value = _latest_and_change(indicators, aliases)
    if value["value"] is not None:
        return value
    for name in aliases:
        parsed = _number(ratios.get(name))
        if parsed is not None:
            return {"value": _rounded(parsed), "change": None, "period": ratios.get("报告期")}
    return {"value": None, "change": None, "period": None}


def _statement_quarters(rows: list[dict[str, Any]], field_aliases: Iterable[str]) -> dict[tuple[int, int], float]:
    """将 A 股累计披露数还原为单季数。

    一季报直接采用；中报、三季报和年报分别减去同年上一累计报告期。若缺少
    上一期累计值，宁可不计算，避免把累计值误传成单季值。
    """
    cumulative: dict[tuple[int, int], float] = {}
    for row in rows:
        parsed_period = _row_period(row)
        value = _field(row, field_aliases)
        if parsed_period and value is not None:
            cumulative[parsed_period] = value

    quarters: dict[tuple[int, int], float] = {}
    for (year, month), value in cumulative.items():
        if month == 3:
            quarters[(year, month)] = value
            continue
        previous = cumulative.get((year, month - 3))
        if previous is not None:
            quarters[(year, month)] = value - previous
    return quarters


def _growth(current: float | None, comparison: float | None) -> float | None:
    if current is None or comparison is None or comparison == 0:
        return None
    return _rounded((current / abs(comparison) - 1) * 100)


def _quarterly_series(income_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    revenue = _statement_quarters(income_rows, ("营业总收入", "营业收入"))
    profit = _statement_quarters(income_rows, ("归属于母公司所有者的净利润", "归属于母公司股东的净利润", "净利润"))
    periods = sorted(set(revenue) | set(profit), reverse=True)
    rows: list[dict[str, Any]] = []
    for period in periods[:8]:
        year, month = period
        previous_quarter = (year, month - 3) if month > 3 else (year - 1, 12)
        previous_year = (year - 1, month)
        current_revenue, current_profit = revenue.get(period), profit.get(period)
        rows.append({
            "period": _period_label(period),
            "revenue": _rounded(current_revenue),
            "revenue_yoy": _growth(current_revenue, revenue.get(previous_year)),
            "revenue_qoq": _growth(current_revenue, revenue.get(previous_quarter)),
            "net_profit": _rounded(current_profit),
            "net_profit_yoy": _growth(current_profit, profit.get(previous_year)),
            "net_profit_qoq": _growth(current_profit, profit.get(previous_quarter)),
        })
    latest = rows[0] if rows else {}
    return rows, latest


def _trend(values: list[float | None]) -> str:
    available = [value for value in values if value is not None]
    if len(available) < 4:
        return "数据不足"
    changes = [later - earlier for earlier, later in zip(available[1:], available)]
    if all(change > 0 for change in changes):
        return "连续改善"
    if all(change < 0 for change in changes):
        return "连续走弱"
    return "存在波动"


def _signal_from_growth(revenue_yoy: float | None, profit_yoy: float | None) -> str:
    if revenue_yoy is None or profit_yoy is None:
        return "数据不足"
    if revenue_yoy > 0 and profit_yoy > 0:
        return "正向：营收与利润同比均为正"
    if revenue_yoy < 0 and profit_yoy < 0:
        return "负向：营收与利润同比均为负"
    return "中性：营收与利润同比方向不一致"


def _cashflow(cash_rows: list[dict[str, Any]], income_rows: list[dict[str, Any]]) -> dict[str, Any]:
    operating = _statement_quarters(cash_rows, ("经营活动产生的现金流量净额",))
    profits = _statement_quarters(income_rows, ("归属于母公司所有者的净利润", "归属于母公司股东的净利润", "净利润"))
    periods = sorted(set(operating) | set(profits), reverse=True)
    latest_period = periods[0] if periods else None
    value = operating.get(latest_period) if latest_period else None
    profit = profits.get(latest_period) if latest_period else None
    prior_year = (latest_period[0] - 1, latest_period[1]) if latest_period else None
    coverage = _rounded(value / profit) if value is not None and profit is not None and profit > 0 else None
    if value is None or profit is None:
        match = "数据不足"
    elif profit <= 0:
        match = "净利润非正，不适用现金流/净利润比值"
    elif coverage is not None and coverage >= 1:
        match = "经营现金流覆盖当期净利润"
    elif coverage is not None and coverage >= 0:
        match = "经营现金流未完全覆盖当期净利润"
    else:
        match = "经营现金流为负且净利润为正"
    signal = "数据不足"
    if coverage is not None:
        signal = "正向：经营现金流覆盖利润" if coverage >= 1 else "需观察：经营现金流未完全覆盖利润"
    elif value is not None and profit is not None and value < 0 < profit:
        signal = "负向：经营现金流为负而净利润为正"
    return {
        "operating_cashflow": _rounded(value),
        "operating_cashflow_yoy": _growth(value, operating.get(prior_year) if prior_year else None),
        "cfo_to_net_profit": coverage,
        "profit_cash_match": match,
        "signal": signal,
        "latest_period": _period_label(latest_period),
        "negative_cash_positive_profit": bool(value is not None and profit is not None and value < 0 < profit),
    }


def _balance_metrics(rows: list[dict[str, Any]], ratios: dict[str, Any], indicators: list[dict[str, Any]]) -> dict[str, Any]:
    debt_to_asset = _ratio_metric(ratios, indicators, ("资产负债率",))
    current_ratio = _ratio_metric(ratios, indicators, ("流动比率",))
    quick_ratio = _ratio_metric(ratios, indicators, ("速动比率",))
    ordered = sorted(
        ((parsed, row) for row in rows if (parsed := _row_period(row)) is not None),
        reverse=True,
    )

    def debt_value(row: dict[str, Any]) -> float | None:
        parts = (
            _field(row, ("短期借款",)),
            _field(row, ("一年内到期的非流动负债",)),
            _field(row, ("长期借款",)),
            _field(row, ("应付债券",)),
        )
        values = [value for value in parts if value is not None]
        return sum(values) if values else None

    latest_debt = debt_value(ordered[0][1]) if ordered else None
    previous_debt = debt_value(ordered[1][1]) if len(ordered) > 1 else None
    return {
        "debt_to_asset": debt_to_asset["value"],
        "debt_to_asset_change": debt_to_asset["change"],
        "current_ratio": current_ratio["value"],
        "quick_ratio": quick_ratio["value"],
        "interest_bearing_debt": _rounded(latest_debt),
        "interest_bearing_debt_change": _rounded(latest_debt - previous_debt) if latest_debt is not None and previous_debt is not None else None,
        "short_term_debt_flag": "未设置跨行业统一阈值；仅展示后端计算值",
        "signal": "数据不足" if debt_to_asset["value"] is None else "已提供负债与流动性指标，需结合行业口径解释",
    }


def build_fundamental_prompt_context(context: dict[str, Any]) -> dict[str, Any]:
    """构造 ``stock.fundamental`` 的可读、可复算输入上下文。"""
    financial = context.get("financial_data") if isinstance(context.get("financial_data"), dict) else {}
    quarterly = context.get("quarterly_data") if isinstance(context.get("quarterly_data"), dict) else {}
    ratios = financial.get("financial_ratios") if isinstance(financial.get("financial_ratios"), dict) else {}
    indicators = _records(quarterly, "financial_indicators")
    income_rows = _records(quarterly, "income_statement")
    cash_rows = _records(quarterly, "cash_flow")
    balance_rows = _records(quarterly, "balance_sheet")

    profitability = {
        "roe": _ratio_metric(ratios, indicators, ("净资产收益率(ROE)", "净资产收益率ROE", "ROE")),
        "roa": _ratio_metric(ratios, indicators, ("总资产报酬率(ROA)", "总资产收益率ROA", "ROA")),
        "gross_margin": _ratio_metric(ratios, indicators, ("销售毛利率", "毛利率")),
        "net_margin": _ratio_metric(ratios, indicators, ("销售净利率", "净利率")),
    }
    available_profitability = [item["value"] for item in profitability.values() if item["value"] is not None]
    profitability["signal"] = "已取得部分盈利能力指标" if available_profitability else "数据不足"

    quarterly_series, latest_quarter = _quarterly_series(income_rows)
    earnings = {
        "latest_quarter": latest_quarter,
        "quarterly_series": quarterly_series[:4],
        "revenue_trend_4q": _trend([row.get("revenue") for row in quarterly_series[:4]][::-1]),
        "profit_trend_4q": _trend([row.get("net_profit") for row in quarterly_series[:4]][::-1]),
        "anomaly_flags": [],
        "signal": _signal_from_growth(latest_quarter.get("revenue_yoy"), latest_quarter.get("net_profit_yoy")),
    }
    cashflow = _cashflow(cash_rows, income_rows)
    balance_sheet = _balance_metrics(balance_rows, ratios, indicators)

    has_financial = bool(ratios or indicators)
    has_quarterly = bool(income_rows and cash_rows and balance_rows)
    data_quality = "ready" if has_financial and has_quarterly else "partial"
    limitations: list[str] = []
    if not has_financial:
        limitations.append("未取得可用的财务指标数据")
    if not income_rows:
        limitations.append("未取得可用的利润表数据")
    if not cash_rows:
        limitations.append("未取得可用的现金流量表数据")
    if not balance_rows:
        limitations.append("未取得可用的资产负债表数据")
    limitations.append("利润表与现金流量表按 A 股累计披露口径还原单季；缺少上一累计期时不计算单季值")
    limitations.append("未接入行业可比阈值，负债与流动性不做跨行业自动优劣判断")

    hard_risk_flags: list[str] = []
    if cashflow["negative_cash_positive_profit"]:
        hard_risk_flags.append("当期经营现金流为负而净利润为正，必须作为现金流风险写入结论")

    if data_quality != "ready":
        allowed_statuses = ["insufficient"]
    elif hard_risk_flags:
        allowed_statuses = ["neutral", "oppose"]
    else:
        allowed_statuses = ["support", "neutral", "oppose"]

    watch_conditions: list[str] = []
    if cashflow["cfo_to_net_profit"] is not None and cashflow["cfo_to_net_profit"] < 1:
        watch_conditions.append("下一期经营现金流对净利润的覆盖是否改善")
    if earnings["signal"] == "中性：营收与利润同比方向不一致":
        watch_conditions.append("下一期营收与利润同比方向是否重新一致")
    if not watch_conditions:
        watch_conditions.append("下一期财报是否延续当前收入、利润与现金流趋势")

    time_context = context.get("research_context") if isinstance(context.get("research_context"), dict) else {}
    latest_period = ratios.get("报告期") or (latest_quarter.get("period") if latest_quarter else None) or "未取得"
    return {
        "stock": context.get("stock_info") or {},
        "meta": {
            "as_of": time_context.get("as_of", "未声明"),
            "latest_report_period": latest_period,
            "financial_source": "AkShare 财务摘要",
            "quarterly_source": "AkShare 调用新浪财务季度报表",
            "currency_unit": "保留数据源原始单位，未跨来源换算",
            "data_quality": data_quality,
            "quality_notes": limitations,
        },
        "guardrails": {
            "allowed_statuses": allowed_statuses,
            "hard_risk_flags": hard_risk_flags,
            "watch_conditions": watch_conditions,
        },
        "profitability": profitability,
        "earnings": earnings,
        "cashflow": cashflow,
        "balance_sheet": balance_sheet,
    }
