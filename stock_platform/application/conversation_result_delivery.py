"""将结构化研究结果交付为用户可读、可追溯的会话报告。

这里不再把多岗位结果拼成一段难以核验的长文字。任务完成时会同时生成一个
轻量报告结构，前端按维度展示结论和实际证据。它不调用模型，也不补造来源。
"""

from __future__ import annotations

from typing import Any


_SUB_INTENT_LABELS = {
    "comprehensive_research": "单股整体研究",
    "company_quality": "公司经营分析",
    "entry_assessment": "技术趋势与关注位置",
    "event_impact": "新闻事件影响分析",
    "trading_sentiment": "资金面分析",
}


_REPORT_DIMENSIONS = (
    ("fundamental", "1. 公司经营", "看营收、利润、现金流与财务健康", "公司经营与财务质量"),
    ("technical", "2. 股价趋势", "看趋势、支撑阻力和交易位置", "技术趋势与交易位置"),
    ("fund_flow", "3. 资金流向", "看资金流、成交活跃度与交易热度", "资金流与交易热度"),
    ("news", "4. 新闻事件", "看新闻、公告及其可能影响", "新闻、公告与事件影响"),
    ("market_sentiment", "5. 大盘环境", "看市场情绪和外部环境", "市场情绪与外部环境"),
)


def build_task_completion_report(
    *,
    task_id: int,
    analysis_record_id: int | None,
    result: dict[str, Any],
    research_context: dict[str, Any],
) -> dict[str, Any]:
    """生成聊天报告的稳定 DTO，所有来源均来自本次任务的证据账本。"""
    routing = (research_context or {}).get("routing") or {}
    stock = result.get("stock_info") or {}
    name = _text(stock.get("name")) or _text((routing.get("entity") or {}).get("name"))
    symbol = _text(stock.get("symbol")) or _text(result.get("symbol"))
    target = f"{name}（{symbol}）" if name and symbol else (name or symbol or "该标的")
    decision = result.get("final_decision") or {}
    snapshot = result.get("data_snapshot") or {}
    agents = result.get("agents_results") or {}
    evidence_by_id = {
        str(item.get("evidence_id")): item
        for item in (snapshot.get("evidence_ledger") or [])
        if isinstance(item, dict) and item.get("evidence_id")
    }

    dimensions: list[dict[str, Any]] = []
    for key, title, subtitle, analyst in _REPORT_DIMENSIONS:
        raw = agents.get(key)
        if not isinstance(raw, dict):
            continue
        evidence_ids = _evidence_ids(raw)
        dimensions.append({
            "key": key,
            "title": title,
            "subtitle": subtitle,
            "analyst": _text(raw.get("display_name")) or analyst,
            "status": _text(raw.get("status")) or "unknown",
            "position": _text(raw.get("position")),
            "data_quality": _text(raw.get("data_quality")),
            "conclusion": _agent_conclusion(raw),
            # 内部 AgentReport 仍保留 structured_result 兼容旧记录；交付给用户
            # 时改名为 result，明确它是该岗位自己的业务结果，而不是公共协作字段。
            "analyst_type": key,
            "result": raw.get("structured_result") if isinstance(raw.get("structured_result"), dict) else {},
            "sources": [_source_item(evidence_by_id[item]) for item in evidence_ids if item in evidence_by_id],
        })

    coverage = snapshot.get("coverage") if isinstance(snapshot.get("coverage"), dict) else {}
    risks = _risk_points(decision, agents)
    gaps = _coverage_gaps(coverage, agents)
    return {
        "kind": "research_report",
        "task_id": task_id,
        "analysis_record_id": analysis_record_id,
        "title": f"{target}研究报告",
        "generated_at": _text(snapshot.get("captured_at")),
        "summary": {
            "conclusion": _summary(decision),
            "rating": _text(decision.get("rating")),
            "scope": _scope_label(routing),
        },
        "guidance": _guidance(decision),
        # 仅放本次工作流实际运行的维度；定向任务不能伪装成完整五维研究。
        "dimensions": dimensions,
        # 这是横向约束层，而非第六位分析师。
        "risk_and_gaps": {"risks": risks[:6], "gaps": gaps[:6]},
    }


def build_task_completion_message(
    *,
    task_id: int,
    analysis_record_id: int | None,
    result: dict[str, Any],
    research_context: dict[str, Any],
) -> str:
    """生成聊天消息摘要；完整内容由同一消息上的 ``report`` 结构呈现。"""
    report = build_task_completion_report(
        task_id=task_id,
        analysis_record_id=analysis_record_id,
        result=result,
        research_context=research_context,
    )
    summary = _text((report.get("summary") or {}).get("conclusion"))
    lines = [f"{report['title']}已生成。"]
    if summary:
        lines.append(f"核心结论：{summary}")
    rating = _text((report.get("summary") or {}).get("rating"))
    if rating:
        lines.append(f"研究评级：{rating}")
    risks = (report.get("risk_and_gaps") or {}).get("risks") or []
    if risks:
        lines.append(f"主要风险：{'；'.join(risks[:3])}")
    decision = result.get("final_decision") or {}
    comparison = decision.get("research_comparison") or {}
    comparison_summary = _text(comparison.get("summary")) if isinstance(comparison, dict) else ""
    if comparison.get("status") == "compared" and comparison_summary:
        lines.append(f"历史对比：{comparison_summary}")
    lines.append("各维度的结论、数据来源和证据缺口见下方报告。")
    if analysis_record_id is not None:
        lines.append(f"关联：任务 #{task_id} · 报告 #{analysis_record_id}")
    return "\n\n".join(lines)


def _scope_label(routing: dict[str, Any]) -> str:
    sub_intents = routing.get("sub_intents") or routing.get("sub_intent") or []
    if isinstance(sub_intents, str):
        sub_intents = [sub_intents]
    labels = [_SUB_INTENT_LABELS.get(str(item), str(item)) for item in sub_intents]
    return "、".join(dict.fromkeys(labels)) or "单股研究"


def _evidence_ids(agent: dict[str, Any]) -> list[str]:
    values = agent.get("evidence_ids") or agent.get("evidence") or []
    if not isinstance(values, list):
        values = [values]
    ids: list[str] = []
    for value in values:
        evidence_id = value.get("evidence_id") if isinstance(value, dict) else value
        if evidence_id:
            ids.append(str(evidence_id))
    return list(dict.fromkeys(ids))


def _source_item(evidence: dict[str, Any]) -> dict[str, str]:
    reference = _text(evidence.get("reference"))
    return {
        "id": _text(evidence.get("evidence_id")),
        "source": _text(evidence.get("source")) or "数据源未标注",
        "description": _text(evidence.get("description")),
        "reference": reference if reference.startswith(("https://", "http://")) else "",
        "fetched_at": _text(evidence.get("fetched_at")),
        "data_period": _text(evidence.get("data_period")),
        "quality": _text(evidence.get("quality")),
    }


def _agent_conclusion(agent: dict[str, Any]) -> str:
    if _text(agent.get("agent")) == "technical":
        structured = agent.get("structured_result") if isinstance(agent.get("structured_result"), dict) else {}
        entry = structured.get("entry_assessment") if isinstance(structured.get("entry_assessment"), dict) else {}
        if structured and entry:
            lines: list[str] = []
            current = structured.get("current_price")
            as_of = _text(structured.get("price_as_of"))
            if current is not None:
                lines.append(f"当前价格：{current}" + (f"（截至 {as_of}）" if as_of else ""))
            trend_item = structured.get("current_trend") if isinstance(structured.get("current_trend"), dict) else {}
            trend = _text(structured.get("trend_state")) or _text(trend_item.get("status"))
            trend_summary = _text(trend_item.get("summary"))
            if trend or trend_summary:
                lines.append(f"趋势状态：{trend}" + (f"；{trend_summary}" if trend_summary else ""))
            conclusion = _text(entry.get("conclusion"))
            if conclusion:
                lines.append(f"介入判断：{conclusion}")
            rules_unmet = _as_text_list(entry.get("rules_unmet"))
            if rules_unmet:
                lines.append("尚未满足：" + "；".join(rules_unmet[:3]))
            zone = entry.get("watch_zone") if isinstance(entry.get("watch_zone"), dict) else None
            if str(entry.get("status")) == "eligible" and zone:
                low, high = _text(zone.get("low")), _text(zone.get("high"))
                if low and high:
                    lines.append(f"技术观察带：{low}–{high}（{_text(zone.get('basis'))}，并非自动买入区间）")
            confirmation = _text(entry.get("confirmation"))
            if confirmation:
                lines.append(f"确认条件：{confirmation}")
            invalidation = _text(entry.get("invalidation"))
            if invalidation:
                lines.append(f"失效条件：{invalidation}")
            if lines:
                return "\n\n".join(lines)[:1600]
    for key in ("analysis", "summary", "conclusion", "rationale", "message"):
        value = _text(agent.get(key))
        if value:
            return value[:1600]
    return "本维度未返回可展示的结论。"


def _coverage_gaps(coverage: dict[str, Any], agents: dict[str, Any]) -> list[str]:
    gaps: list[str] = []
    for key in ("gaps", "missing", "unavailable", "insufficient_reasons", "warnings"):
        gaps.extend(_as_text_list(coverage.get(key)))
    for key, report in agents.items():
        if not isinstance(report, dict) or _text(report.get("status")) in {"completed", "available"}:
            continue
        reason = _text(report.get("reason")) or _text(report.get("error"))
        if reason:
            gaps.append(reason)
        elif key in {item[0] for item in _REPORT_DIMENSIONS}:
            gaps.append(f"{dict((item[0], item[1]) for item in _REPORT_DIMENSIONS)[key]}的数据不足，相关结论仅供参考。")
    special_risk_status = _text((coverage.get("source_status") or {}).get("special_risk"))
    if special_risk_status in {"unavailable", "not_collected"}:
        gaps.append("专项风险自动核验暂未覆盖；这不代表存在解禁、减持或重大事项风险，未作为限制结论的依据。")
    elif special_risk_status == "partial":
        gaps.append("专项风险自动核验仅覆盖部分维度；未覆盖部分不代表存在风险，只有已核验事实才会影响风险结论。")
    return list(dict.fromkeys(item[:360] for item in gaps if item))


def _summary(decision: dict[str, Any]) -> str:
    for key in ("summary", "operation_advice", "advice", "conclusion", "rationale"):
        value = _text(decision.get(key))
        if value:
            return value[:700]
    return "研究已完成；请结合数据看板中的证据与风险提示作出判断。"


def _risk_points(decision: dict[str, Any], agents_results: dict[str, Any]) -> list[str]:
    values: list[str] = []
    # risk_warning 是兼容旧报表的长文本，不能再把它整段塞进用户风险列表。
    for key in ("risks", "risk_points", "key_risks"):
        raw = decision.get(key)
        values.extend(_as_text_list(raw))
    for report in agents_results.values():
        if isinstance(report, dict):
            values.extend(_as_text_list(report.get("risks")))
    return list(dict.fromkeys(value[:260] for value in values if value))


def _guidance(decision: dict[str, Any]) -> dict[str, Any]:
    raw = decision.get("user_guidance")
    if isinstance(raw, dict):
        return {
            "stance": _text(raw.get("stance")) or "观望",
            "summary": _text(raw.get("summary")),
            "if_unheld": _text(raw.get("if_unheld")),
            "if_held": _text(raw.get("if_held")),
            "watch_signals": _as_text_list(raw.get("watch_signals"))[:3],
        }
    return {}


def _as_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [_text(item) for item in value if _text(item)]
    text = _text(value)
    return [text] if text else []


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("summary", "content", "text", "message", "conclusion"):
            nested = _text(value.get(key))
            if nested:
                return nested
        return ""
    return " ".join(str(value).split())
