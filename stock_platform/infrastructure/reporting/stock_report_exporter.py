"""股票分析报告的统一导出接口。

PDF 与 Markdown 内容生成由同目录 ``pdf_generator.py`` 提供；下载交互
属于 React 展示层。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .pdf_generator import create_pdf_report, generate_markdown_report


@dataclass(frozen=True)
class ExportedReport:
    content: bytes | str
    filename: str
    mime_type: str


class StockReportExporter:
    """面向应用层的股票报告导出器，不依赖具体 UI。"""

    def export_markdown(
        self,
        stock_info: dict[str, Any],
        agents_results: dict[str, Any],
        discussion_result: dict[str, Any],
        final_decision: dict[str, Any],
        filename: str | None = None,
    ) -> ExportedReport:
        content = generate_markdown_report(
            stock_info, agents_results, discussion_result, final_decision
        )
        symbol = stock_info.get("symbol", "unknown")
        return ExportedReport(
            content=content,
            filename=filename or f"股票分析报告_{symbol}.md",
            mime_type="text/markdown; charset=utf-8",
        )

    def export_pdf(
        self,
        stock_info: dict[str, Any],
        agents_results: dict[str, Any],
        discussion_result: dict[str, Any],
        final_decision: dict[str, Any],
        filename: str | None = None,
    ) -> ExportedReport:
        content = create_pdf_report(
            stock_info, agents_results, discussion_result, final_decision
        )
        symbol = stock_info.get("symbol", "unknown")
        return ExportedReport(
            content=content,
            filename=filename or f"股票分析报告_{symbol}.pdf",
            mime_type="application/pdf",
        )
