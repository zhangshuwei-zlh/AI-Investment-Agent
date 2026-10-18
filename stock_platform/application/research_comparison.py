"""同一标的研究版本的确定性对比。

Research Memory 保存的是“如何定位上一份研究”的轻量索引；当本轮研究已经
完成时，本模块再通过 ``analysis_record_id`` 取回上一份结构化结果，生成一份
可审计的前后差异。它不调用模型，也不把历史结论当作当前事实。
"""

from __future__ import annotations

from typing import Any, Callable


_ROLE_LABELS = {
    "technical": "技术趋势",
    "fundamental": "公司经营",
    "fund_flow": "资金面",
    "market_sentiment": "市场环境",
    "sentiment": "市场环境",
    "news": "新闻事件",
    "risk": "风险审查",
}

_POSITION_LABELS = {
    "bullish": "偏多",
    "neutral": "中性",
    "bearish": "偏空",
    "unknown": "未确认",
}

_CAPABILITY_LABELS = {
    "full": "完整",
    "limited": "受限",
    "snapshot": "快照级",
    "unavailable": "不可用",
}


def build_research_comparison(
    *,
    historical_memory: dict[str, Any] | None,
    current_final_decision: dict[str, Any] | None,
    current_agents_results: dict[str, Any] | None,
    record_loader: Callable[[int], dict[str, Any] | None],
) -> dict[str, Any]:
    """将本轮结果与最相关的历史研究版本比较。

    仅比较已持久化的结构化字段（评级、覆盖度、岗位方向/数据能力），不会从
    自然语言段落推断事实，避免将旧观点或失效数据伪装为当前结论。
    """
    matches = (historical_memory or {}).get("matches")
    if not isinstance(matches, list) or not matches:
        return {"status": "not_found", "summary": "本次未命中可比较的同标的历史研究。"}

    selected = next(
        (item for item in matches if isinstance(item, dict) and _record_id(item) is not None),
        None,
    )
    if selected is None:
        return {"status": "unavailable", "summary": "已命中历史研究索引，但缺少可读取的历史报告。"}

    previous = record_loader(_record_id(selected))
    if not isinstance(previous, dict):
        return {
            "status": "unavailable",
            "summary": "已命中历史研究索引，但历史报告已不可读取。",
            "prior": _prior_ref(selected),
        }

    before_decision = previous.get("final_decision") or {}
    after_decision = current_final_decision or {}
    before_reports = previous.get("agents_results") or {}
    after_reports = current_agents_results or {}
    changes: list[dict[str, str]] = []

    _append_change(changes, "研究评级", _label_rating(before_decision), _label_rating(after_decision))
    _append_change(changes, "研究状态", _research_status(before_decision), _research_status(after_decision))
    _append_coverage_change(changes, before_decision, after_decision)
    _append_role_changes(changes, before_reports, after_reports)

    prior = _prior_ref(selected)
    summary = _summary(prior, changes)
    return {
        "status": "compared",
        "prior": prior,
        "changes": changes[:8],
        "summary": summary,
    }


def _record_id(match: dict[str, Any]) -> int | None:
    try:
        value = match.get("analysis_record_id")
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _prior_ref(match: dict[str, Any]) -> dict[str, Any]:
    return {
        "memory_id": match.get("memory_id"),
        "task_id": match.get("task_id"),
        "analysis_record_id": match.get("analysis_record_id"),
        "data_as_of": match.get("data_as_of"),
        "analysis_completed_at": match.get("analysis_completed_at"),
        "sub_intents": match.get("sub_intents") or [],
    }


def _append_change(changes: list[dict[str, str]], dimension: str, before: str, after: str) -> None:
    if not before or not after or before == after:
        return
    changes.append({"dimension": dimension, "before": before, "after": after})


def _append_coverage_change(
    changes: list[dict[str, str]], before_decision: dict[str, Any], after_decision: dict[str, Any]
) -> None:
    before = _coverage(before_decision)
    after = _coverage(after_decision)
    if before is None or after is None or before == after:
        return
    changes.append({"dimension": "研究覆盖度", "before": f"{before}%", "after": f"{after}%"})


def _append_role_changes(
    changes: list[dict[str, str]], before_reports: dict[str, Any], after_reports: dict[str, Any]
) -> None:
    for role, after in after_reports.items():
        if role not in _ROLE_LABELS or not isinstance(after, dict):
            continue
        before = before_reports.get(role)
        if not isinstance(before, dict):
            continue
        label = _ROLE_LABELS[role]
        _append_change(changes, f"{label}观点", _position(before), _position(after))
        _append_change(changes, f"{label}数据能力", _capability(before), _capability(after))


def _label_rating(decision: dict[str, Any]) -> str:
    return _text(decision.get("rating"))


def _research_status(decision: dict[str, Any]) -> str:
    coverage = decision.get("research_coverage") or {}
    return _text(coverage.get("status"))


def _coverage(decision: dict[str, Any]) -> int | None:
    coverage = decision.get("research_coverage") or {}
    value = coverage.get("completeness")
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    # 旧记录可能保存 0-1，也可能保存 0-100。
    if number <= 1:
        number *= 100
    return round(number)


def _position(report: dict[str, Any]) -> str:
    return _POSITION_LABELS.get(str(report.get("position") or "unknown").lower(), "未确认")


def _capability(report: dict[str, Any]) -> str:
    value = (report.get("data_capability") or {}).get("level")
    return _CAPABILITY_LABELS.get(str(value or "full").lower(), "完整")


def _summary(prior: dict[str, Any], changes: list[dict[str, str]]) -> str:
    completed_at = _text(prior.get("analysis_completed_at") or prior.get("data_as_of"))
    prefix = f"已与{completed_at}的历史研究对比" if completed_at else "已与历史研究对比"
    if not changes:
        return f"{prefix}：结构化结论与研究覆盖未见可确认变化。"
    rendered = "；".join(f"{item['dimension']}由{item['before']}变为{item['after']}" for item in changes[:3])
    return f"{prefix}：{rendered}。"


def _text(value: Any) -> str:
    return " ".join(str(value).split()) if value not in (None, "") else ""
