"""运行意图识别与长期记忆离线评测。

默认只跑不访问网络的规则 Router 和 SQLite 记忆召回基线；传入
``--intent-mode llm`` 时才启用真实 LLM Router。输出 JSON，便于 CI 或后续
写入评测看板。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stock_platform.application.research_routing import (
    IntentRouter,
    LLMPrimaryIntentClassifier,
    LLMStockResearchClassifier,
)
from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _intent_router(mode: str) -> IntentRouter:
    if mode == "llm":
        return IntentRouter(
            classifier=LLMStockResearchClassifier(),
            primary_classifier=LLMPrimaryIntentClassifier(),
        )
    return IntentRouter()


def _route_projection(result: Any) -> dict[str, Any]:
    return {
        "status": result.status,
        "intent": result.intent,
        "sub_intents": sorted(result.sub_intents or []),
        "workflow": result.workflow.key if result.workflow else None,
        "entity": result.entity.symbol if result.entity else None,
    }


def _percentile(values: list[float], percentile: float) -> float:
    """Return a nearest-rank percentile without adding a statistics dependency."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, int((percentile / 100) * len(ordered) + 0.999999))
    return ordered[min(rank - 1, len(ordered) - 1)]


def _accuracy(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def _llm_metrics(router: Any) -> dict[str, Any] | None:
    """Aggregate metrics from classifier-owned clients when running LLM mode."""
    clients = []
    seen: set[int] = set()
    for name in ("classifier", "primary_classifier", "task_decomposer", "knowledge_answerer", "report_follow_up_answerer"):
        owner = getattr(router, name, None)
        client = getattr(owner, "client", None)
        if client is not None and id(client) not in seen:
            seen.add(id(client))
            clients.append(client)
    history = [item for client in clients for item in getattr(client, "metrics_history", [])]
    if not history:
        return None
    known = [item for item in history if item.total_tokens is not None]
    return {
        "calls": len(history),
        "successful_calls": sum(int(item.success) for item in history),
        "latency_ms_mean": sum(item.latency_ms for item in history) / len(history),
        "prompt_tokens": sum(item.prompt_tokens or 0 for item in known),
        "completion_tokens": sum(item.completion_tokens or 0 for item in known),
        "total_tokens": sum(item.total_tokens or 0 for item in known),
        "calls_without_usage": len(history) - len(known),
    }


def _intent_eval(path: Path, mode: str) -> dict[str, Any]:
    router = _intent_router(mode)
    rows = _read_jsonl(path)
    details: list[dict[str, Any]] = []
    passed = 0
    by_intent: dict[str, list[bool]] = defaultdict(list)
    field_matches: dict[str, list[bool]] = {
        "status": [], "intent": [], "sub_intents": [], "workflow": [],
    }
    latency_ms: list[float] = []
    category_matches: dict[str, list[bool]] = defaultdict(list)
    skipped_by_category: dict[str, int] = defaultdict(int)
    fallback_cases: list[dict[str, str]] = []
    for row in rows:
        category = str(row.get("category") or "uncategorized")
        started = time.perf_counter()
        if row.get("case_type") == "multi_task" or "expected_tasks" in row:
            if mode != "llm":
                skipped_by_category[category] += 1
                continue
            actual = {"tasks": _task_projection(router.route_many(
                row["query"], inherited_symbol=row.get("inherited_symbol"),
                conversation_history=row.get("conversation_history", []),
            ))}
            expected = {"tasks": [{"intent": item["intent"], "sub_intents": sorted(item.get("sub_intents") or []), "entity": item.get("entity")} for item in row["expected_tasks"]]}
        else:
            expected = dict(row["expected"])
            expected["sub_intents"] = sorted(expected.get("sub_intents") or [])
            routed = router.route(
                row["query"], inherited_symbol=row.get("inherited_symbol"),
                conversation_history=row.get("conversation_history", []),
            )
            actual = _route_projection(routed)
            if mode == "llm" and ("fallback" in str(routed.router_mode) or "clarification" in str(routed.router_mode)):
                fallback_cases.append({"id": row["id"], "router_mode": str(routed.router_mode)})
            # The original 28-row contract predates the explicit entity field.
            if "entity" not in expected:
                actual.pop("entity", None)
        latency_ms.append((time.perf_counter() - started) * 1000)
        ok = actual == expected
        passed += int(ok)
        intent_key = str(expected.get("intent") or "multi_task")
        by_intent[intent_key].append(ok)
        category_matches[category].append(ok)
        if "tasks" not in expected:
            for field in field_matches:
                field_matches[field].append(actual.get(field) == expected.get(field))
        details.append({"id": row["id"], "query": row["query"], "expected": expected, "actual": actual, "passed": ok})
    evaluated = passed + sum(len(values) for values in by_intent.values()) - passed
    result = {
        "dataset": str(path.relative_to(ROOT)),
        "mode": mode,
        "samples": len(rows),
        "evaluated_samples": sum(len(values) for values in category_matches.values()),
        "skipped_samples": sum(skipped_by_category.values()),
        "exact_match": passed / sum(len(values) for values in category_matches.values()) if category_matches else 0.0,
        "field_accuracy": {key: _accuracy(values) for key, values in field_matches.items()},
        "per_intent_accuracy": {key: _accuracy(values) for key, values in sorted(by_intent.items())},
        "per_category_accuracy": {key: _accuracy(values) for key, values in sorted(category_matches.items())},
        "skipped_by_category": dict(sorted(skipped_by_category.items())),
        "fallback_cases": fallback_cases,
        "latency_ms": {
            "mean": sum(latency_ms) / len(latency_ms) if latency_ms else 0.0,
            "p50": _percentile(latency_ms, 50),
            "p95": _percentile(latency_ms, 95),
        },
        "failed_cases": [item for item in details if not item["passed"]],
    }
    if metrics := _llm_metrics(router):
        result["llm_metrics"] = metrics
    return result


def _task_projection(results: list[Any]) -> list[dict[str, Any]]:
    projected = []
    for result in results:
        projected.append({
            "intent": result.intent,
            "sub_intents": sorted(result.sub_intents or []),
            "entity": result.entity.mention if result.entity else None,
        })
    return projected


def _multitask_eval(path: Path, mode: str) -> dict[str, Any]:
    if mode != "llm":
        return {"dataset": str(path.relative_to(ROOT)), "mode": mode, "status": "skipped", "reason": "规则 Router 不包含任务拆解模型"}
    router = _intent_router(mode)
    rows = _read_jsonl(path)
    details = []
    for row in rows:
        actual = _task_projection(router.route_many(row["query"]))
        expected = [{"intent": x["intent"], "sub_intents": sorted(x.get("sub_intents") or []), "entity": x.get("entity")} for x in row["expected_tasks"]]
        details.append({"id": row["id"], "expected": expected, "actual": actual, "passed": actual == expected})
    passed = sum(int(x["passed"]) for x in details)
    return {"dataset": str(path.relative_to(ROOT)), "mode": mode, "samples": len(rows), "exact_match": passed / len(rows) if rows else 0.0, "failed_cases": [x for x in details if not x["passed"]]}


def _primary_task_projection(decision: Any) -> dict[str, Any]:
    tasks = []
    for task in decision.tasks:
        # 主意图层只评估一级 intent、任务数和实体原文，不纳入 sub_intents。
        entity = task.entity_mentions[0] if task.entity_mentions else None
        tasks.append({"intent": task.intent, "entity": entity})
    return {"is_multi_task": bool(decision.is_multi_task), "tasks": tasks}


def _primary_intent_eval(path: Path, mode: str) -> dict[str, Any]:
    if mode != "llm":
        return {
            "dataset": str(path.relative_to(ROOT)),
            "mode": mode,
            "status": "skipped",
            "reason": "规则 Router 不包含主意图 LLM 规划器",
        }
    classifier = LLMPrimaryIntentClassifier()
    rows = _read_jsonl(path)
    details = []
    for row in rows:
        try:
            decision = classifier.classify(
                row["query"],
                conversation_history=row.get("conversation_history", []),
                recent_confirmed_security=row.get("inherited_symbol"),
                session_report=row.get("session_report"),
                selected_model=None,
            )
            actual = _primary_task_projection(decision)
        except Exception as exc:  # 评测结果应保留模型失败样本，而非中断整批运行。
            actual = {"error": f"{type(exc).__name__}: {exc}"}
        expected = row["expected"]
        ok = actual == expected
        details.append({"id": row["id"], "query": row["query"], "expected": expected, "actual": actual, "passed": ok})
    passed = sum(int(item["passed"]) for item in details)
    return {
        "dataset": str(path.relative_to(ROOT)),
        "mode": mode,
        "samples": len(rows),
        "exact_match": passed / len(rows) if rows else 0.0,
        "failed_cases": [item for item in details if not item["passed"]],
    }


def _insert_memory_fixture(db: StockAnalysisDatabase, row: dict[str, Any]) -> dict[int, int]:
    task_ids: dict[int, int] = {}
    for record in row["records"]:
        owner = record.get("record_owner_id", row["owner_id"])
        symbol = record.get("record_symbol", row["symbol"])
        analysis_record_id = db.save_analysis(symbol, "fixture", "1y", {"symbol": symbol}, {}, {}, {}, data_snapshot={})
        task_id = db.create_analysis_task(symbol=symbol, period="1y", model="benchmark", enabled_analysts={})
        task_ids[int(record["task_id"])] = int(task_id)
        db.create_research_memory(
            owner_id=owner, task_id=task_id, analysis_record_id=analysis_record_id,
            symbol=symbol, stock_name="fixture", workflow_key=record["workflow_key"],
            sub_intents=record["sub_intents"], tags=record["tags"], summary=record["summary"],
            event_times=record["event_times"], data_as_of=record["analysis_completed_at"],
            analysis_completed_at=record["analysis_completed_at"], evidence_ids=[], status=record["status"],
        )
    return task_ids


def _reciprocal_rank(actual: list[int], relevant: set[int]) -> float:
    for index, value in enumerate(actual, 1):
        if value in relevant:
            return 1.0 / index
    return 0.0


def _memory_eval(path: Path) -> dict[str, Any]:
    rows = _read_jsonl(path)
    details = []
    recalls = {1: [], 3: [], 5: []}
    reciprocal_ranks = []
    for row in rows:
        with tempfile.TemporaryDirectory(prefix="aiagents-memory-benchmark-") as directory:
            db = StockAnalysisDatabase(Path(directory) / "benchmark.db")
            task_ids = _insert_memory_fixture(db, row)
            records = db.retrieve_research_memories(
                owner_id=row["owner_id"], symbol=row["symbol"],
                sub_intents=row.get("wanted_sub_intents"), query=row.get("query", ""), limit=10,
            )
            actual = [int(item["task_id"]) for item in records]
        expected_order = [task_ids[int(x)] for x in row["expected_order"]]
        relevant = {task_ids[int(x)] for x in row["expected_relevant"]}
        for k in recalls:
            recalls[k].append(len(set(actual[:k]) & relevant) / len(relevant) if relevant else 1.0)
        reciprocal_ranks.append(_reciprocal_rank(actual, relevant))
        details.append({"id": row["id"], "expected_order": expected_order, "actual_order": actual, "relevant": sorted(relevant), "order_match": actual == expected_order})
    return {
        "dataset": str(path.relative_to(ROOT)), "samples": len(rows),
        "recall_at": {f"{k}": sum(values) / len(values) if values else 0.0 for k, values in recalls.items()},
        "mrr": sum(reciprocal_ranks) / len(reciprocal_ranks) if reciprocal_ranks else 0.0,
        "exact_order_rate": sum(int(x["order_match"]) for x in details) / len(details) if details else 0.0,
        "failed_cases": [x for x in details if not x["order_match"]],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intent-mode", choices=("rule", "llm"), default="rule")
    parser.add_argument(
        "--intent-dataset", type=Path,
        default=ROOT / "benchmarks/intent_benchmark.jsonl",
        help="单任务意图评测 JSONL，默认使用 28 条回归集。",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = {
        "schema_version": 1,
        "primary_intent": _primary_intent_eval(ROOT / "benchmarks/primary_intent_benchmark.jsonl", args.intent_mode),
        "intent": _intent_eval(args.intent_dataset.resolve(), args.intent_mode),
        "intent_multitask": _multitask_eval(ROOT / "benchmarks/intent_multitask_benchmark.jsonl", args.intent_mode),
        "memory": _memory_eval(ROOT / "benchmarks/memory_benchmark.jsonl"),
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
