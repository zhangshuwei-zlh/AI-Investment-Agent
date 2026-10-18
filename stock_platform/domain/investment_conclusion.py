"""将五维共识编排成面向用户的、可执行但不过度承诺的研究结论。

这里不是第七个模型：不会重新判断股票，也不会生成脱离证据的目标价。
它只把共识结果和本次已获取的价格/技术位转换为条件化执行计划。
"""

from __future__ import annotations

from typing import Any

from stock_platform.domain.research_models import ConsensusResult


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
        return parsed if parsed == parsed else None
    except (TypeError, ValueError):
        return None


def _price(value: float | None) -> str:
    return f"{value:.2f} 元" if value is not None else "待补充"


class InvestmentConclusionComposer:
    """以确定性规则生成结论字段，避免内部共识结构泄露到用户界面。"""

    def compose(
        self,
        consensus: ConsensusResult,
        stock_info: dict[str, Any],
        indicators: dict[str, Any],
        technical_result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        current = _number(stock_info.get("current_price")) or _number(indicators.get("price"))
        ma5, ma10, ma20, ma60 = (_number(indicators.get(key)) for key in ("ma5", "ma10", "ma20", "ma60"))
        lower, upper = _number(indicators.get("bb_lower")), _number(indicators.get("bb_upper"))
        technical_entry = self._technical_entry(technical_result or {})
        protection = technical_entry["invalidation"]
        upside = upper or ma20

        distribution = consensus.distribution
        opinion_summary = "、".join(
            f"{label}{distribution.get(key, 0)}位"
            for key, label in (("bullish", "偏多"), ("neutral", "中性"), ("bearish", "偏空"), ("unknown", "未确认"))
            if distribution.get(key, 0)
        ) or "暂无有效观点"
        rationale = f"五维研判：{opinion_summary}；当前加权方向为{self._position_label(consensus.position)}，风险等级为{self._risk_label(consensus.risk_level)}。"

        common = {
            "rating": consensus.rating,
            "execution_mode": "条件观察",
            "confidence_level": round(consensus.confidence * 10, 1),
            "evidence_ids": consensus.evidence_ids,
            "consensus": consensus.to_dict(),
            "rationale": rationale,
            "risk_warning": "；".join(consensus.risk_constraints) or "未发现明确的高等级风险，但仍需核对数据来源",
            "current_price": current,
        }

        if consensus.rating == "偏空":
            return {
                **common,
                "target_price": "暂不设置上行目标",
                "operation_advice": "资金和共识方向尚未转强，当前不适合主动建立新仓位。先等待资金、价格和风险信号同步改善。",
                "entry_range": technical_entry["entry_text"],
                "take_profit": "不适用（当前不建议主动建仓）",
                "stop_loss": protection,
                "holding_period": "等待下一次数据复核后再决定",
                "position_size": "暂不建议新增仓位",
                "action_plan": [
                    "不以单日反弹替代趋势确认。",
                    technical_entry["confirmation"],
                    "等待资金流和风险事件出现一致改善信号。",
                ],
            }

        if consensus.rating == "偏多":
            return {
                **common,
                "execution_mode": "条件跟踪",
                "target_price": f"首个上行观察位 {_price(upside)}（本次技术数据）" if upside else "暂不设置价格目标",
                "operation_advice": "共识偏多，但仍应以价格确认和风险纪律为前提，避免一次性追高。",
                "entry_range": technical_entry["entry_text"],
                "take_profit": f"接近 {_price(upside)} 时分批评估，不把技术位视为保证收益" if upside else "达到个人预设收益目标后分批评估",
                "stop_loss": protection,
                "holding_period": "5–20 个交易日跟踪，关键事件后复核",
                "position_size": "以小仓跟踪为宜，确认后再评估",
                "action_plan": [
                    technical_entry["entry_text"],
                    f"上行先关注 {_price(upside)}。" if upside else "数据不足，暂不设定上行价格目标。",
                    protection,
                ],
            }

        # 中性/观察并不意味着“没有结论”，而是给出明确的等待条件和退出边界。
        return {
            **common,
            "target_price": f"上行观察位 {_price(upside)}（满足确认条件后）" if upside else "数据不足，暂不设定价格目标",
            "operation_advice": "当前分歧仍大，不主动追高。仅在价格与资金信号同时改善，或回踩关键支撑后企稳时，再重新评估。",
            "entry_range": technical_entry["entry_text"],
            "take_profit": f"若条件成立并接近 {_price(upside)}，分批评估而非追涨" if upside else "条件成立后再结合新增数据设定目标",
            "stop_loss": protection,
            "holding_period": "5–20 个交易日观察；财报或重大事件后复核",
            "position_size": "暂不主动加仓；条件满足后仅小仓跟踪",
            "action_plan": [
                technical_entry["entry_text"],
                "确认前不以单日上涨或单一指标作为加仓理由。",
                protection,
            ],
        }

    @staticmethod
    def _technical_entry(technical_result: dict[str, Any]) -> dict[str, str]:
        """读取技术岗位的受控形态结果，绝不再由均线/布林带临时拼区间。"""
        entry = technical_result.get("entry_assessment") if isinstance(technical_result, dict) else None
        if not isinstance(entry, dict):
            return {
                "entry_text": "技术介入形态暂未完成校验，不生成关注区间。",
                "confirmation": "等待技术趋势、价格结构与成交活跃度形成一致确认。",
                "invalidation": "若已有仓位，请按个人风险承受能力设置退出纪律。",
            }
        status = str(entry.get("status") or "not_ready")
        zone = entry.get("watch_zone") if isinstance(entry.get("watch_zone"), dict) else None
        confirmation = str(entry.get("confirmation") or "等待技术趋势、价格结构与成交活跃度形成一致确认。")
        invalidation = str(entry.get("invalidation") or "若已有仓位，请按个人风险承受能力设置退出纪律。")
        if status == "eligible" and zone:
            low, high = _number(zone.get("low")), _number(zone.get("high"))
            if low is not None and high is not None:
                basis = str(zone.get("basis") or "后端技术规则")
                return {
                    "entry_text": f"技术观察带：{_price(min(low, high))}–{_price(max(low, high))}（{basis}；并非自动买入区间）",
                    "confirmation": confirmation,
                    "invalidation": invalidation,
                }
        conclusion = str(entry.get("conclusion") or "当前不生成技术关注区间。")
        return {
            "entry_text": f"当前不生成技术关注区间：{conclusion}",
            "confirmation": confirmation,
            "invalidation": invalidation,
        }

    @staticmethod
    def _position_label(value: str) -> str:
        return {"bullish": "偏多", "neutral": "中性", "bearish": "偏空"}.get(value, "未确认")

    @staticmethod
    def _risk_label(value: str) -> str:
        return {"high": "高", "medium": "中等", "low": "低"}.get(value, "待确认")
