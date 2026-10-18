from stock_platform.research.fundamental_facts import build_fundamental_prompt_context


def _statement(period, **values):
    return {"报告期": period, **values}


def test_builder_restores_cumulative_a_share_reports_to_single_quarters():
    context = build_fundamental_prompt_context({
        "stock_info": {"symbol": "600519", "name": "测试公司"},
        "research_context": {"as_of": "2026-09-01"},
        "financial_data": {
            "financial_ratios": {
                "报告期": "2026-06-30", "净资产收益率(ROE)": "12.5%",
                "总资产报酬率(ROA)": "7.1%", "销售毛利率": "45%",
                "销售净利率": "22%", "资产负债率": "42%",
                "流动比率": "1.5", "速动比率": "1.2",
            },
        },
        "quarterly_data": {
            "income_statement": {"data": [
                _statement("2026-06-30", 营业总收入="300", 归属于母公司所有者的净利润="60"),
                _statement("2026-03-31", 营业总收入="100", 归属于母公司所有者的净利润="20"),
                _statement("2025-06-30", 营业总收入="270", 归属于母公司所有者的净利润="54"),
                _statement("2025-03-31", 营业总收入="90", 归属于母公司所有者的净利润="18"),
            ]},
            "cash_flow": {"data": [
                _statement("2026-06-30", 经营活动产生的现金流量净额="45"),
                _statement("2026-03-31", 经营活动产生的现金流量净额="15"),
                _statement("2025-06-30", 经营活动产生的现金流量净额="36"),
                _statement("2025-03-31", 经营活动产生的现金流量净额="12"),
            ]},
            "balance_sheet": {"data": [
                _statement("2026-06-30", 短期借款="10", 长期借款="20"),
                _statement("2026-03-31", 短期借款="8", 长期借款="20"),
            ]},
            "financial_indicators": {"data": []},
        },
    })

    latest = context["earnings"]["latest_quarter"]
    assert latest["period"] == "2026Q2"
    assert latest["revenue"] == 200.0  # 300（中报累计）- 100（一季报累计）
    assert latest["net_profit"] == 40.0
    assert latest["revenue_yoy"] == 11.1111
    assert context["cashflow"]["operating_cashflow"] == 30.0
    assert context["cashflow"]["cfo_to_net_profit"] == 0.75
    assert context["guardrails"]["allowed_statuses"] == ["support", "neutral", "oppose"]


def test_builder_forces_insufficient_when_core_reports_are_missing():
    context = build_fundamental_prompt_context({
        "stock_info": {"symbol": "600519"}, "financial_data": {}, "quarterly_data": {},
    })

    assert context["meta"]["data_quality"] == "partial"
    assert context["guardrails"]["allowed_statuses"] == ["insufficient"]


def test_builder_accepts_compact_report_dates_from_live_a_share_source():
    context = build_fundamental_prompt_context({
        "stock_info": {"symbol": "688836", "name": "测试公司"},
        "financial_data": {"financial_ratios": {"报告期": "20260630", "净资产收益率(ROE)": "9.99"}},
        "quarterly_data": {
            "income_statement": {"data": [
                {"报告日": "20260630", "营业总收入": "300", "归属于母公司所有者的净利润": "60"},
                {"报告日": "20260331", "营业总收入": "100", "归属于母公司所有者的净利润": "20"},
            ]},
            "cash_flow": {"data": [
                {"报告日": "20260630", "经营活动产生的现金流量净额": "45"},
                {"报告日": "20260331", "经营活动产生的现金流量净额": "15"},
            ]},
            "balance_sheet": {"data": [{"报告日": "20260630", "短期借款": "10"}]},
            "financial_indicators": {"data": []},
        },
    })

    assert context["earnings"]["latest_quarter"]["period"] == "2026Q2"
    assert context["earnings"]["latest_quarter"]["revenue"] == 200.0
    assert context["cashflow"]["operating_cashflow"] == 30.0
