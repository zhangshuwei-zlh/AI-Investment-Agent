"""持仓批量分析任务应用服务。

页面、定时器和 HTTP API 通过本服务提交同一种任务；执行器可以在未来替换为
Redis/Celery，而不需要再把编排逻辑放回 UI 或调度器。
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from stock_platform.application.portfolio.portfolio_manager import PortfolioManager, portfolio_manager
from stock_platform.application.portfolio.portfolio_analysis_post_processor import PortfolioAnalysisPostProcessor
from stock_platform.infrastructure.jobs.analysis_task_manager import AnalysisTaskManager, analysis_task_manager


class PortfolioAnalysisTaskService:
    """提交、执行并查询持仓批量分析任务。"""

    def __init__(
        self,
        *,
        portfolio: PortfolioManager = portfolio_manager,
        task_manager: AnalysisTaskManager = analysis_task_manager,
        post_processor: Optional[PortfolioAnalysisPostProcessor] = None,
    ) -> None:
        self.portfolio = portfolio
        self.task_manager = task_manager
        self.post_processor = post_processor or PortfolioAnalysisPostProcessor(portfolio=portfolio)

    def submit(
        self,
        *,
        mode: str = "sequential",
        period: str = "1y",
        selected_agents: Optional[List[str]] = None,
        max_workers: int = 3,
        sync_monitor: bool = False,
        send_notification: bool = False,
    ) -> int:
        """快照当前持仓后异步执行，返回持久化任务 ID。"""
        if mode not in {"sequential", "parallel"}:
            raise ValueError("mode 只能是 sequential 或 parallel")
        stocks = self.portfolio.get_all_stocks()
        stock_codes = [stock["code"] for stock in stocks]
        if not stock_codes:
            raise ValueError("没有持仓股票")
        if max_workers < 1:
            raise ValueError("max_workers 必须大于 0")

        task_id = self.portfolio.db.create_analysis_task(
            stock_codes=stock_codes,
            mode=mode,
            period=period,
            selected_agents=selected_agents,
            max_workers=max_workers,
            sync_monitor=sync_monitor,
            send_notification=send_notification,
        )
        try:
            self.task_manager.submit(
                ("portfolio", task_id),
                lambda: self._run(
                    task_id=task_id,
                    stock_codes=stock_codes,
                    mode=mode,
                    period=period,
                    selected_agents=selected_agents,
                    max_workers=max_workers,
                    sync_monitor=sync_monitor,
                    send_notification=send_notification,
                ),
            )
        except Exception as error:
            self.portfolio.db.update_analysis_task(
                task_id,
                status="failed",
                stage="任务提交失败",
                progress=100,
                error=str(error)[:2000],
                completed_at=datetime.now(),
            )
        return task_id

    def get_task(self, task_id: int) -> Optional[dict]:
        return self.portfolio.db.get_analysis_task(task_id)

    def recover_after_restart(self) -> int:
        """将服务重启前遗留的持仓任务标记为中断。"""
        return self.portfolio.db.mark_unfinished_analysis_tasks_interrupted()

    def _run(
        self,
        *,
        task_id: int,
        stock_codes: List[str],
        mode: str,
        period: str,
        selected_agents: Optional[List[str]],
        max_workers: int,
        sync_monitor: bool,
        send_notification: bool,
    ) -> None:
        completed_codes: set[str] = set()
        succeeded_codes: set[str] = set()
        failed_codes: set[str] = set()

        def update_progress(current: int, total: int, code: str, state: str) -> None:
            progress = min(95, max(1, int(current / max(total, 1) * 95)))
            if state == "success":
                completed_codes.add(code)
                succeeded_codes.add(code)
                failed_codes.discard(code)
            elif state in {"failed", "error"}:
                completed_codes.add(code)
                failed_codes.add(code)
                succeeded_codes.discard(code)
            self.portfolio.db.update_analysis_task(
                task_id,
                status="running",
                stage=f"正在分析 {code}",
                progress=progress,
                completed=len(completed_codes),
                succeeded=len(succeeded_codes),
                failed=len(failed_codes),
            )

        try:
            self.portfolio.db.update_analysis_task(
                task_id,
                status="running",
                stage="正在启动持仓分析",
                progress=1,
                started_at=datetime.now(),
            )
            if mode == "parallel":
                result = self.portfolio.batch_analyze_parallel(
                    stock_codes, period, selected_agents, max_workers, update_progress
                )
            else:
                result = self.portfolio.batch_analyze_sequential(
                    stock_codes, period, selected_agents, update_progress
                )
            post_process = self.post_processor.process(
                result,
                sync_monitor=sync_monitor,
                send_notification=send_notification,
            )
            summary = {
                "total": result.get("total", 0),
                "succeeded": result.get("succeeded", 0),
                "failed": result.get("failed", 0),
                "elapsed_time": result.get("elapsed_time", 0),
                **post_process,
            }
            self.portfolio.db.update_analysis_task(
                task_id,
                status="completed",
                stage="分析完成",
                progress=100,
                completed=summary["total"],
                succeeded=summary["succeeded"],
                failed=summary["failed"],
                result_summary=summary,
                result_items=self._compact_result_items(result),
                completed_at=datetime.now(),
            )
        except Exception as error:
            self.portfolio.db.update_analysis_task(
                task_id,
                status="failed",
                stage="分析失败",
                progress=100,
                error=str(error)[:2000],
                completed_at=datetime.now(),
            )

    @staticmethod
    def _compact_result_items(result: dict) -> list[dict]:
        """只保存页面展示必需字段，不复制完整智能体报告。"""
        items = []
        for item in result.get("results", []):
            analysis = item.get("result", {})
            decision = analysis.get("final_decision", {})
            info = analysis.get("stock_info", {})
            items.append({
                "code": item.get("code", ""),
                "success": bool(analysis.get("success")),
                "name": info.get("name", ""),
                "rating": decision.get("rating", "未知"),
                "confidence_level": decision.get("confidence_level", "N/A"),
                "target_price": decision.get("target_price", "N/A"),
                "entry_range": decision.get("entry_range", "N/A"),
                "take_profit": decision.get("take_profit", "N/A"),
                "stop_loss": decision.get("stop_loss", "N/A"),
                "advice": decision.get("advice", ""),
            })
        for item in result.get("failed_stocks", []):
            items.append({"code": item.get("code", ""), "success": False, "error": item.get("error", "未知错误")})
        return items
