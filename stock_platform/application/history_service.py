"""分析历史应用服务。"""

from __future__ import annotations

from typing import Optional

from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase, db


class HistoryService:
    """为页面和 API 提供分析记录查询与删除能力。"""

    def __init__(self, database: StockAnalysisDatabase = db) -> None:
        self.database = database

    def list_records(self, query: Optional[str] = None) -> list[dict]:
        records = self.database.get_all_records()
        keyword = (query or "").strip().lower()
        if not keyword:
            return records
        return [
            record
            for record in records
            if keyword in record["symbol"].lower() or keyword in record["stock_name"].lower()
        ]

    def get_record(self, record_id: int) -> Optional[dict]:
        return self.database.get_record_by_id(record_id)

    def delete_record(self, record_id: int) -> bool:
        return self.database.delete_record(record_id)

    def save_record(self, record_id: int) -> bool:
        return self.database.save_record(record_id)

    def get_feedback(self, record_id: int) -> Optional[dict]:
        return self.database.get_research_feedback(record_id)

    def save_feedback(
        self,
        record_id: int,
        *,
        usefulness: int,
        clarity: int,
        trust: int,
        issue_tags: list[str],
        comment: str,
    ) -> Optional[dict]:
        return self.database.upsert_research_feedback(
            record_id,
            usefulness=usefulness,
            clarity=clarity,
            trust=trust,
            issue_tags=issue_tags,
            comment=comment,
        )

    def count_records(self) -> int:
        return self.database.get_record_count()
