"""研究模式与时间口径的离线验证。"""

from datetime import datetime
from zoneinfo import ZoneInfo

from stock_platform.domain.research_time import create_research_time_context
from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase


def test_standard_mode_has_shared_goals_and_chart_period():
    context = create_research_time_context("standard")

    assert context.chart_period == "1y"
    assert context.thesis_horizon == "6–12 个月"
    assert context.execution_horizon == "5–20 个交易日"
    assert context.as_of_policy == "latest_completed_session"


def test_before_close_uses_previous_business_day():
    context = create_research_time_context(
        "quick_scan",
        now=datetime(2026, 8, 28, 14, 30, tzinfo=ZoneInfo("Asia/Shanghai")),
    )

    assert context.as_of.startswith("2026-08-27T15:00:00")
    assert context.chart_period == "3mo"


def test_task_persists_research_context(tmp_path):
    database = StockAnalysisDatabase(tmp_path / "analysis.db")
    context = create_research_time_context("long_term").to_dict()
    task_id = database.create_analysis_task(
        symbol="600519", period="3y", model="test", enabled_analysts={},
        research_mode="long_term", research_context=context,
    )

    task = database.get_analysis_task(task_id)
    assert task["research_mode"] == "long_term"
    assert task["research_context"]["thesis_horizon"] == "1–3 年"


if __name__ == "__main__":
    test_standard_mode_has_shared_goals_and_chart_period()
    test_before_close_uses_previous_business_day()
    print("✅ 研究时间上下文验证通过")
