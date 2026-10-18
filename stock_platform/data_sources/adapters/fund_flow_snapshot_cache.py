"""免费个股资金流快照的后台缓存。

同花顺的公开资金流页面只能一次拉取全市场排名，不能按单一股票查询。
因此它绝不能放在用户发起研究的同步链路：后台负责刷新一次全市场快照，
研究任务只在本地缓存中按股票代码筛选。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import akshare as ak
import pandas as pd

from stock_platform.infrastructure.persistence.database_paths import resolve_runtime_path


class FundFlowSnapshotCache:
    """持久化同花顺全市场资金流快照，并提供按股票代码的快速查询。"""

    def __init__(
        self,
        *,
        cache_path: str | Path | None = None,
        ttl_seconds: int | None = None,
        fetch_snapshot: Callable[[], pd.DataFrame] | None = None,
    ) -> None:
        self.cache_path = Path(cache_path or resolve_runtime_path("fund_flow/ths_market_snapshot.json"))
        refresh_minutes = int(os.getenv("FUND_FLOW_SNAPSHOT_REFRESH_MINUTES", "30"))
        self.ttl_seconds = ttl_seconds or max(refresh_minutes, 1) * 60
        self._fetch_snapshot = fetch_snapshot or self._fetch_from_ths
        self._snapshot: pd.DataFrame | None = None
        self._captured_at: datetime | None = None
        self._lock = threading.RLock()

    @staticmethod
    def _fetch_from_ths() -> pd.DataFrame:
        return ak.stock_fund_flow_individual(symbol="即时")

    def refresh(self) -> dict[str, Any]:
        """下载一次全市场快照。只应由后台线程或维护任务调用。"""
        with self._lock:
            dataframe = self._fetch_snapshot()
            if dataframe is None or dataframe.empty or "股票代码" not in dataframe.columns:
                raise RuntimeError("同花顺资金流快照为空或缺少股票代码列")

            self._snapshot = dataframe.copy()
            self._captured_at = datetime.now()
            self._persist()
            return self.status()

    def lookup(self, symbol: str) -> dict[str, Any] | None:
        """从缓存返回单只股票的快照；绝不在此方法内访问外部网络。"""
        with self._lock:
            self._load_from_disk_if_needed()
            if self._snapshot is None or self._snapshot.empty or self._captured_at is None:
                return None

            matched = self._snapshot[self._snapshot["股票代码"].astype(str).str.zfill(6) == symbol]
            if matched.empty:
                return None

            age_seconds = max(0, int((datetime.now() - self._captured_at).total_seconds()))
            is_fresh = age_seconds <= self.ttl_seconds
            record = self._records(matched.head(1))[0]
            return {
                "data": [record],
                "days": 1,
                "columns": list(matched.columns),
                "source": "akshare_ths_cached_snapshot",
                "data_granularity": "market_snapshot",
                "query_time": self._captured_at.strftime("%Y-%m-%d %H:%M:%S"),
                "data_as_of": self._captured_at.strftime("%Y-%m-%d %H:%M:%S"),
                "cache_age_seconds": age_seconds,
                "cache_freshness": "fresh" if is_fresh else "stale",
                "limitation": "全市场资金流排名快照，仅反映该时点的流入、流出和净额；不是单股逐日资金流明细。",
                "warning": "" if is_fresh else "资金流快照已超过刷新周期，当前展示最近一次可用快照。",
            }

    def status(self) -> dict[str, Any]:
        with self._lock:
            self._load_from_disk_if_needed()
            records = 0 if self._snapshot is None else len(self._snapshot)
            if self._captured_at is None:
                return {"available": False, "records": records, "captured_at": None}
            age_seconds = max(0, int((datetime.now() - self._captured_at).total_seconds()))
            return {
                "available": records > 0,
                "records": records,
                "captured_at": self._captured_at.strftime("%Y-%m-%d %H:%M:%S"),
                "age_seconds": age_seconds,
                "fresh": age_seconds <= self.ttl_seconds,
            }

    def _persist(self) -> None:
        assert self._snapshot is not None and self._captured_at is not None
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "source": "akshare_ths_market_snapshot",
            "captured_at": self._captured_at.isoformat(),
            "records": self._records(self._snapshot),
        }
        temporary = self.cache_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        temporary.replace(self.cache_path)

    def _load_from_disk_if_needed(self) -> None:
        if self._snapshot is not None or not self.cache_path.exists():
            return
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            captured_at = datetime.fromisoformat(str(payload["captured_at"]))
            records = payload.get("records") or []
            if records:
                self._snapshot = pd.DataFrame(records)
                self._captured_at = captured_at
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            # 缓存只是可重建的数据，损坏时等待后台下一次刷新，不影响分析主流程。
            self._snapshot = None
            self._captured_at = None

    @staticmethod
    def _records(dataframe: pd.DataFrame) -> list[dict[str, Any]]:
        return json.loads(dataframe.to_json(orient="records", force_ascii=False, date_format="iso"))


class FundFlowSnapshotRefresher:
    """应用生命周期内的轻量后台刷新器，不阻塞 FastAPI 启动和分析任务。"""

    def __init__(self, cache: FundFlowSnapshotCache | None = None) -> None:
        self.cache = cache or get_fund_flow_snapshot_cache()
        self.interval_seconds = max(int(os.getenv("FUND_FLOW_SNAPSHOT_REFRESH_MINUTES", "30")), 1) * 60
        self.enabled = os.getenv("FUND_FLOW_FREE_SNAPSHOT_ENABLED", "true").lower() == "true"
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if not self.enabled or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, name="fund-flow-snapshot-refresh", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=1)

    def _run(self) -> None:
        # 仅在本地没有可用快照时预热；服务重启不会重复下载仍在有效期内的全市场数据。
        if not self.cache.status().get("available"):
            self._refresh_safely()
        while not self._stop_event.is_set():
            self._stop_event.wait(30)
            if self._stop_event.is_set() or not self._is_cn_market_session():
                continue
            status = self.cache.status()
            if status.get("age_seconds", self.interval_seconds) >= self.interval_seconds:
                self._refresh_safely()

    def _refresh_safely(self) -> None:
        try:
            self.cache.refresh()
        except Exception as error:
            print(f"[资金流快照] 后台刷新失败: {error}")

    @staticmethod
    def _is_cn_market_session() -> bool:
        now = datetime.now()
        if now.weekday() >= 5:
            return False
        minutes = now.hour * 60 + now.minute
        return 9 * 60 + 15 <= minutes <= 15 * 60 + 10


_shared_cache: FundFlowSnapshotCache | None = None
_shared_cache_lock = threading.Lock()


def get_fund_flow_snapshot_cache() -> FundFlowSnapshotCache:
    global _shared_cache
    with _shared_cache_lock:
        if _shared_cache is None:
            _shared_cache = FundFlowSnapshotCache()
        return _shared_cache
