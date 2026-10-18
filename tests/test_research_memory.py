from pathlib import Path

from stock_platform.application.analysis_task_service import AnalysisTaskService
from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase


class _InlineTaskManager:
    def submit(self, _task_id, callback):
        callback()


class _CompletedAnalysisService:
    def __init__(self, database: StockAnalysisDatabase):
        self.database = database

    def analyze(self, **_kwargs):
        record_id = self.database.save_analysis(
            "600519",
            "贵州茅台",
            "1y",
            {"symbol": "600519", "name": "贵州茅台", "industry": "白酒"},
            {},
            {},
            {
                "rationale": "盈利能力保持稳定，但仍需关注估值风险。",
                "evidence_ids": ["evidence_001"],
            },
            data_snapshot={
                "captured_at": "2026-09-03T15:00:00+08:00",
                "evidence_ledger": [{"evidence_id": "evidence_002"}],
                "sections": {
                    "events_risk": {
                        "news": {"items": [{"title": "中报", "publish_time": "2026-08-20"}]}
                    }
                },
            },
        )
        return {
            "symbol": "600519",
            "success": True,
            "saved_to_db": True,
            "analysis_record_id": record_id,
            "stock_info": {"symbol": "600519", "name": "贵州茅台", "industry": "白酒"},
            "data_snapshot": {
                "captured_at": "2026-09-03T15:00:00+08:00",
                "evidence_ledger": [{"evidence_id": "evidence_002"}],
                "sections": {
                    "events_risk": {
                        "news": {"items": [{"title": "中报", "publish_time": "2026-08-20"}]}
                    }
                },
            },
            "final_decision": {
                "rationale": "盈利能力保持稳定，但仍需关注估值风险。",
                "evidence_ids": ["evidence_001"],
            },
        }


def _routing_context(*, sub_intents: list[str], workflow_key: str = "event_impact"):
    return {
        "memory_owner_id": "user_001",
        "query": "茅台最新公告有什么影响？",
        "intent": "investment_research",
        "sub_intent": sub_intents[0],
        "sub_intents": sub_intents,
        "workflow": {"key": workflow_key, "label": "新闻事件影响分析"},
    }


def test_completed_stock_research_creates_memory_and_preserves_task_snapshot(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    service = AnalysisTaskService(
        database=database,
        task_manager=_InlineTaskManager(),
        analysis_service_factory=lambda: _CompletedAnalysisService(database),
    )

    task_id = service.submit(
        symbol="600519",
        period="1y",
        routing_context=_routing_context(sub_intents=["event_impact"]),
    )

    task = database.get_analysis_task(task_id)
    assert task["status"] == "completed"
    memories = database.list_research_memories(owner_id="user_001", symbol="600519")
    assert len(memories) == 1
    assert memories[0]["task_id"] == task_id
    assert memories[0]["analysis_record_id"] == task["analysis_record_id"]
    assert memories[0]["sub_intents"] == ["event_impact"]
    assert "新闻事件" in memories[0]["tags"]
    assert memories[0]["event_times"] == ["2026-08-20"]
    assert memories[0]["evidence_ids"] == ["evidence_001", "evidence_002"]

    # 新任务清理临时会话报告时，已被长期记忆关联的任务快照不能删除。
    assert database.clear_transient_records_for_next_task() == 0
    assert database.get_record_by_id(task["analysis_record_id"]) is not None


def test_memory_retrieval_prefers_same_stock_and_same_sub_intent(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    first_record = database.save_analysis("600519", "贵州茅台", "1y", {}, {}, {}, {}, data_snapshot={})
    second_record = database.save_analysis("600519", "贵州茅台", "1y", {}, {}, {}, {}, data_snapshot={})
    first_task = database.create_analysis_task(symbol="600519", period="1y", model="test", enabled_analysts={})
    second_task = database.create_analysis_task(symbol="600519", period="1y", model="test", enabled_analysts={})
    database.create_research_memory(
        owner_id="user_001", task_id=first_task, analysis_record_id=first_record,
        symbol="600519", stock_name="贵州茅台", workflow_key="fundamental_quality",
        sub_intents=["company_quality"], tags=["公司经营", "基本面"], summary="经营分析",
        event_times=[], data_as_of="2026-08-01", analysis_completed_at="2026-08-01", evidence_ids=[],
    )
    database.create_research_memory(
        owner_id="user_001", task_id=second_task, analysis_record_id=second_record,
        symbol="600519", stock_name="贵州茅台", workflow_key="event_impact",
        sub_intents=["event_impact"], tags=["新闻事件", "公告影响"], summary="公告影响分析",
        event_times=["2026-09-01"], data_as_of="2026-09-01", analysis_completed_at="2026-09-01", evidence_ids=[],
    )

    records = database.retrieve_research_memories(
        owner_id="user_001",
        symbol="600519",
        sub_intents=["event_impact"],
        query="茅台公告有什么影响？",
    )

    assert [record["task_id"] for record in records] == [second_task, first_task]


def test_submit_injects_lightweight_history_into_new_task_context(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    record_id = database.save_analysis("600519", "贵州茅台", "1y", {}, {}, {}, {}, data_snapshot={})
    previous_task = database.create_analysis_task(symbol="600519", period="1y", model="test", enabled_analysts={})
    database.update_analysis_task(previous_task, status="completed", stage="分析完成", progress=100)
    database.create_research_memory(
        owner_id="user_001", task_id=previous_task, analysis_record_id=record_id,
        symbol="600519", stock_name="贵州茅台", workflow_key="event_impact",
        sub_intents=["event_impact"], tags=["新闻事件"], summary="历史公告影响分析",
        event_times=["2026-08-20"], data_as_of="2026-08-21", analysis_completed_at="2026-08-21", evidence_ids=["evidence_001"],
    )
    service = AnalysisTaskService(database=database, task_manager=type("Noop", (), {"submit": lambda *_: None})())

    task_id = service.submit(
        symbol="600519",
        period="1y",
        routing_context=_routing_context(sub_intents=["event_impact"]),
    )

    task = database.get_analysis_task(task_id)
    matches = task["research_context"]["historical_memory"]["matches"]
    assert len(matches) == 1
    assert matches[0]["task_id"] == previous_task
    assert "analysis_record_id" in matches[0]
    assert "agents_results" not in matches[0]
