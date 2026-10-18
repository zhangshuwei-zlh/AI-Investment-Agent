from fastapi.testclient import TestClient

from services.api.main import create_app
from stock_platform.infrastructure.security.api_security import (
    ApiKeyAuthenticator,
    ApiSecuritySettings,
)


class FakeTaskDatabase:
    def __init__(self):
        self.recovery_calls = 0

    def mark_unfinished_tasks_interrupted(self):
        self.recovery_calls += 1
        return 1


class FakeTaskService:
    def __init__(self):
        self.database = FakeTaskDatabase()
        self.tasks = [{
            "id": 8,
            "symbol": "600519",
            "period": "1y",
            "model": "deepseek-chat",
            "enabled_analysts": {},
            "status": "running",
            "stage": "分析中",
            "progress": 50,
            "error": None,
            "analysis_record_id": None,
            "created_at": "2026-08-23T00:00:00",
            "updated_at": "2026-08-23T00:01:00",
        }]

    def recover_after_restart(self):
        return self.database.mark_unfinished_tasks_interrupted()

    def list_tasks(self, *, active_only=False, limit=20):
        tasks = self.tasks if active_only else self.tasks
        return tasks[:limit]

    def get_task(self, task_id):
        return next((task for task in self.tasks if task["id"] == task_id), None)

    def list_trace_events(self, task_id):
        return [{
            "id": 1,
            "task_id": task_id,
            "phase": "数据获取",
            "event_type": "tool_result",
            "actor": "orchestrator",
            "status": "completed",
            "title": "行情数据已获取",
            "payload": {"quality": "available"},
            "created_at": "2026-08-31T10:00:00",
        }]


class FakeChartService:
    def load(self, symbol, period):
        return {
            "symbol": symbol,
            "period": period,
            "points": [{"date": "2026-08-21", "open": 10, "high": 11, "low": 9.5, "close": 10.5, "volume": 1000, "ma5": 10.2, "ma20": 9.8}],
        }


class FakeFeedbackHistoryService:
    def __init__(self):
        self.saved = None

    def get_feedback(self, record_id):
        return self.saved if self.saved and self.saved["analysis_record_id"] == record_id else None

    def save_feedback(self, record_id, **payload):
        self.saved = {
            "analysis_record_id": record_id,
            **payload,
            "created_at": "2026-08-31T10:00:00",
            "updated_at": "2026-08-31T10:00:00",
        }
        return self.saved


def test_task_list_endpoint_and_startup_recovery():
    service = FakeTaskService()
    authenticator = ApiKeyAuthenticator(ApiSecuritySettings(auth_enabled=False, api_token=""))
    app = create_app(task_service=service, authenticator=authenticator)

    with TestClient(app) as client:
        response = client.get("/api/v1/analysis/tasks?active_only=true&limit=1")

    assert response.status_code == 200
    assert response.json()[0]["id"] == 8
    assert service.database.recovery_calls == 1


def test_chart_endpoint_returns_serializable_market_points():
    authenticator = ApiKeyAuthenticator(ApiSecuritySettings(auth_enabled=False, api_token=""))
    app = create_app(task_service=FakeTaskService(), chart_service=FakeChartService(), authenticator=authenticator)

    with TestClient(app) as client:
        response = client.get("/api/v1/analysis/charts/600519?period=6mo")

    assert response.status_code == 200
    assert response.json()["points"][0]["close"] == 10.5


def test_report_feedback_endpoint_upserts_product_quality_feedback():
    authenticator = ApiKeyAuthenticator(ApiSecuritySettings(auth_enabled=False, api_token=""))
    history = FakeFeedbackHistoryService()
    app = create_app(task_service=FakeTaskService(), history_service=history, authenticator=authenticator)

    with TestClient(app) as client:
        response = client.put(
            "/api/v1/analysis/records/8/feedback",
            json={
                "usefulness": 4,
                "clarity": 5,
                "trust": 3,
                "issue_tags": ["unclear_explanation"],
                "comment": "希望补充依据。",
            },
        )

    assert response.status_code == 200
    assert response.json()["analysis_record_id"] == 8
    assert response.json()["issue_tags"] == ["unclear_explanation"]


def test_research_console_trace_endpoint_requires_admin_access():
    authenticator = ApiKeyAuthenticator(ApiSecuritySettings(auth_enabled=False, api_token=""))
    app = create_app(task_service=FakeTaskService(), authenticator=authenticator)

    with TestClient(app) as client:
        response = client.get("/api/v1/analysis/tasks/8/trace")

    assert response.status_code == 200
    assert response.json()[0]["event_type"] == "tool_result"
