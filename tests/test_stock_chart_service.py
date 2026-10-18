import pandas as pd

from stock_platform.application.stock_chart_service import StockChartService


class FakeChartFetcher:
    calls = 0

    def get_stock_data(self, symbol, period):
        type(self).calls += 1
        return pd.DataFrame(
            {
                "Open": [10.0, 10.5], "High": [11.0, 12.0], "Low": [9.5, 10.0], "Close": [10.5, 11.5],
                "Volume": [1000, 2000], "MA5": [10.1, 10.9], "MA20": [9.8, 10.2],
            },
            index=pd.to_datetime(["2026-08-20", "2026-08-21"]),
        )

    @staticmethod
    def calculate_technical_indicators(frame):
        return frame


def test_chart_service_serializes_technical_series_for_http():
    result = StockChartService(fetcher_factory=FakeChartFetcher).load("600519", "1mo")

    assert result["symbol"] == "600519"
    assert result["period"] == "1mo"
    assert result["points"][-1] == {
        "date": "2026-08-21", "open": 10.5, "high": 12.0, "low": 10.0, "close": 11.5,
        "volume": 2000.0, "ma5": 10.9, "ma20": 10.2,
    }


def test_chart_service_reuses_cached_market_series():
    FakeChartFetcher.calls = 0
    service = StockChartService(fetcher_factory=FakeChartFetcher)

    service.load("600519", "1mo")
    service.load("600519", "1mo")

    assert FakeChartFetcher.calls == 1
