from stock_platform.research.output_schema import normalize_structured_result


def test_each_research_role_has_a_stable_structured_result_shape():
    technical = normalize_structured_result("technical", {"entry_assessment": {"status": "eligible"}})
    assert technical["schema_version"] == 1
    assert technical["entry_assessment"]["status"] == "eligible"
    assert "watch_next" in technical

    fundamental = normalize_structured_result("fundamental", {"fundamental_conclusion": {"status": "support"}})
    assert fundamental["fundamental_conclusion"]["status"] == "support"
    assert set(fundamental["dimension_judgements"]) == {
        "profitability_quality", "earnings_momentum", "cashflow_quality", "financial_health",
    }

    flow = normalize_structured_result("fund_flow", {"data_scope": {"granularity": "snapshot"}})
    assert flow["data_scope"]["granularity"] == "snapshot"
    assert flow["flow_assessment"]["status"] == "unavailable"

    sentiment = normalize_structured_result("market_sentiment", {"market_environment": {"status": "supportive"}})
    assert sentiment["market_environment"]["status"] == "supportive"
    assert "impact_on_stock" in sentiment

    news = normalize_structured_result("news", {"event_summary": [{"title": "公告", "nature": "positive"}]})
    assert news["event_summary"][0]["title"] == "公告"
    assert news["impact_assessment"]["status"] == "unavailable"


def test_invalid_structured_values_are_downgraded_without_inventing_facts():
    result = normalize_structured_result(
        "technical",
        {"technical_assessment": {"status": "made_up"}, "watch_next": "not-a-list"},
    )
    assert result["technical_assessment"]["status"] == "insufficient"
    assert result["watch_next"] == []
