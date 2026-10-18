from datetime import date, datetime

import pytest

from stock_platform.application.strategy_service import StrategyService, to_jsonable


def test_strategy_service_exposes_archived_workflows():
    strategy_ids = {item["id"] for item in StrategyService().list_strategies()}

    assert strategy_ids == {
        "main-force",
        "longhubang",
        "news-flow",
        "sector",
        "macro-analysis",
        "macro-cycle",
    }


def test_strategy_service_runs_injected_runner_and_normalizes_result():
    service = StrategyService(
        runners={
            "main-force": lambda options: {
                "success": True,
                "model": options["model"],
                "created_at": datetime(2026, 8, 22, 10, 30),
                "as_of": date(2026, 8, 22),
            }
        }
    )

    result = service.run("main-force", {"model": "demo"})

    assert result == {
        "success": True,
        "model": "demo",
        "created_at": "2026-08-22T10:30:00",
        "as_of": "2026-08-22",
    }


def test_strategy_service_rejects_unknown_strategy():
    with pytest.raises(ValueError, match="不支持的策略"):
        StrategyService().run("unknown")


def test_to_jsonable_normalizes_dataframe_like_object():
    class Table:
        columns = ["code"]

        def to_dict(self, orient: str):
            assert orient == "records"
            return [{"code": "600519", "as_of": date(2026, 8, 22)}]

    assert to_jsonable(Table()) == [{"code": "600519", "as_of": "2026-08-22"}]
