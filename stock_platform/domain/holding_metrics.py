"""确定性计算持仓快照与建仓以来的价格趋势。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
        return parsed if parsed == parsed else None
    except (TypeError, ValueError):
        return None


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        try:
            return date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return None


def _closes(stock_data: Any) -> list[tuple[date | None, float]]:
    if not hasattr(stock_data, "iterrows"):
        return []
    result: list[tuple[date | None, float]] = []
    try:
        for index, row in stock_data.iterrows():
            close = _number(row.get("Close"))
            if close is not None and close > 0:
                result.append((_date(index), close))
    except (AttributeError, TypeError):
        return []
    return result


def build_position_snapshot(*, stock_info: dict[str, Any], holding_context: dict[str, Any], as_of: date | None = None) -> dict[str, Any]:
    cost = _number(holding_context.get("cost_price"))
    quantity = _number(holding_context.get("quantity"))
    current = _number(stock_info.get("current_price"))
    total_cost = cost * quantity if cost is not None and quantity is not None else None
    market_value = current * quantity if current is not None and quantity is not None else None
    pnl = market_value - total_cost if market_value is not None and total_cost is not None else None
    pnl_pct = pnl / total_cost * 100 if pnl is not None and total_cost else None
    opened = _date(holding_context.get("opened_at"))
    today = as_of or date.today()
    return {
        "opened_at": opened.isoformat() if opened else holding_context.get("opened_at"),
        "holding_days": max(0, (today - opened).days) if opened else None,
        "cost_price": round(cost, 4) if cost is not None else None,
        "quantity": int(quantity) if quantity is not None else None,
        "total_cost": round(total_cost, 2) if total_cost is not None else None,
        "current_price": round(current, 4) if current is not None else None,
        "market_value": round(market_value, 2) if market_value is not None else None,
        "unrealized_pnl": round(pnl, 2) if pnl is not None else None,
        "unrealized_pnl_percent": round(pnl_pct, 2) if pnl_pct is not None else None,
        "calculation_note": "持仓总成本=成本价×持仓数量；浮动盈亏未计手续费、税费和分红。",
    }


def build_price_trend(*, stock_data: Any, holding_context: dict[str, Any], stock_info: dict[str, Any], previous_review: dict[str, Any] | None = None) -> dict[str, Any]:
    rows = _closes(stock_data)
    opened = _date(holding_context.get("opened_at"))
    since_entry = [(when, close) for when, close in rows if opened is None or when is None or when >= opened]
    series = [close for _, close in since_entry]
    current = _number(stock_info.get("current_price")) or (series[-1] if series else None)
    entry_reference = series[0] if series else None
    change_entry = (current / entry_reference - 1) * 100 if current and entry_reference else None
    high = max(series) if series else None
    low = min(series) if series else None
    peak = series[0] if series else None
    max_drawdown = 0.0
    for value in series:
        peak = max(peak or value, value)
        if peak:
            max_drawdown = min(max_drawdown, (value / peak - 1) * 100)
    previous_price = _number((previous_review or {}).get("current_price"))
    change_last = (current / previous_price - 1) * 100 if current and previous_price else None
    recent = series[-20:]
    short = sum(recent[-5:]) / len(recent[-5:]) if recent[-5:] else None
    long = sum(recent) / len(recent) if recent else None
    if short is None or long is None:
        direction = "数据不足"
    elif short > long * 1.01:
        direction = "震荡偏强"
    elif short < long * 0.99:
        direction = "震荡偏弱"
    else:
        direction = "震荡整理"
    return {
        "direction": direction,
        "entry_reference_price": round(entry_reference, 4) if entry_reference is not None else None,
        "change_since_entry_pct": round(change_entry, 2) if change_entry is not None else None,
        "change_since_last_review_pct": round(change_last, 2) if change_last is not None else None,
        "highest_price_since_entry": round(high, 4) if high is not None else None,
        "lowest_price_since_entry": round(low, 4) if low is not None else None,
        "max_drawdown_since_entry_pct": round(max_drawdown, 2),
        "observations": len(series),
        "trend_summary": f"建仓以来价格{direction}，基于已取得的{len(series)}个行情点；趋势描述不等同于买卖指令。",
    }
