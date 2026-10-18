"""将一次研究实际使用的数据压缩为可展示、可追溯的短期快照。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import prompts


ANALYST_PROMPTS = {
    "technical": "stock.technical",
    "fundamental": "stock.fundamental",
    "fund_flow": "stock.fund_flow",
    "sentiment": "stock.sentiment",
    "news": "stock.news",
}


def _number(value: Any) -> float | None:
    try:
        if value is None:
            return None
        parsed = float(value)
        return parsed if parsed == parsed else None
    except (TypeError, ValueError):
        return None


def to_json_value(value: Any, *, depth: int = 0) -> Any:
    """安全压缩第三方数据源对象，避免把整个 DataFrame/响应塞入会话库。"""
    if depth > 5:
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return to_json_value(item(), depth=depth + 1)
        except (ValueError, TypeError):
            pass
    if hasattr(value, "to_dict") and hasattr(value, "tail"):
        try:
            return [to_json_value(row, depth=depth + 1) for row in value.tail(40).to_dict("records")]
        except (ValueError, TypeError, AttributeError):
            pass
    if isinstance(value, dict):
        return {str(key): to_json_value(item, depth=depth + 1) for key, item in list(value.items())[:80]}
    if isinstance(value, (list, tuple, set)):
        return [to_json_value(item, depth=depth + 1) for item in list(value)[:80]]
    return str(value)


def chart_points(stock_data: Any, *, symbol: str, period: str) -> dict[str, Any]:
    """从本轮已获取的行情生成前端 K 线契约，不再触发二次网络请求。"""
    points: list[dict[str, Any]] = []
    if hasattr(stock_data, "tail") and hasattr(stock_data, "iterrows"):
        for index, row in stock_data.tail(180).iterrows():
            close = _number(row.get("Close"))
            if close is None:
                continue
            points.append({
                "date": str(index)[:10],
                "open": _number(row.get("Open")),
                "high": _number(row.get("High")),
                "low": _number(row.get("Low")),
                "close": close,
                "volume": _number(row.get("Volume")),
                "ma5": _number(row.get("MA5")),
                "ma20": _number(row.get("MA20")),
            })
    return {"symbol": symbol, "period": period, "points": points}


def _source(tool_result: Any, label: str) -> dict[str, Any]:
    def read(name: str, default: Any = None) -> Any:
        return tool_result.get(name, default) if isinstance(tool_result, dict) else getattr(tool_result, name, default)

    evidence = read("evidence", []) or []
    success = bool(read("success", False) and read("data") is not None)
    quality = read("quality", "unknown")
    data = read("data")
    # 部分旧采集器会返回一个结构正确但 data_success=False 的 payload。
    # 它不能被前端标成“可用”，更不能与“查询成功且零结果”混为一谈。
    if not success:
        status = "failed"
    elif isinstance(data, dict) and data.get("data_success") is False:
        status = "unverified"
    else:
        status = quality if quality in {"partial", "degraded"} else "available"
    return {
        "label": label,
        "source": read("source", "unknown"),
        "fetched_at": read("fetched_at"),
        "quality": quality,
        "status": status,
        "available": success,
        "error": read("error") or (data.get("error") if isinstance(data, dict) else None),
        "evidence_ids": [
            item.get("evidence_id") if isinstance(item, dict) else item.evidence_id
            for item in evidence
            if (item.get("evidence_id") if isinstance(item, dict) else getattr(item, "evidence_id", None))
        ],
    }


def _result_data(result: Any) -> Any:
    return result.get("data") if isinstance(result, dict) else getattr(result, "data", None)


def _result_value(result: Any, name: str, default: Any = None) -> Any:
    return result.get(name, default) if isinstance(result, dict) else getattr(result, name, default)


def _evidence_ledger(tool_results: dict[str, Any]) -> list[dict[str, Any]]:
    """生成轻量、可展示的证据账本；不复制工具的原始大响应。"""
    ledger: list[dict[str, Any]] = []
    for tool, result in tool_results.items():
        for evidence in _result_value(result, "evidence", []) or []:
            def read(name: str, default: Any = None) -> Any:
                return evidence.get(name, default) if isinstance(evidence, dict) else getattr(evidence, name, default)

            ledger.append({
                "evidence_id": read("evidence_id"),
                "tool": tool,
                "source": read("source") or _result_value(result, "source", "unknown"),
                "description": read("description"),
                "reference": read("reference"),
                "fetched_at": read("fetched_at") or _result_value(result, "fetched_at"),
                "data_period": read("data_period"),
                "quality": read("quality") or _result_value(result, "quality", "unknown"),
                "freshness": read("freshness", "unknown"),
                "status": "available" if _result_value(result, "success", False) else "failed",
            })
    return [item for item in ledger if item.get("evidence_id")]


def build_research_snapshot(
    *,
    symbol: str,
    period: str,
    stock_info: dict[str, Any],
    stock_data: Any,
    indicators: dict[str, Any],
    snapshot_result: Any,
    financial_result: Any,
    quarterly_result: Any,
    fund_flow_result: Any,
    sentiment_result: Any,
    news_result: Any,
    risk_result: Any,
    enabled_analysts: dict[str, bool],
    research_mode: str = "standard",
    research_context: dict[str, Any] | None = None,
    research_coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建按用户决策问题组织的四组证据快照。"""
    captured_at = _result_value(snapshot_result, "fetched_at") or datetime.now().isoformat(timespec="seconds")
    active_prompt_names = [
        prompt_name for analyst, prompt_name in ANALYST_PROMPTS.items()
        if enabled_analysts.get(analyst, True)
    ]
    # 两位以上分析师才会进入交叉质询与回应修正阶段。
    if len(active_prompt_names) > 1:
        active_prompt_names.extend(("stock.cross_challenge", "stock.revision", "stock.risk_review"))

    all_tool_results = {
        "get_stock_snapshot": snapshot_result,
        "get_financial_data": financial_result,
        "get_quarterly_reports": quarterly_result,
        "get_fund_flow": fund_flow_result,
        "get_market_sentiment": sentiment_result,
        "get_stock_news": news_result,
        "get_risk_data": risk_result,
    }
    return {
        "version": 4,
        "captured_at": captured_at,
        "symbol": symbol,
        "period": period,
        "research_mode": research_mode,
        "research_context": to_json_value(research_context or {}),
        "research_coverage": to_json_value(research_coverage or {}),
        "evidence_ledger": _evidence_ledger(all_tool_results),
        "prompt_versions": {
            prompt_name: prompts.load(prompt_name).get("version")
            for prompt_name in active_prompt_names
        },
        "coverage": {
            "market": _source(snapshot_result, "行情与技术"),
            "value_financial": _source(financial_result, "财务数据"),
            "value_quarterly": _source(quarterly_result, "定期报告"),
            "flow": _source(fund_flow_result, "资金流"),
            "sentiment": _source(sentiment_result, "市场情绪"),
            "news": _source(news_result, "新闻与公告"),
            "risk": _source(risk_result, "风险数据"),
        },
        "sections": {
            "market": {
                "overview": to_json_value(stock_info),
                "indicators": to_json_value(indicators),
                "chart": chart_points(stock_data, symbol=symbol, period=period),
            },
            "value": {
                "overview": to_json_value({
                    key: stock_info.get(key)
                    for key in ("pe_ratio", "pb_ratio", "market_cap", "industry", "sector")
                    if stock_info.get(key) is not None
                }),
                "financial": to_json_value(_result_data(financial_result)),
                "quarterly": to_json_value(_result_data(quarterly_result)),
            },
            "flow": {
                "fund_flow": to_json_value(_result_data(fund_flow_result)),
                "sentiment": to_json_value(_result_data(sentiment_result)),
            },
            "events_risk": {
                "news": to_json_value(_result_data(news_result)),
                "risk": to_json_value(_result_data(risk_result)),
            },
        },
    }
