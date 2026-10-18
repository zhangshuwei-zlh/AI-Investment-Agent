import sqlite3
from pathlib import Path

from stock_platform.application.analysis_task_service import AnalysisTaskService
from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase
from stock_platform.application.portfolio.portfolio_analysis_task_service import (
    PortfolioAnalysisTaskService,
)
from stock_platform.repositories.portfolio.portfolio_repository import PortfolioDB


def test_portfolio_delete_cascades_analysis_history(tmp_path: Path):
    database = PortfolioDB(tmp_path / "portfolio.db")
    stock_id = database.add_stock("600000", "测试")
    database.save_analysis(stock_id, "持有", 8.0, 10.0)

    assert database.delete_stock(stock_id) is True

    with sqlite3.connect(database.db_path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM portfolio_analysis_history"
        ).fetchone()[0]
    assert count == 0


def test_portfolio_unfinished_tasks_are_interrupted(tmp_path: Path):
    database = PortfolioDB(tmp_path / "portfolio.db")
    task_id = database.create_analysis_task(
        stock_codes=["600000"],
        mode="sequential",
        period="1y",
        selected_agents=None,
        max_workers=1,
    )

    assert database.mark_unfinished_analysis_tasks_interrupted() == 1
    task = database.get_analysis_task(task_id)
    assert task["status"] == "interrupted"
    assert task["stage"] == "服务已重启，请重新发起分析"


class _FailingTaskManager:
    def submit(self, *_args, **_kwargs):
        raise RuntimeError("executor unavailable")


class _TaskDatabase:
    def __init__(self):
        self.updates = []

    def create_analysis_task(self, **_kwargs):
        return 7

    def update_analysis_task(self, task_id, **kwargs):
        self.updates.append((task_id, kwargs))
        return True


def test_single_analysis_submit_failure_is_persisted():
    database = _TaskDatabase()
    service = AnalysisTaskService(
        database=database,
        task_manager=_FailingTaskManager(),
    )

    assert service.submit(symbol="600000", period="1y") == 7
    assert database.updates[0][1]["status"] == "failed"
    assert database.updates[0][1]["stage"] == "任务提交失败"


class _NoopTaskManager:
    def submit(self, *_args, **_kwargs):
        return None


def test_duplicate_single_analysis_reuses_active_task(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    running_id = database.create_analysis_task(
        symbol="600000", period="1y", model="test", enabled_analysts={}
    )
    database.update_analysis_task(running_id, status="running", stage="分析中", progress=20)
    duplicate_id = database.create_analysis_task(
        symbol="600000", period="1y", model="test", enabled_analysts={}
    )
    service = AnalysisTaskService(database=database, task_manager=_NoopTaskManager())

    assert service.submit(symbol="600000", period="1y") == running_id
    assert database.get_analysis_task(duplicate_id)["status"] == "cancelled"


def test_cancelled_task_does_not_reenter_executor(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    task_id = database.create_analysis_task(
        symbol="600000", period="1y", model="test", enabled_analysts={}
    )
    database.update_analysis_task(task_id, status="cancelled", stage="已合并", progress=100)

    class _UnexpectedService:
        def analyze(self, **_kwargs):
            raise AssertionError("已取消任务不应继续调用分析服务")

    service = AnalysisTaskService(
        database=database,
        task_manager=_NoopTaskManager(),
        analysis_service_factory=_UnexpectedService,
    )
    service._run(
        task_id=task_id,
        symbol="600000",
        period="1y",
        enabled_analysts_config={},
        selected_model="test",
    )
    assert database.get_analysis_task(task_id)["status"] == "cancelled"


def test_next_task_cleanup_unlinks_completed_task(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    record_id = database.save_analysis(
        "600519", "测试股票", "1y", {}, {}, {}, {}, data_snapshot={}
    )
    task_id = database.create_analysis_task(
        symbol="600519", period="1y", model="test", enabled_analysts={}
    )
    database.update_analysis_task(
        task_id, status="completed", stage="分析完成", progress=100, analysis_record_id=record_id
    )
    assert database.clear_transient_records_for_next_task() == 1
    task = database.get_analysis_task(task_id)
    assert task["analysis_record_id"] is None
    assert task["stage"] == "分析完成（已在下一次研究开始时清理）"


def test_new_single_analysis_clears_previous_unsaved_result(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    record_id = database.save_analysis(
        "600519", "测试股票", "1y", {}, {}, {}, {}, data_snapshot={}
    )
    previous_task = database.create_analysis_task(
        symbol="600519", period="1y", model="test", enabled_analysts={}
    )
    database.update_analysis_task(
        previous_task, status="completed", stage="分析完成", progress=100, analysis_record_id=record_id
    )

    service = AnalysisTaskService(database=database, task_manager=_NoopTaskManager())
    service.submit(symbol="000001", period="1y")

    previous = database.get_analysis_task(previous_task)
    assert previous["analysis_record_id"] is None
    assert previous["stage"] == "分析完成（已在下一次研究开始时清理）"


def test_manual_report_delete_unlinks_completed_task(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    record_id = database.save_analysis(
        "600519", "测试股票", "1y", {}, {}, {}, {}, data_snapshot={}
    )
    task_id = database.create_analysis_task(
        symbol="600519", period="1y", model="test", enabled_analysts={}
    )
    database.update_analysis_task(
        task_id, status="completed", stage="分析完成", progress=100, analysis_record_id=record_id
    )

    assert database.delete_record(record_id) is True
    task = database.get_analysis_task(task_id)
    assert task["analysis_record_id"] is None
    assert task["stage"] == "分析完成（报告已删除）"


def test_research_feedback_is_upserted_and_removed_with_report(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    record_id = database.save_analysis("600519", "测试股票", "1y", {}, {}, {}, {}, data_snapshot={})

    created = database.upsert_research_feedback(
        record_id,
        usefulness=4,
        clarity=5,
        trust=3,
        issue_tags=["incomplete_data"],
        comment="希望补充数据来源。",
    )
    updated = database.upsert_research_feedback(
        record_id,
        usefulness=5,
        clarity=5,
        trust=4,
        issue_tags=["low_actionability"],
        comment="希望明确触发条件。",
    )

    assert created["analysis_record_id"] == record_id
    assert updated["usefulness"] == 5
    assert updated["issue_tags"] == ["low_actionability"]
    assert database.delete_record(record_id) is True
    assert database.get_research_feedback(record_id) is None


def test_analysis_trace_events_are_ordered_and_persisted(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    task_id = database.create_analysis_task(
        symbol="600519", period="1y", model="test", enabled_analysts={}
    )
    database.append_trace_event(
        task_id,
        phase="数据获取",
        event_type="tool_result",
        title="行情数据已获取",
        actor="orchestrator",
        payload={"source": "test", "quality": "available"},
    )
    database.append_trace_event(
        task_id,
        phase="兜底规则",
        event_type="rule_hit",
        title="资金数据降级",
        actor="risk_gate",
        status="completed",
        payload={"triggered": True, "effect": "限制主动行动建议"},
    )

    events = database.list_trace_events(task_id)
    assert [event["event_type"] for event in events] == ["tool_result", "rule_hit"]
    assert events[1]["payload"]["triggered"] is True


class _Portfolio:
    def __init__(self):
        self.db = _TaskDatabase()

    def get_all_stocks(self):
        return [{"code": "600000"}]


def test_portfolio_analysis_submit_failure_is_persisted():
    portfolio = _Portfolio()
    service = PortfolioAnalysisTaskService(
        portfolio=portfolio,
        task_manager=_FailingTaskManager(),
        post_processor=object(),
    )

    assert service.submit() == 7
    assert portfolio.db.updates[0][1]["status"] == "failed"
    assert portfolio.db.updates[0][1]["stage"] == "任务提交失败"
