"""股票分析所需的数据工具。

这些工具先包裹现有实现，暂不搬迁原始数据源代码。这样可以先固定调用
契约，再逐个替换 AKShare、Tushare、新闻接口等底层适配器。
"""

from __future__ import annotations

import os
from io import StringIO
from pathlib import Path
import time
from datetime import datetime
from uuid import uuid4
from typing import Any

from stock_platform.data_sources.adapters.stock_data import StockDataFetcher

from stock_platform.domain.models import Evidence, ToolResult


def _with_public_reference(
    result: ToolResult[Any], *, reference: str, description: str, data_period: str | None = None,
) -> ToolResult[Any]:
    """为已成功的公开数据补充可访问的来源页，不伪造不存在的原始链接。"""
    if result.success:
        for evidence in result.evidence:
            if not evidence.reference:
                evidence.reference = reference
                evidence.description = evidence.description or description
                if data_period and not evidence.data_period:
                    evidence.data_period = data_period
    return result


def _eastmoney_quote_url(symbol: str) -> str:
    market = "sh" if str(symbol).startswith(("60", "68")) else "sz"
    return f"https://quote.eastmoney.com/{market}{symbol}.html"


def _run(source: str, operation):
    """执行数据源并将其内部质量状态提升为统一的 ToolResult 契约。

    许多历史适配器用 ``data_success`` 表示业务数据是否可用：HTTP 调用没有
    抛异常并不代表数据真的拿到了。这里必须把两者区分开，避免失败数据被
    看板、分析师或共识器误标成 ``available``。
    """
    started = time.perf_counter()
    try:
        data = operation()
        latency_ms = int((time.perf_counter() - started) * 1000)
        result_source = source
        success = data is not None
        quality = "available" if success else "empty"
        error = None
        if isinstance(data, dict):
            result_source = str(data.get("source") or source)
            if "data_success" in data:
                success = bool(data.get("data_success"))
                quality = str(data.get("data_quality") or ("available" if success else "failed"))
                error = str(data.get("error") or "") or None
        return ToolResult(
            success=success,
            data=data,
            source=result_source,
            latency_ms=latency_ms,
            quality=quality,
            error=error,
            evidence=[Evidence(
                evidence_id=f"ev_{uuid4().hex[:12]}",
                source=result_source,
                fetched_at=datetime.now().isoformat(timespec="seconds"),
                quality=quality,
                freshness="runtime",
            )] if success else [],
        )
    except Exception as exc:  # 数据源边界必须把异常转换成结构化结果
        latency_ms = int((time.perf_counter() - started) * 1000)
        return ToolResult.failure(source, exc, latency_ms=latency_ms)


class StockSnapshotTool:
    """获取股票基本信息、历史行情和技术指标。"""

    name = "get_stock_snapshot"

    def __init__(self, fetcher: StockDataFetcher | None = None):
        self.fetcher = fetcher or StockDataFetcher()

    def execute(
        self, symbol: str, period: str = "1y", interval: str = "1d",
        include_technical: bool = True,
    ) -> ToolResult[dict[str, Any]]:
        def operation():
            stock_info = self.fetcher.get_stock_info(symbol)
            if isinstance(stock_info, dict) and stock_info.get("error"):
                raise RuntimeError(stock_info["error"])
            if not include_technical:
                return {"stock_info": stock_info, "stock_data": None, "indicators": {}}
            stock_data = self.fetcher.get_stock_data(symbol, period, interval)
            if isinstance(stock_data, dict) and stock_data.get("error"):
                raise RuntimeError(stock_data["error"])
            if stock_data is None:
                raise RuntimeError("无法获取股票历史数据")
            enriched_data = self.fetcher.calculate_technical_indicators(stock_data)
            indicators = self.fetcher.get_latest_indicators(enriched_data)
            return {
                "stock_info": stock_info,
                "stock_data": enriched_data,
                "indicators": indicators,
            }

        return _with_public_reference(
            _run("stock_data", operation),
            reference=_eastmoney_quote_url(symbol),
            description="东方财富个股行情页（行情与技术指标公开查询页）",
        )


class FinancialDataTool:
    name = "get_financial_data"

    def __init__(self, fetcher: StockDataFetcher | None = None):
        self.fetcher = fetcher or StockDataFetcher()

    def execute(self, symbol: str) -> ToolResult[Any]:
        return _with_public_reference(
            _run("financial_data", lambda: self.fetcher.get_financial_data(symbol)),
            reference=f"https://basic.10jqka.com.cn/{symbol}/finance.html",
            description="同花顺个股财务数据公开查询页",
        )


class QuarterlyReportTool:
    name = "get_quarterly_reports"

    def __init__(self, fetcher: StockDataFetcher | None = None):
        self.fetcher = fetcher or StockDataFetcher()

    def execute(self, symbol: str, enabled: bool = True) -> ToolResult[Any]:
        if not enabled or not self.fetcher._is_chinese_stock(symbol):
            return ToolResult(
                success=True,
                data=None,
                source="quarterly_report_data",
                quality="not_applicable",
            )

        def operation():
            from stock_platform.data_sources.adapters.quarterly_report_data import QuarterlyReportDataFetcher

            return QuarterlyReportDataFetcher().get_quarterly_reports(symbol)

        return _with_public_reference(
            _run("quarterly_report_data", operation),
            reference=f"https://vip.stock.finance.sina.com.cn/corp/go.php/vFD_FinanceSummary/stockid/{symbol}.phtml",
            description="新浪财经个股财务报表公开查询页",
        )


class EastmoneyPageFundFlowTool:
    """用真实浏览器渲染东方财富历史资金流页面的受控降级工具。

    东方财富展示页的资金流表并不总在服务端 HTML 中。这个工具只在结构化
    数据源无法提供足够的逐日明细时运行；必须解析到至少 20 个交易日才会
    返回成功，避免把 JavaScript 空壳页误当成可用于趋势分析的数据。
    """

    name = "get_eastmoney_page_fund_flow"
    minimum_trading_days = 20

    def __init__(self, *, timeout_ms: int = 20_000, executable_path: str | None = None):
        self.timeout_ms = timeout_ms
        self.executable_path = executable_path

    def execute(self, symbol: str) -> ToolResult[Any]:
        if os.getenv("FUND_FLOW_BROWSER_FALLBACK_ENABLED", "true").lower() not in {"1", "true", "yes", "on"}:
            return ToolResult.failure(self.name, "浏览器资金流降级工具已由配置关闭")

        def operation():
            import pandas as pd
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright

            from stock_platform.data_sources.adapters.fund_flow_akshare import FundFlowAkshareDataFetcher

            fetcher = FundFlowAkshareDataFetcher()
            url = f"https://data.eastmoney.com/zjlx/{symbol}.html"
            browser = None
            try:
                with sync_playwright() as playwright:
                    launch_options: dict[str, Any] = {"headless": True}
                    executable = self._browser_executable()
                    if executable:
                        launch_options["executable_path"] = executable
                    browser = playwright.chromium.launch(**launch_options)
                    page = browser.new_page(
                        locale="zh-CN",
                        viewport={"width": 1440, "height": 1000},
                        user_agent=(
                            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
                        ),
                    )
                    response = page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
                    if response is None or not response.ok:
                        status = response.status if response else "无响应"
                        raise RuntimeError(f"东方财富资金流页面未正常打开（HTTP {status}）")
                    try:
                        page.wait_for_function(
                            """() => Array.from(document.querySelectorAll('table tr')).some((row) =>
                                /^20\\d{2}-\\d{2}-\\d{2}/.test((row.innerText || '').trim())
                            )""",
                            timeout=min(self.timeout_ms, 12_000),
                        )
                    except PlaywrightTimeoutError:
                        # 仍解析一次 DOM：有些页面不使用标准 table/tr，但会留下 HTML 表。
                        pass

                    candidates = []
                    for table in pd.read_html(StringIO(page.content())):
                        normalized = fetcher._normalise_eastmoney_page_table(table)
                        if normalized is not None:
                            candidates.append(normalized)
                    frame = max(candidates, key=len) if candidates else None
                    if frame is None or len(frame) < self.minimum_trading_days:
                        count = len(frame) if frame is not None else 0
                        raise RuntimeError(
                            f"东方财富页面已渲染，但未提取到足够的历史资金流数据（{count}/{self.minimum_trading_days} 个交易日）"
                        )
                    market = fetcher._get_market(symbol)
                    flow = fetcher._records_from_dataframe(
                        frame, market, "eastmoney_page_browser", "daily_detail"
                    )
                    return {
                        "symbol": symbol,
                        "fund_flow_data": flow,
                        "data_success": True,
                        "data_quality": "complete",
                        "source": "eastmoney_page_browser",
                        "attempts": [{
                            "source": "eastmoney_page_browser",
                            "status": "success",
                            "detail": f"浏览器渲染公开页面并解析 {flow['days']} 个交易日",
                            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        }],
                    }
            finally:
                if browser is not None:
                    # ``sync_playwright`` 退出时会自行关闭浏览器；这里的显式
                    # 关闭仅用于异常提前发生时的兜底，不能反过来覆盖取数结果。
                    try:
                        browser.close()
                    except Exception:
                        pass

        return _with_public_reference(
            _run("eastmoney_page_browser", operation),
            reference=f"https://data.eastmoney.com/zjlx/{symbol}.html",
            description="东方财富个股历史资金流页面（浏览器渲染提取）",
        )

    def _browser_executable(self) -> str | None:
        """优先使用安装的 Chrome，兼容部署环境自己的 Playwright 浏览器。"""
        configured = self.executable_path or os.getenv("EASTMONEY_BROWSER_EXECUTABLE")
        candidates = [configured] if configured else []
        candidates.extend([
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ])
        for candidate in candidates:
            if candidate and Path(candidate).is_file():
                return candidate
        return None


class FundFlowTool:
    name = "get_fund_flow"

    def __init__(
        self,
        fetcher: StockDataFetcher | None = None,
        page_fallback_tool: EastmoneyPageFundFlowTool | None = None,
    ):
        self.fetcher = fetcher or StockDataFetcher()
        self.page_fallback_tool = page_fallback_tool or EastmoneyPageFundFlowTool()

    def execute(self, symbol: str, enabled: bool = True, stock_data: Any = None) -> ToolResult[Any]:
        if not enabled or not self.fetcher._is_chinese_stock(symbol):
            return ToolResult(success=True, data=None, source="fund_flow", quality="not_applicable")

        def operation():
            from stock_platform.data_sources.adapters.fund_flow_akshare import FundFlowAkshareDataFetcher

            return FundFlowAkshareDataFetcher().get_fund_flow_data(symbol)

        primary = _run("fund_flow_akshare", operation)
        primary_flow = self._flow_data(primary)
        # 快照、量价代理都不能支撑“近 N 日资金流趋势”结论。遇到这种情况，
        # 再运行独立的浏览器页面工具，而不是将单点快照伪装成完整历史数据。
        if not self._is_daily_detail(primary_flow):
            page_fallback = self.page_fallback_tool.execute(symbol)
            if page_fallback.success and self._is_daily_detail(self._flow_data(page_fallback)):
                page_fallback.fallback_chain = [primary.source, "eastmoney_page_browser"]
                return page_fallback
            if isinstance(primary.data, dict) and page_fallback.error:
                primary.data["browser_fallback_error"] = page_fallback.error

        if primary.success:
            flow = primary_flow
            source = str(flow.get("source") or primary.source)
            data_period = str(flow.get("data_as_of") or flow.get("query_time") or "") or None
            if source == "akshare_ths_cached_snapshot":
                return _with_public_reference(
                    primary,
                    reference="https://data.10jqka.com.cn/funds/ggzjl/",
                    description="同花顺全市场资金流快照（仅单时点，不能替代逐日趋势）",
                    data_period=data_period,
                )
            return _with_public_reference(
                primary,
                reference=f"https://data.eastmoney.com/zjlx/{symbol}.html",
                description="东方财富个股资金流向公开查询页",
                data_period=data_period,
            )

        # 主力资金逐日明细是外部公开源，临时不可用时不能伪造净流入数据。
        # 但本次任务已有经验证的行情快照，因此可以退化为“量价活跃度”资料，
        # 明确限制其只能说明成交行为，不能替代主力资金结论。
        fallback = self._volume_price_proxy(symbol, stock_data, primary)
        if fallback is None:
            return primary
        return _with_public_reference(ToolResult(
            success=True,
            data=fallback,
            source="volume_price_proxy",
            latency_ms=primary.latency_ms,
            quality="degraded",
            fallback_chain=[primary.source, "volume_price_proxy"],
            evidence=[Evidence(
                evidence_id=f"ev_{uuid4().hex[:12]}",
                source="stock_snapshot",
                description="主力资金源失败后，根据本次行情快照计算的成交量与量价代理指标",
                quality="degraded",
                freshness="runtime",
            )],
        ), reference=_eastmoney_quote_url(symbol), description="东方财富个股行情页（量价活跃度降级数据的公开查询页）")

    @staticmethod
    def _flow_data(result: ToolResult[Any]) -> dict[str, Any]:
        if not isinstance(result.data, dict):
            return {}
        flow = result.data.get("fund_flow_data")
        return flow if isinstance(flow, dict) else {}

    @classmethod
    def _is_daily_detail(cls, flow: dict[str, Any]) -> bool:
        return (
            flow.get("data_granularity") == "daily_detail"
            and isinstance(flow.get("data"), list)
            and len(flow["data"]) >= EastmoneyPageFundFlowTool.minimum_trading_days
        )

    @staticmethod
    def _volume_price_proxy(symbol: str, stock_data: Any, primary: ToolResult[Any]) -> dict[str, Any] | None:
        """从已获取的 K 线生成透明的量价降级数据，绝不伪装为资金净流入。"""
        if not hasattr(stock_data, "tail") or not hasattr(stock_data, "iterrows"):
            return None
        try:
            frame = stock_data.tail(20)
            records: list[dict[str, Any]] = []
            previous_close: float | None = None
            volumes: list[float] = []
            for index, row in frame.iterrows():
                close = _as_number(row.get("Close", row.get("close")))
                volume = _as_number(row.get("Volume", row.get("volume")))
                if close is None or volume is None:
                    continue
                average_volume = sum(volumes[-5:]) / len(volumes[-5:]) if volumes else None
                change = ((close - previous_close) / previous_close * 100) if previous_close else None
                records.append({
                    "日期": str(index)[:10],
                    "收盘价": close,
                    "涨跌幅": change,
                    "成交量": volume,
                    "量比（相对前5日）": volume / average_volume if average_volume else None,
                })
                previous_close = close
                volumes.append(volume)
            if not records:
                return None
        except Exception:
            return None

        primary_data = primary.data if isinstance(primary.data, dict) else {}
        return {
            "symbol": symbol,
            "fund_flow_data": {
                "data": records[::-1],
                "days": len(records),
                "source": "stock_snapshot",
                "data_granularity": "volume_price_proxy",
                "query_time": primary.fetched_at,
                "limitation": "仅为成交量与价格代理指标，不包含主力、超大单或大单净流入，不能据此判断资金净流向。",
            },
            "data_success": True,
            "primary_data_success": False,
            "data_quality": "degraded",
            "source": "volume_price_proxy",
            "warning": "主力资金逐日明细不可用，已降级为本次行情快照的量价活跃度；不得将其解释为主力资金净流入。",
            "error": primary.error or primary_data.get("error"),
            "attempts": primary_data.get("attempts", []),
        }


def _as_number(value: Any) -> float | None:
    try:
        number = float(value)
        return number if number == number else None
    except (TypeError, ValueError):
        return None


class SentimentTool:
    name = "get_market_sentiment"

    def __init__(self, fetcher: StockDataFetcher | None = None):
        self.fetcher = fetcher or StockDataFetcher()

    def execute(self, symbol: str, stock_data: Any = None, enabled: bool = True) -> ToolResult[Any]:
        if not enabled or not self.fetcher._is_chinese_stock(symbol):
            return ToolResult(success=True, data=None, source="market_sentiment", quality="not_applicable")

        def operation():
            from stock_platform.data_sources.adapters.market_sentiment_data import MarketSentimentDataFetcher

            return MarketSentimentDataFetcher().get_market_sentiment_data(symbol, stock_data)

        return _with_public_reference(
            _run("market_sentiment_data", operation),
            reference="https://quote.eastmoney.com/center/",
            description="东方财富沪深京行情中心（市场环境公开查询页）",
        )

    def execute_market(self) -> ToolResult[Any]:
        """获取 A 股整体市场环境，不传入或伪造个股代码。"""
        def operation():
            from stock_platform.data_sources.adapters.market_sentiment_data import MarketSentimentDataFetcher

            return MarketSentimentDataFetcher().get_a_share_market_environment()

        return _with_public_reference(
            _run("akshare_market_environment", operation),
            reference="https://quote.eastmoney.com/center/",
            description="东方财富沪深京行情中心（A 股市场环境公开查询页）",
        )


class NewsTool:
    name = "get_stock_news"

    def __init__(self, fetcher: StockDataFetcher | None = None):
        self.fetcher = fetcher or StockDataFetcher()

    def execute(self, symbol: str, enabled: bool = True) -> ToolResult[Any]:
        if not enabled or not self.fetcher._is_chinese_stock(symbol):
            return ToolResult(success=True, data=None, source="stock_news", quality="not_applicable")

        def operation():
            from stock_platform.data_sources.adapters.qstock_news_data import QStockNewsDataFetcher

            return QStockNewsDataFetcher().get_stock_news(symbol)

        result = _run("qstock_news_data", operation)
        # 新闻是少数能稳定拿到文章原址的数据类型。将文章级链接作为证据交给
        # 分析师和最终报告；其它数据源尚未给出原始链接时绝不在这里编造 URL。
        if result.success and isinstance(result.data, dict):
            items = ((result.data.get("news_data") or {}).get("items") or [])
            citations: list[Evidence] = []
            for item in items[:12]:
                if not isinstance(item, dict):
                    continue
                reference = str(item.get("url") or item.get("link") or "").strip()
                if not reference.startswith(("https://", "http://")):
                    continue
                title = str(item.get("title") or item.get("标题") or item.get("content") or "新闻原文").strip()
                citations.append(Evidence(
                    evidence_id=f"ev_{uuid4().hex[:12]}",
                    source=str(item.get("source") or result.source),
                    description=title[:300],
                    reference=reference,
                    fetched_at=result.fetched_at,
                    data_period=str(item.get("publish_time") or item.get("日期") or "") or None,
                    quality=result.quality,
                    freshness="runtime",
                ))
            if citations:
                result.evidence = citations
        return result


class RiskDataTool:
    name = "get_risk_data"

    def __init__(self, fetcher: StockDataFetcher | None = None):
        self.fetcher = fetcher or StockDataFetcher()

    def execute(self, symbol: str, enabled: bool = True) -> ToolResult[Any]:
        if not enabled or not self.fetcher._is_chinese_stock(symbol):
            return ToolResult(success=True, data=None, source="risk_data", quality="not_applicable")
        return _run("risk_data_fetcher", lambda: self.fetcher.get_risk_data(symbol))
