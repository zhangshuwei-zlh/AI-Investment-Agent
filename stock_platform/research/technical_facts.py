"""技术岗位的确定性事实计算。

行情指标、近期高低点、均线方向、量能相对强弱和波动状态都应在后端计算。
模型只基于这些事实判断技术结构是否得到确认，以及应等待什么条件。
"""

from __future__ import annotations

from typing import Any


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
        return parsed if parsed == parsed else None
    except (TypeError, ValueError):
        return None


def _round(value: float | None) -> float | None:
    return round(value, 4) if value is not None else None


def _values(stock_data: Any, column: str) -> list[float | None]:
    if not hasattr(stock_data, "__getitem__"):
        return []
    try:
        return [_number(value) for value in stock_data[column].tolist()]
    except (KeyError, AttributeError, TypeError):
        return []


def _latest(values: list[float | None]) -> float | None:
    return next((value for value in reversed(values) if value is not None), None)


def _mean(values: list[float | None]) -> float | None:
    usable = [value for value in values if value is not None]
    return sum(usable) / len(usable) if usable else None


def _slope(values: list[float | None], days: int = 5) -> str:
    current = _latest(values)
    if current is None or len(values) <= days:
        return "未计算"
    previous = values[-(days + 1)]
    if previous is None or previous == 0:
        return "未计算"
    change = (current / previous - 1) * 100
    if change > 0.2:
        return "向上"
    if change < -0.2:
        return "向下"
    return "走平"


def _recent_swings(highs: list[float | None], lows: list[float | None]) -> tuple[list[float], list[float]]:
    """寻找已被后续两天确认的局部高低点，避免把当天价格误当成 swing point。"""
    high_points: list[float] = []
    low_points: list[float] = []
    start = max(2, len(highs) - 90)
    for index in range(start, max(start, len(highs) - 2)):
        high, low = highs[index], lows[index]
        nearby_highs = highs[index - 2:index + 3]
        nearby_lows = lows[index - 2:index + 3]
        if high is not None and all(value is not None for value in nearby_highs) and high == max(nearby_highs):
            high_points.append(high)
        if low is not None and all(value is not None for value in nearby_lows) and low == min(nearby_lows):
            low_points.append(low)
    return high_points[-2:], low_points[-2:]


def _structure(highs: list[float | None], lows: list[float | None], close: float | None, volume_ratio: float | None) -> dict[str, Any]:
    swing_highs, swing_lows = _recent_swings(highs, lows)
    high_20 = max([value for value in highs[-20:] if value is not None], default=None)
    low_20 = min([value for value in lows[-20:] if value is not None], default=None)
    high_60 = max([value for value in highs[-60:] if value is not None], default=None)
    low_60 = min([value for value in lows[-60:] if value is not None], default=None)
    previous_high_20 = max([value for value in highs[-21:-1] if value is not None], default=None)
    previous_low_20 = min([value for value in lows[-21:-1] if value is not None], default=None)

    flag = "unavailable"
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        if swing_highs[-1] > swing_highs[-2] and swing_lows[-1] > swing_lows[-2]:
            flag = "uptrend"
        elif swing_highs[-1] < swing_highs[-2] and swing_lows[-1] < swing_lows[-2]:
            flag = "downtrend"
        else:
            flag = "range"
    elif high_20 is not None and low_20 is not None:
        flag = "range"

    breakout = "未计算"
    if close is not None and previous_high_20 is not None and previous_low_20 is not None:
        if close > previous_high_20:
            breakout = "向上突破20日区间"
            flag = "breakout_attempt"
        elif close < previous_low_20:
            breakout = "向下跌破20日区间"
            flag = "breakdown_attempt"
        elif close >= previous_high_20 * 0.995:
            breakout = "接近20日区间上沿"
        elif close <= previous_low_20 * 1.005:
            breakout = "接近20日区间下沿"
        else:
            breakout = "仍在20日区间内"

    support = swing_lows[-1] if swing_lows else low_20
    resistance = swing_highs[-1] if swing_highs else high_20
    return {
        "current_price": _round(close),
        "recent_swing_high": _round(swing_highs[-1]) if swing_highs else None,
        "recent_swing_low": _round(swing_lows[-1]) if swing_lows else None,
        "high_20d": _round(high_20), "low_20d": _round(low_20),
        "previous_high_20d": _round(previous_high_20), "previous_low_20d": _round(previous_low_20),
        "high_60d": _round(high_60), "low_60d": _round(low_60),
        "structure_flag": flag,
        "breakout_flag": breakout,
        "support_zone": _round(support),
        "resistance_zone": _round(resistance),
        "volume_ratio": volume_ratio,
    }


def _entry_policy(
    structure: dict[str, Any], trend: dict[str, Any], volume: dict[str, Any], volatility: dict[str, Any],
) -> dict[str, Any]:
    """从已验证技术事实生成介入形态，而非把任意均线拼成“买入区间”。

    ``eligible`` 只在明确的突破确认或上升趋势回踩同时满足时出现。其他
    情形只提供观察/确认条件，避免页面把宽泛价格带误解为可直接买入区域。
    """
    current = _number(structure.get("current_price"))
    ma20 = _number(trend.get("ma20"))
    atr = _number(volatility.get("atr14"))
    volume_ratio = _number(volume.get("volume_vs_avg_20d"))
    trend_strong = trend.get("trend_flag") == "偏强"
    active_volume = volume_ratio is not None and volume_ratio >= 1.2
    breakout = structure.get("breakout_flag") == "向上突破20日区间"
    breakout_level = _number(structure.get("previous_high_20d"))

    base = {
        "current_price": _round(current),
        "setup_type": "none",
        "status": "not_ready",
        "conclusion": "当前没有满足规则的技术介入形态，暂不生成关注区间。",
        "rules_met": [],
        "rules_unmet": [],
        "watch_zone": None,
        "confirmation": "等待趋势、价格结构和成交活跃度形成一致确认。",
        "invalidation": "跌破最近确认的关键支撑后无法收回时，重新评估技术结构。",
        "rule_source": "后端技术规则（非模型生成）",
    }
    if current is None or ma20 is None or atr is None or volume_ratio is None:
        return {
            **base,
            "status": "insufficient",
            "conclusion": "关键趋势、波动或成交数据不足，暂不判断是否具备介入形态。",
            "rules_unmet": ["缺少完成技术形态判断所需的价格、均线、ATR 或成交数据"],
        }

    # 突破：必须有价格突破、趋势偏强和放量三项同时成立。观察带仅围绕
    # 已突破的前 20 日高点，并按半个 ATR（上限 1%）给出回踩缓冲。
    if breakout and trend_strong and active_volume and breakout_level is not None:
        buffer = min(atr * 0.5, breakout_level * 0.01)
        low, high = breakout_level - buffer, breakout_level + buffer
        return {
            **base,
            "setup_type": "breakout_confirmation",
            "status": "eligible",
            "conclusion": "已满足放量突破确认规则；只关注突破位附近回踩后的承接，不把上涨过程视为追高理由。",
            "rules_met": ["收盘向上突破前20日区间", "价格、MA20、MA60构成偏强趋势", "成交量不少于20日均量的1.2倍"],
            "watch_zone": {"low": _round(low), "high": _round(high), "basis": "前20日高点 ± min(0.5×ATR14, 1%)"},
            "confirmation": f"回踩 {_round(low)}–{_round(high)} 区域后保持在突破位上方，且成交不明显萎缩。",
            "invalidation": f"跌回前20日高点 {_round(breakout_level)} 下方且无法收回时，突破形态失效。",
        }

    # 回踩：只允许在完整上升趋势中、价格接近 MA20（±0.5 ATR）时形成
    # 观察带；若价格处于明显下行或横盘，则不把 MA20 当作买入依据。
    near_ma20 = abs(current - ma20) <= atr * 0.5
    if trend_strong and near_ma20:
        low, high = ma20 - atr * 0.5, ma20 + atr * 0.5
        return {
            **base,
            "setup_type": "pullback_in_uptrend",
            "status": "eligible",
            "conclusion": "价格在偏强趋势中回踩 MA20 附近，可作为技术观察带；仍需等待止跌或成交改善确认。",
            "rules_met": ["价格、MA20、MA60构成偏强趋势", "价格位于 MA20 的 ±0.5×ATR 范围内"],
            "rules_unmet": [] if active_volume else ["成交量尚未达到放量确认标准"],
            "watch_zone": {"low": _round(low), "high": _round(high), "basis": "MA20 ± 0.5×ATR14"},
            "confirmation": f"在 {_round(low)}–{_round(high)} 区域止跌，并出现成交改善或重新走强。",
            "invalidation": f"跌破 {_round(ma20 - atr)} 后无法收回时，回踩形态失效。",
        }

    unmet = []
    if not trend_strong:
        unmet.append("尚未形成价格、MA20、MA60同步偏强的趋势")
    if breakout and not active_volume:
        unmet.append("突破未获得至少1.2倍20日均量的成交确认")
    elif not breakout:
        unmet.append("未出现经确认的20日区间向上突破")
    return {**base, "status": "watch" if breakout or trend_strong else "not_ready", "rules_unmet": unmet}


def _trend(indicators: dict[str, Any], stock_data: Any) -> dict[str, Any]:
    ma20_series = _values(stock_data, "MA20")
    ma60_series = _values(stock_data, "MA60")
    close = _number(indicators.get("price"))
    ma20, ma60 = _number(indicators.get("ma20")), _number(indicators.get("ma60"))
    slope20, slope60 = _slope(ma20_series), _slope(ma60_series)
    flag = "未计算"
    if None not in (close, ma20, ma60):
        if close > ma20 > ma60 and slope20 == "向上" and slope60 == "向上":
            flag = "偏强"
        elif close < ma20 < ma60 and slope20 == "向下" and slope60 == "向下":
            flag = "偏弱"
        else:
            flag = "中性或等待确认"
    return {
        "ma5": _round(_number(indicators.get("ma5"))),
        "ma10": _round(_number(indicators.get("ma10"))),
        "ma20": _round(ma20), "ma60": _round(ma60),
        "ma20_slope": slope20, "ma60_slope": slope60, "trend_flag": flag,
    }


def _volume(stock_data: Any, close: float | None) -> dict[str, Any]:
    volumes = _values(stock_data, "Volume")
    closes = _values(stock_data, "Close")
    current = _latest(volumes)
    average20 = _mean(volumes[-20:])
    relative = current / average20 if current is not None and average20 not in {None, 0} else None
    previous_close = closes[-2] if len(closes) > 1 else None
    relation = "未计算"
    if close is not None and previous_close is not None and relative is not None:
        if close > previous_close and relative >= 1.2:
            relation = "上涨且成交活跃"
        elif close > previous_close:
            relation = "上涨但成交未明显放大"
        elif close < previous_close and relative >= 1.2:
            relation = "下跌且成交活跃"
        else:
            relation = "下跌但成交未明显放大"
    state = "未计算" if relative is None else ("成交活跃" if relative >= 1.2 else "成交一般" if relative >= 0.8 else "成交偏低")
    return {
        "current_volume": _round(current), "avg_volume_20d": _round(average20),
        "volume_vs_avg_20d": _round(relative), "volume_state": state,
        "price_volume_state": relation,
    }


def _momentum(indicators: dict[str, Any], stock_data: Any) -> dict[str, Any]:
    histogram = _number(indicators.get("macd_histogram"))
    hist_series = _values(stock_data, "MACD_histogram")
    previous = hist_series[-2] if len(hist_series) > 1 else None
    hist_change = _round(histogram - previous) if histogram is not None and previous is not None else None
    rsi = _number(indicators.get("rsi"))
    rsi_state = "未计算" if rsi is None else ("偏高" if rsi >= 70 else "偏低" if rsi <= 30 else "中性")
    signal = "未计算"
    if histogram is not None and hist_change is not None:
        signal = "动能增强" if histogram > 0 and hist_change > 0 else "动能减弱" if histogram < 0 and hist_change < 0 else "动能待确认"
    return {
        "rsi": _round(rsi), "rsi_state": rsi_state,
        "macd": _round(_number(indicators.get("macd"))),
        "macd_signal": _round(_number(indicators.get("macd_signal"))),
        "macd_histogram": _round(histogram), "macd_histogram_change": hist_change,
        "k_value": _round(_number(indicators.get("k_value"))),
        "d_value": _round(_number(indicators.get("d_value"))),
        "j_value": _round(_number(indicators.get("j_value"))),
        "divergence": "未计算（当前未启用背离识别规则）", "signal": signal,
    }


def _volatility(indicators: dict[str, Any], stock_data: Any) -> dict[str, Any]:
    price = _number(indicators.get("price"))
    atr = _number(indicators.get("atr14"))
    width_series = _values(stock_data, "BB_width")
    width = _number(indicators.get("bb_width"))
    previous_width = width_series[-6] if len(width_series) > 5 else None
    width_state = "未计算"
    if width is not None and previous_width not in {None, 0}:
        ratio = width / previous_width - 1
        width_state = "波动扩大" if ratio > 0.1 else "波动收缩" if ratio < -0.1 else "波动稳定"
    return {
        "atr14": _round(atr), "atr_percent": _round(atr / price * 100) if atr is not None and price not in {None, 0} else None,
        "bb_upper": _round(_number(indicators.get("bb_upper"))),
        "bb_middle": _round(_number(indicators.get("bb_middle"))),
        "bb_lower": _round(_number(indicators.get("bb_lower"))),
        "bb_width_state": width_state,
    }


def _series(stock_data: Any) -> list[dict[str, Any]]:
    if not hasattr(stock_data, "tail") or not hasattr(stock_data, "iterrows"):
        return []
    result: list[dict[str, Any]] = []
    for index, row in stock_data.tail(240).iterrows():
        result.append({
            "date": str(index)[:10], "open": _number(row.get("Open", row.get("open"))),
            "high": _number(row.get("High", row.get("high"))), "low": _number(row.get("Low", row.get("low"))),
            "close": _number(row.get("Close", row.get("close"))), "volume": _number(row.get("Volume", row.get("volume"))),
        })
    return result


def build_technical_prompt_context(context: dict[str, Any]) -> dict[str, Any]:
    stock_data = context.get("stock_data")
    indicators = context.get("indicators") if isinstance(context.get("indicators"), dict) else {}
    close = _number(indicators.get("price"))
    volume = _volume(stock_data, close)
    structure = _structure(_values(stock_data, "High"), _values(stock_data, "Low"), close, volume["volume_vs_avg_20d"])
    trend = _trend(indicators, stock_data)
    momentum = _momentum(indicators, stock_data)
    volatility = _volatility(indicators, stock_data)
    entry_policy = _entry_policy(structure, trend, volume, volatility)
    enough_data = len(_values(stock_data, "Close")) >= 60 and close is not None
    quality = "ready" if enough_data else "partial"
    notes = [] if enough_data else ["近一年日线或关键技术指标不足，无法完成完整趋势判断"]
    notes.extend([
        "当前成交量相对20日平均成交量，不是盘中同时间段量比",
        "背离识别规则尚未启用；未计算不代表不存在背离",
    ])
    time_context = context.get("research_context") if isinstance(context.get("research_context"), dict) else {}
    return {
        "stock": context.get("stock_info") or {},
        "meta": {
            "as_of": time_context.get("as_of", "未声明"), "timeframe": "daily", "lookback": "近一年日线（最多240个交易日）",
            "data_quality": quality, "quality_notes": notes,
        },
        "guardrails": {"allowed_statuses": ["strong", "constructive", "neutral", "weak"] if enough_data else ["insufficient"], "hard_risk_flags": []},
        "structure": structure, "trend": trend, "volume": volume, "momentum": momentum,
        "volatility": volatility, "entry_policy": entry_policy, "technical_series": _series(stock_data),
    }
