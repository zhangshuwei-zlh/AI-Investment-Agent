"""数据工具的业务成功语义与降级资料验证。"""

import pandas as pd

from stock_platform.domain.models import ToolResult
from stock_platform.application.research_snapshot import _source
from stock_platform.tools.stock_tools import FundFlowTool, _run


def test_inner_data_failure_is_not_reported_as_available():
    result = _run(
        "fund_flow_akshare",
        lambda: {"data_success": False, "data_quality": "failed", "source": "eastmoney", "error": "source unavailable"},
    )

    assert result.success is False
    assert result.quality == "failed"
    assert result.source == "eastmoney"
    assert result.evidence == []


def test_fund_flow_falls_back_to_explicit_volume_price_proxy():
    stock_data = pd.DataFrame(
        {"Close": [10, 10.2, 10.1, 10.4, 10.6, 10.5], "Volume": [100, 120, 90, 140, 180, 160]},
        index=pd.date_range("2026-01-01", periods=6),
    )
    primary = ToolResult(
        success=False,
        data={"data_success": False, "attempts": [{"source": "eastmoney", "status": "failed"}]},
        source="eastmoney",
        quality="failed",
        error="upstream unavailable",
    )

    fallback = FundFlowTool._volume_price_proxy("600519", stock_data, primary)

    assert fallback is not None
    assert fallback["data_success"] is True
    assert fallback["primary_data_success"] is False
    assert fallback["data_quality"] == "degraded"
    assert fallback["fund_flow_data"]["data_granularity"] == "volume_price_proxy"
    assert "主力资金" in fallback["warning"]
    assert fallback["fund_flow_data"]["data"]


def test_snapshot_coverage_keeps_degraded_and_failed_states_visible():
    degraded = _source(
        ToolResult(success=True, data={"data_success": True}, source="volume_price_proxy", quality="degraded"),
        "资金流",
    )
    failed = _source(
        ToolResult(success=False, data={"data_success": False}, source="eastmoney", quality="failed"),
        "资金流",
    )

    assert degraded["status"] == "degraded"
    assert degraded["available"] is True
    assert failed["status"] == "failed"
    assert failed["available"] is False
