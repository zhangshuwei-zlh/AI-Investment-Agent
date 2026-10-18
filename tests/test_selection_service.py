from stock_platform.application.selection_service import SelectionService


def test_selection_service_exposes_legacy_selection_modules():
    assert {item["id"] for item in SelectionService().list_selections()} == {
        "low-price-bull",
        "small-cap",
        "profit-growth",
        "value-stock",
    }


def test_selection_service_normalizes_runner_result():
    service = SelectionService(
        runners={"small-cap": lambda top_n: (True, [{"code": "000001", "limit": top_n}], "完成")}
    )

    assert service.run("small-cap", 8) == {
        "success": True,
        "message": "完成",
        "selection_id": "small-cap",
        "items": [{"code": "000001", "limit": 8}],
    }
