"""Run a deterministic end-to-end research workflow benchmark.

The benchmark executes the real graph and report contracts while replacing model
and market I/O with deterministic doubles. It measures orchestration reliability,
not investment quality or production model accuracy.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from stock_platform.research.graph import StockResearchGraph


def _tool(data: Any, evidence_id: str, *, success: bool = True) -> dict[str, Any]:
    return {
        "success": success,
        "data": data if success else None,
        "source": "e2e_mock",
        "quality": "available" if success else "failed",
        "evidence": [{"evidence_id": evidence_id}] if success else [],
    }


class MockResearchClient:
    """Return valid role payloads without network calls or hidden model behavior."""

    def call_api(self, messages: list[dict[str, str]], **_: Any) -> str:
        joined = "\n".join(item.get("content", "") for item in messages)
        if "最终报告分析师" in joined:
            return json.dumps({
                "summary": "研究链路完成，当前结论保留为观察。",
                "thesis_interpretation": "长期逻辑基于已提供的研究材料解释。",
                "execution_interpretation": "短期执行条件基于技术和资金材料解释。",
                "dimension_findings": [], "watch_conditions": ["按复核条件持续观察"],
                "invalidation_conditions": [], "risks": [], "remaining_uncertainties": [],
            }, ensure_ascii=False)
        if "risk_report" in joined or "专用风险" in joined:
            return json.dumps({"risk_level": "green", "action_allowed": True, "reasons": [], "constraints": [], "evidence_ids": []})
        if "技术分析师" in joined:
            structured = {"technical_assessment": {"status": "constructive", "summary": "趋势改善"}, "current_trend": {"status": "up", "summary": "向上"}, "entry_assessment": {"status": "watch", "setup_type": "range", "conclusion": "观察"}, "key_levels": [], "watch_next": [], "invalidation_conditions": [], "contradictions": [], "data_limitations": []}
        elif "基本面分析师" in joined:
            structured = {"fundamental_conclusion": {"status": "support", "summary": "经营稳定"}, "dimension_judgements": {}, "positive_signals": [], "risk_signals": [], "watch_conditions": [], "contradictions": [], "data_limitations": []}
        elif "资金流向分析师" in joined:
            structured = {"data_scope": {"granularity": "snapshot"}, "flow_assessment": {"status": "neutral"}, "price_volume_confirmation": {}, "trading_implication": {}, "watch_next": [], "contradictions": [], "data_limitations": []}
        elif "大盘环境分析师" in joined:
            structured = {"data_scope": {}, "market_environment": {"status": "neutral"}, "breadth": {}, "risk_appetite": {}, "liquidity_activity": {}, "impact_on_stock": {}, "watch_next": [], "contradictions": [], "data_limitations": []}
        elif "事件与预期分析师" in joined:
            structured = {"event_summary": [], "impact_assessment": {"status": "neutral"}, "market_expectation": {}, "follow_up_events": [], "risk_signals": [], "watch_next": [], "contradictions": [], "data_limitations": []}
        else:
            return "{}"
        return json.dumps({"action": "finalize", "report": {"analysis": "mock research", "position": "neutral", "confidence": 0.6, "claims": [], "risks": [], "missing_data": [], "structured_result": structured}}, ensure_ascii=False)


def _cases() -> list[dict[str, Any]]:
    stock = {"symbol": "600519", "name": "贵州茅台", "current_price": 100.0}
    snapshot = _tool({"stock_info": {}, "stock_data": [{"Close": 100.0, "High": 101.0, "Low": 99.0, "Volume": 1000}] * 120, "indicators": {"price": 100.0, "ma20": 95.0, "ma60": 90.0}}, "ev_snapshot")
    common = {
        "get_stock_snapshot": snapshot,
        "get_financial_data": _tool({"data_success": True}, "ev_financial"),
        "get_quarterly_reports": _tool({"data_success": True}, "ev_quarterly"),
        "get_fund_flow": _tool({"data_success": True}, "ev_flow"),
        "get_market_sentiment": _tool({"data_success": True}, "ev_market"),
        "get_stock_news": _tool({"data_success": True}, "ev_news"),
        "get_risk_data": _tool({"data_success": True, "data_quality": "complete"}, "ev_risk"),
    }
    full = {"technical": True, "fundamental": True, "fund_flow": True, "sentiment": True, "news": True, "risk": True}
    return [
        {"id": "E001", "workflow": "full_stock_research", "enabled": full, "tools": common},
        {"id": "E002", "workflow": "full_stock_research", "enabled": full, "tools": {**common, "get_fund_flow": _tool({}, "ev_flow", success=False)}},
        {"id": "E003", "workflow": "fundamental_quality", "enabled": {"technical": False, "fundamental": True, "fund_flow": False, "sentiment": False, "news": False, "risk": False}, "tools": common},
        {"id": "E004", "workflow": "event_impact", "enabled": {"technical": False, "fundamental": False, "fund_flow": False, "sentiment": False, "news": True, "risk": False}, "tools": common},
        {"id": "E005", "workflow": "stock_sentiment", "enabled": {"technical": False, "fundamental": False, "fund_flow": True, "sentiment": False, "news": False, "risk": False}, "tools": common},
    ]


def _run_case(case: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    graph = StockResearchGraph(model="e2e_mock", client_factory=MockResearchClient)
    result = graph.run(
        stock_info={"symbol": "600519", "name": "贵州茅台", "current_price": 100.0},
        stock_data=[{"Close": 100.0, "High": 101.0, "Low": 99.0, "Volume": 1000}] * 120,
        indicators={"price": 100.0, "ma20": 95.0, "ma60": 90.0, "bb_upper": 110.0, "bb_lower": 88.0},
        financial_data=None, fund_flow_data=None, sentiment_data=None, news_data=None,
        quarterly_data=None, risk_data=None, tool_results=case["tools"],
        enabled_analysts=case["enabled"], period="1y",
        research_context={"routing": {"workflow": {"key": case["workflow"]}}},
    )
    decision = result.get("final_decision") or {}
    full_report = decision.get("final_report") or {}
    required_report_fields = {"summary", "thesis_interpretation", "execution_interpretation", "dimension_findings", "watch_conditions", "invalidation_conditions", "risks", "remaining_uncertainties"}
    direct_report = decision.get("response_type") == "capability_answer" and isinstance(decision.get("structured_result"), dict)
    structure_complete = required_report_fields.issubset(full_report) or direct_report
    completed = bool(decision) and ("research_status" in decision or direct_report)
    return {"id": case["id"], "completed": completed, "structure_complete": structure_complete, "research_status": decision.get("research_status"), "workflow": case["workflow"], "latency_ms": (time.perf_counter() - started) * 1000}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("outputs/e2e-benchmark-result.json"))
    args = parser.parse_args()
    details = [_run_case(case) for case in _cases()]
    result = {
        "schema_version": 1, "mode": "mock",
        "samples": len(details),
        "task_completion_rate": sum(int(item["completed"]) for item in details) / len(details),
        "report_structure_rate": sum(int(item["structure_complete"]) for item in details) / len(details),
        "latency_ms_mean": sum(item["latency_ms"] for item in details) / len(details),
        "cases": details,
        "note": "确定性 Mock 端到端评测；不代表生产模型准确率、行情数据质量或投资收益表现。",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
