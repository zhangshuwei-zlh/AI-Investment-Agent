"""免费同花顺资金流后台缓存的契约测试。"""

from datetime import datetime, timedelta

import pandas as pd

from stock_platform.data_sources.adapters.fund_flow_akshare import FundFlowAkshareDataFetcher
from stock_platform.data_sources.adapters.fund_flow_snapshot_cache import FundFlowSnapshotCache


def test_snapshot_cache_persists_and_filters_one_stock_without_network(tmp_path):
    calls = 0

    def fetch_snapshot():
        nonlocal calls
        calls += 1
        return pd.DataFrame([
            {"股票代码": 600519, "股票简称": "贵州茅台", "净额": "1.20亿", "流入资金": "3亿"},
            {"股票代码": 1, "股票简称": "平安银行", "净额": "200万", "流入资金": "1亿"},
        ])

    path = tmp_path / "ths_snapshot.json"
    cache = FundFlowSnapshotCache(cache_path=path, ttl_seconds=900, fetch_snapshot=fetch_snapshot)

    status = cache.refresh()
    result = cache.lookup("600519")

    assert calls == 1
    assert status["available"] is True
    assert result is not None
    assert result["data"][0]["股票简称"] == "贵州茅台"
    assert result["source"] == "akshare_ths_cached_snapshot"
    assert result["data_granularity"] == "market_snapshot"

    # 新实例直接读磁盘缓存，查询本身绝不能再次调用上游全市场接口。
    loaded = FundFlowSnapshotCache(cache_path=path, ttl_seconds=900, fetch_snapshot=lambda: (_ for _ in ()).throw(AssertionError()))
    assert loaded.lookup("000001")["data"][0]["股票简称"] == "平安银行"


def test_fund_flow_fetcher_uses_cached_snapshot_after_primary_sources_fail(monkeypatch, tmp_path):
    cache = FundFlowSnapshotCache(
        cache_path=tmp_path / "ths_snapshot.json",
        fetch_snapshot=lambda: pd.DataFrame([{"股票代码": 600519, "股票简称": "贵州茅台", "净额": "1.20亿"}]),
    )
    cache.refresh()
    fetcher = FundFlowAkshareDataFetcher(snapshot_cache=cache)

    monkeypatch.setattr(fetcher, "_get_eastmoney_daily_fund_flow", lambda *_args: (_ for _ in ()).throw(RuntimeError("tls failed")))
    monkeypatch.setattr("stock_platform.data_sources.adapters.fund_flow_akshare.data_source_manager.tushare_available", False)

    result = fetcher.get_fund_flow_data("600519")

    assert result["data_success"] is True
    assert result["data_quality"] == "degraded"
    assert result["source"] == "akshare_ths_cached_snapshot"
    assert result["fund_flow_data"]["data"][0]["净额"] == "1.20亿"
    assert any(item["source"] == "akshare_ths_cached_snapshot" and item["status"] == "success" for item in result["attempts"])


def test_stale_snapshot_is_explicitly_marked(tmp_path):
    cache = FundFlowSnapshotCache(
        cache_path=tmp_path / "ths_snapshot.json",
        ttl_seconds=1,
        fetch_snapshot=lambda: pd.DataFrame([{"股票代码": 600519, "净额": "1.20亿"}]),
    )
    cache.refresh()
    cache._captured_at = datetime.now() - timedelta(seconds=2)

    result = cache.lookup("600519")

    assert result is not None
    assert result["cache_freshness"] == "stale"
    assert "超过刷新周期" in result["warning"]
