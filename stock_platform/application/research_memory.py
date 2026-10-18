"""单股研究长期记忆的确定性构建与轻量召回契约。

长期记忆不是原始行情、完整 Prompt 或整份报告的副本。它只保存可用于下一次
研究定位历史版本的索引；完整任务结果仍由 ``task_id -> analysis_record_id`` 关联。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any


_SUB_INTENT_TAGS: dict[str, tuple[str, ...]] = {
    "comprehensive_research": ("完整研究", "基本面", "估值", "技术趋势", "风险"),
    "company_quality": ("公司经营", "基本面", "财务质量"),
    "entry_assessment": ("技术趋势", "关注位置"),
    "event_impact": ("新闻事件", "公告影响"),
    "trading_sentiment": ("资金面分析", "资金面", "资金热度"),
}

_EVENT_TIME_KEYS = (
    "publish_time", "published_at", "event_time", "date", "time",
    "公告日期", "发布日期", "发布时间", "日期",
)


def build_research_memory(
    *,
    owner_id: str,
    task_id: int,
    analysis_record_id: int,
    result: dict[str, Any],
    research_context: dict[str, Any],
    completed_at: str | None = None,
) -> dict[str, Any] | None:
    """从已完成任务的结构化输出构建 Research Memory Index。

    不调用模型：路由子意图、股票行业、数据时间和证据引用均来自已经落地的
    任务上下文与研究快照。以后若某些旧 Agent 只返回自然语言报告，可再在此处
    接入独立 Memory Extractor；P0 不重复消耗一次 LLM 调用。
    """
    routing = (research_context or {}).get("routing") or {}
    if str(routing.get("intent")) != "investment_research":
        return None

    workflow = routing.get("workflow") or {}
    workflow_key = str(workflow.get("key") or "")
    if not workflow_key or workflow_key == "market_environment":
        return None

    stock_info = result.get("stock_info") or {}
    symbol = str(stock_info.get("symbol") or result.get("symbol") or "").strip().upper()
    if not symbol or symbol == "CN_A_SHARE_MARKET":
        return None

    raw_sub_intents = routing.get("sub_intents") or routing.get("sub_intent") or []
    if isinstance(raw_sub_intents, str):
        raw_sub_intents = [raw_sub_intents]
    sub_intents = [str(item) for item in raw_sub_intents if str(item) in _SUB_INTENT_TAGS]
    if not sub_intents:
        sub_intents = ["comprehensive_research"]

    snapshot = result.get("data_snapshot") or {}
    decision = result.get("final_decision") or {}
    evidence_ids = _collect_evidence_ids(decision, snapshot)
    summary = _summary(decision)
    now = completed_at or datetime.now().isoformat(timespec="seconds")

    return {
        "owner_id": owner_id or "local-development",
        "task_id": int(task_id),
        "analysis_record_id": int(analysis_record_id),
        "symbol": symbol,
        "stock_name": str(stock_info.get("name") or ""),
        "workflow_key": workflow_key,
        "sub_intents": sub_intents,
        "tags": _tags(stock_info, sub_intents),
        "summary": summary,
        "event_times": _event_times(snapshot) if "event_impact" in sub_intents else [],
        "data_as_of": str(snapshot.get("captured_at") or now),
        "analysis_completed_at": now,
        "evidence_ids": evidence_ids,
        "status": "active",
    }


def memory_context(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """限制注入模型的历史上下文，只保留可比较的轻量字段。"""
    return [
        {
            "memory_id": record["id"],
            "task_id": record["task_id"],
            "analysis_record_id": record.get("analysis_record_id"),
            "sub_intents": record.get("sub_intents", []),
            "tags": record.get("tags", []),
            "summary": record.get("summary", ""),
            "event_times": record.get("event_times", []),
            "data_as_of": record.get("data_as_of"),
            "analysis_completed_at": record.get("analysis_completed_at"),
            "evidence_ids": record.get("evidence_ids", []),
        }
        for record in records
    ]


def _tags(stock_info: dict[str, Any], sub_intents: list[str]) -> list[str]:
    values: list[str] = []
    industry = str(stock_info.get("industry") or stock_info.get("sector") or "").strip()
    if industry:
        values.append(f"行业:{industry}")
    for sub_intent in sub_intents:
        values.extend(_SUB_INTENT_TAGS[sub_intent])
    return list(dict.fromkeys(values))


def _summary(decision: dict[str, Any]) -> str:
    value = decision.get("rationale") or decision.get("operation_advice") or decision.get("rating") or "本次研究已完成。"
    return " ".join(str(value).split())[:1200]


def _collect_evidence_ids(decision: dict[str, Any], snapshot: dict[str, Any]) -> list[str]:
    values = list(decision.get("evidence_ids") or [])
    for item in snapshot.get("evidence_ledger") or []:
        if isinstance(item, dict) and item.get("evidence_id"):
            values.append(str(item["evidence_id"]))
    return list(dict.fromkeys(str(value) for value in values if value))


def _event_times(snapshot: dict[str, Any]) -> list[str]:
    """从已保存新闻/公告快照中取显式时间；无法确定时宁缺毋滥。"""
    events = ((snapshot.get("sections") or {}).get("events_risk") or {}).get("news")
    values: list[str] = []

    def visit(value: Any, depth: int = 0) -> None:
        if depth > 5 or len(values) >= 5:
            return
        if isinstance(value, dict):
            for key in _EVENT_TIME_KEYS:
                candidate = value.get(key)
                if candidate not in (None, "", "N/A"):
                    text = str(candidate).strip()
                    if text and text not in values:
                        values.append(text)
            for child in value.values():
                visit(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                visit(child, depth + 1)

    visit(events)
    return values
