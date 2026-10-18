from __future__ import annotations

from stock_platform.application.batch_analysis_service import BatchAnalysisService


class FakeAnalysisService:
    def analyze(self, *, symbol, period, **_kwargs):
        if symbol == "bad":
            return {"symbol": symbol, "success": False, "error": "stub failure"}
        return {"symbol": symbol, "period": period, "success": True}


def test_batch_analysis_preserves_input_order_and_reports_progress():
    events = []
    service = BatchAnalysisService(analysis_service_factory=FakeAnalysisService)

    results = service.analyze_many(
        ["600000", "bad", "000001"],
        period="1y",
        mode="parallel",
        max_workers=2,
        progress_callback=lambda completed, total, symbol, result: events.append(
            (completed, total, symbol, result["success"])
        ),
    )

    assert [result["symbol"] for result in results] == ["600000", "bad", "000001"]
    assert [result["success"] for result in results] == [True, False, True]
    assert sorted(event[0] for event in events) == [1, 2, 3]
    assert {event[2] for event in events} == {"600000", "bad", "000001"}
