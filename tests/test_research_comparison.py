from stock_platform.application.research_comparison import build_research_comparison


def test_research_comparison_loads_prior_report_and_surfaces_structured_changes():
    previous = {
        "final_decision": {
            "rating": "观察",
            "research_coverage": {"status": "limited", "completeness": 0.9},
        },
        "agents_results": {
            "technical": {"position": "bullish", "data_capability": {"level": "full"}},
            "fundamental": {"position": "neutral", "data_capability": {"level": "full"}},
        },
    }
    result = build_research_comparison(
        historical_memory={"matches": [{
            "memory_id": 3, "task_id": 12, "analysis_record_id": 88,
            "analysis_completed_at": "2026-09-07T10:00:00", "sub_intents": ["comprehensive_research"],
        }]},
        current_final_decision={
            "rating": "观察",
            "research_coverage": {"status": "limited", "completeness": 0.42},
        },
        current_agents_results={
            "technical": {"position": "neutral", "data_capability": {"level": "limited"}},
            "fundamental": {"position": "neutral", "data_capability": {"level": "limited"}},
        },
        record_loader=lambda record_id: previous if record_id == 88 else None,
    )

    assert result["status"] == "compared"
    assert result["prior"]["analysis_record_id"] == 88
    assert {item["dimension"] for item in result["changes"]} >= {
        "研究覆盖度", "技术趋势观点", "技术趋势数据能力", "公司经营数据能力",
    }
    assert "90%变为42%" in result["summary"]


def test_research_comparison_does_not_compare_without_history():
    result = build_research_comparison(
        historical_memory={"matches": []}, current_final_decision={}, current_agents_results={}, record_loader=lambda _id: None,
    )

    assert result == {"status": "not_found", "summary": "本次未命中可比较的同标的历史研究。"}
