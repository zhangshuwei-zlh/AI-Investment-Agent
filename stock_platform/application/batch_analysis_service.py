"""通用批量股票分析应用服务。

页面只负责展示进度；单股分析、并发控制和异常归一化均由本服务处理。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Iterable, Optional

from stock_platform.application.stock_analysis_service import StockAnalysisService


BatchProgressCallback = Callable[[int, int, str, dict], None]
AnalysisServiceFactory = Callable[[], StockAnalysisService]


class BatchAnalysisService:
    """复用 ``StockAnalysisService`` 执行顺序或并行的股票分析。"""

    def __init__(self, analysis_service_factory: AnalysisServiceFactory = StockAnalysisService) -> None:
        self._analysis_service_factory = analysis_service_factory

    def analyze_one(
        self,
        symbol: str,
        period: str,
        enabled_analysts_config: Optional[dict[str, bool]] = None,
        selected_model: Optional[str] = None,
        progress_callback: Optional[Callable[[str, int], None]] = None,
    ) -> dict:
        """执行一次分析，始终返回与单股服务相同的结果结构。"""
        try:
            return self._analysis_service_factory().analyze(
                symbol=symbol,
                period=period,
                enabled_analysts_config=enabled_analysts_config,
                selected_model=selected_model,
                progress_callback=progress_callback,
            )
        except Exception as exc:
            return {"symbol": symbol, "success": False, "error": str(exc)}

    def analyze_many(
        self,
        symbols: Iterable[str],
        *,
        period: str,
        enabled_analysts_config: Optional[dict[str, bool]] = None,
        selected_model: Optional[str] = None,
        mode: str = "sequential",
        max_workers: int = 3,
        progress_callback: Optional[BatchProgressCallback] = None,
    ) -> list[dict]:
        """分析一组股票，并按输入顺序返回结果。

        ``progress_callback`` 只会在调用线程执行，界面层可以安全地更新控件。
        """
        stock_symbols = [symbol.strip() for symbol in symbols if symbol and symbol.strip()]
        if mode not in {"sequential", "parallel"}:
            raise ValueError("mode 必须是 sequential 或 parallel")
        if max_workers < 1:
            raise ValueError("max_workers 必须大于 0")
        if not stock_symbols:
            return []

        results: list[dict | None] = [None] * len(stock_symbols)
        completed = 0

        def report(index: int, result: dict) -> None:
            nonlocal completed
            results[index] = result
            completed += 1
            if progress_callback:
                progress_callback(completed, len(stock_symbols), stock_symbols[index], result)

        if mode == "sequential":
            for index, symbol in enumerate(stock_symbols):
                report(
                    index,
                    self.analyze_one(
                        symbol,
                        period,
                        enabled_analysts_config,
                        selected_model,
                    ),
                )
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {
                    executor.submit(
                        self.analyze_one,
                        symbol,
                        period,
                        enabled_analysts_config,
                        selected_model,
                    ): index
                    for index, symbol in enumerate(stock_symbols)
                }
                for future in as_completed(futures):
                    index = futures[future]
                    try:
                        report(index, future.result())
                    except Exception as exc:  # 兜底保护第三方执行器异常
                        report(
                            index,
                            {
                                "symbol": stock_symbols[index],
                                "success": False,
                                "error": str(exc),
                            },
                        )

        return [result for result in results if result is not None]
