import pandas as pd

from stock_platform.data_sources.adapters.stock_data import StockDataFetcher
from stock_platform.research.technical_facts import build_technical_prompt_context


def test_backend_calculates_j_atr_and_relative_20_day_volume():
    index = pd.date_range("2026-01-01", periods=80, freq="B")
    close = pd.Series(range(100, 180), index=index, dtype=float)
    raw = pd.DataFrame({
        "Open": close - 0.5, "High": close + 1, "Low": close - 1,
        "Close": close, "Volume": [1000 + index_ * 10 for index_ in range(80)],
    }, index=index)
    enriched = StockDataFetcher().calculate_technical_indicators(raw)
    indicators = StockDataFetcher().get_latest_indicators(enriched)

    assert round(indicators["j_value"], 4) == round(3 * indicators["k_value"] - 2 * indicators["d_value"], 4)
    assert indicators["atr14"] is not None
    assert indicators["bb_middle"] is not None
    assert indicators["volume_vs_ma20"] is not None


def test_technical_prompt_context_uses_calculated_price_structure():
    index = pd.date_range("2026-01-01", periods=80, freq="B")
    close = pd.Series(range(100, 180), index=index, dtype=float)
    raw = pd.DataFrame({
        "Open": close - 0.5, "High": close + 1, "Low": close - 1,
        "Close": close, "Volume": [1000 + index_ * 10 for index_ in range(80)],
    }, index=index)
    fetcher = StockDataFetcher()
    enriched = fetcher.calculate_technical_indicators(raw)
    context = build_technical_prompt_context({
        "stock_info": {"symbol": "600519", "name": "测试公司"},
        "stock_data": enriched, "indicators": fetcher.get_latest_indicators(enriched),
        "research_context": {"as_of": "2026-09-01"},
    })

    assert context["meta"]["data_quality"] == "ready"
    assert context["momentum"]["j_value"] is not None
    assert context["volume"]["volume_vs_avg_20d"] is not None
    assert context["structure"]["high_20d"] is not None
    assert context["structure"]["support_zone"] is not None
    assert context["entry_policy"]["status"] in {"eligible", "watch", "not_ready", "insufficient"}
    assert context["entry_policy"]["rule_source"] == "后端技术规则（非模型生成）"
