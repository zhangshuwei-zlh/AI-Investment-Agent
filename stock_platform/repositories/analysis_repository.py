"""现有股票分析数据库的兼容 Repository。

先复用项目已有的数据库实现，后续再把 SQLite 细节迁移到 infrastructure 层。
"""

from __future__ import annotations

from typing import Any


class AnalysisRepository:
    def __init__(self, database: Any):
        self.database = database

    def save_analysis(
        self,
        *,
        symbol: str,
        stock_name: str,
        period: str,
        stock_info: dict[str, Any],
        agents_results: dict[str, Any],
        discussion_result: dict[str, Any],
        final_decision: dict[str, Any],
        data_snapshot: dict[str, Any] | None = None,
    ) -> int:
        return self.database.save_analysis(
            symbol=symbol,
            stock_name=stock_name,
            period=period,
            stock_info=stock_info,
            agents_results=agents_results,
            discussion_result=discussion_result,
            final_decision=final_decision,
            data_snapshot=data_snapshot,
        )

    def save_record(self, record_id: int) -> bool:
        return self.database.save_record(record_id)

    def update_final_decision(self, record_id: int, final_decision: dict[str, Any]) -> bool:
        return self.database.update_final_decision(record_id, final_decision)

    def get_record_by_id(self, record_id: int) -> dict[str, Any] | None:
        """按长期记忆的报告关联读取一份已保存研究。"""
        return self.database.get_record_by_id(record_id)
