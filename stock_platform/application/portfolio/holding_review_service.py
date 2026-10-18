"""面向真实持仓的日终复盘服务。

它不是价格阈值轮询的替代品：一次复盘会复用单股五维研究，随后以用户的
建仓日期、成本与数量为基线，产出可留存的持仓观察和应用内预警。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Any, Callable

from .portfolio_manager import PortfolioManager


class HoldingReviewService:
    """创建、执行并持久化 AI 盯仓复盘任务。"""

    def __init__(self, *, portfolio: PortfolioManager, max_workers: int = 1):
        self.portfolio = portfolio
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="holding-review")

    @staticmethod
    def readiness_error(stock: dict[str, Any]) -> str | None:
        if not stock.get("opened_at"):
            return "请先补充建仓日期后再开启盯仓"
        if not stock.get("cost_price") or float(stock["cost_price"]) <= 0:
            return "请先补充持仓成本后再开启盯仓"
        if not stock.get("quantity") or int(stock["quantity"]) <= 0:
            return "请先补充持仓数量后再开启盯仓"
        return None

    def submit(self, stock_id: int, *, trigger_type: str = "manual") -> int:
        stock = self.portfolio.get_stock(stock_id)
        if stock is None:
            raise ValueError("持仓股票不存在")
        issue = self.readiness_error(stock)
        if issue:
            raise ValueError(issue)
        if self.portfolio.db.has_active_holding_review_task(stock_id):
            raise ValueError("该持仓已有复盘任务正在进行")
        task_id = self.portfolio.db.create_holding_review_task(stock_id, trigger_type)
        self._executor.submit(self._run, task_id, stock)
        return task_id

    def submit_end_of_day_reviews(self) -> list[int]:
        """为已启用且信息完整的持仓创建一次日终任务。"""
        tasks: list[int] = []
        for stock in self.portfolio.get_all_stocks():
            if not stock.get("auto_monitor") or self.readiness_error(stock):
                continue
            if self.portfolio.db.has_active_holding_review_task(int(stock["id"])):
                continue
            try:
                tasks.append(self.submit(int(stock["id"]), trigger_type="end_of_day"))
            except ValueError:
                continue
        return tasks

    def _run(self, task_id: int, stock: dict[str, Any]) -> None:
        now = datetime.now()
        self.portfolio.db.update_holding_review_task(
            task_id, status="running", stage="正在获取收盘数据并执行五维研究", progress=8, started_at=now,
        )
        try:
            previous_review = self.portfolio.db.get_latest_holding_review(int(stock["id"]))
            # 通过统一 StockAnalysisService 执行完整研究。盯仓只在最后一层
            # 把研究结论转换为「针对已有持仓」的观察，不改写五个分析师的事实判断。
            result = self.portfolio.analysis_service_factory().analyze(
                symbol=stock["code"], period="1y", research_mode="standard",
                research_context={
                    "holding_monitor": {
                        "opened_at": stock["opened_at"], "cost_price": stock["cost_price"],
                        "quantity": stock["quantity"], "note": stock.get("note") or "",
                    },
                    "previous_holding_review": previous_review or {},
                },
                enabled_analysts_config={
                    "technical": True, "fundamental": True, "fund_flow": True,
                    "risk": True, "sentiment": True, "news": True,
                },
                selected_model=self.portfolio.model,
                progress_callback=lambda stage, progress: self.portfolio.db.update_holding_review_task(
                    task_id, stage=f"日终复盘：{stage}", progress=min(96, max(8, int(progress))),
                ),
            )
            if not result.get("success"):
                raise RuntimeError(result.get("error") or "单股研究未完成")
            review_id = self._save_review(stock, result, trigger_type=self._trigger_type(task_id))
            self.portfolio.db.update_holding_review_task(
                task_id, status="completed", stage="复盘已完成", progress=100,
                review_id=review_id, completed_at=datetime.now(),
            )
        except Exception as exc:
            self.portfolio.db.update_holding_review_task(
                task_id, status="failed", stage="复盘失败", progress=100,
                error=str(exc)[:1000], completed_at=datetime.now(),
            )

    def _trigger_type(self, task_id: int) -> str:
        task = self.portfolio.db.get_holding_review_task(task_id) or {}
        return str(task.get("trigger_type") or "manual")

    def _save_review(self, stock: dict[str, Any], result: dict[str, Any], *, trigger_type: str) -> int:
        stock_info = result.get("stock_info") or {}
        final = result.get("final_decision") or {}
        guidance = final.get("user_guidance") or {}
        holding_report = final.get("final_report") or {}
        current_price = self._number(stock_info.get("current_price"))
        cost_price = self._number(stock.get("cost_price"))
        pnl_percent = round((current_price - cost_price) / cost_price * 100, 2) if current_price and cost_price else None
        stance = str(guidance.get("stance") or final.get("rating") or "观察")
        if_held = str(holding_report.get("holding_recommendation") or holding_report.get("holding_observation") or guidance.get("if_held") or final.get("operation_advice") or final.get("advice") or "结合后续数据变化继续观察。")
        research_summary = str(holding_report.get("summary") or guidance.get("summary") or final.get("rationale") or "本次研究未返回可展示的综合摘要。")
        status = self._status(
            stance,
            pnl_percent,
            {**final, "operation_advice": " ".join(filter(None, [
                str(final.get("operation_advice") or ""),
                str(holding_report.get("holding_recommendation") or ""),
                str(holding_report.get("holding_observation") or ""),
            ]))},
        )
        pnl_text = "暂未取得可比价格" if pnl_percent is None else f"相对成本 {'+' if pnl_percent >= 0 else ''}{pnl_percent:.2f}%"
        summary = f"{stock['name']}（{stock['code']}）当前价{current_price or '暂缺'}，{pnl_text}。{research_summary}"
        watch_signals = [str(item) for item in (holding_report.get("watch_conditions") or guidance.get("watch_signals", [])) if str(item).strip()][:5]
        coverage = final.get("research_coverage") or {}
        review_id = self.portfolio.db.save_holding_review(
            stock_id=int(stock["id"]), review_date=date.today().isoformat(), trigger_type=trigger_type,
            status=status, current_price=current_price, pnl_percent=pnl_percent, summary=summary[:1600],
            if_held=if_held[:1200], watch_signals=watch_signals,
            analysis_record_id=result.get("analysis_record_id"),
            data_quality=str(coverage.get("status") or "partial"),
            report=holding_report,
        )
        alert = self._alert(
            stock=stock,
            stock_info=stock_info,
            result=result,
            pnl_percent=pnl_percent,
            name=str(stock["name"]),
            if_held=if_held,
        )
        if alert:
            self.portfolio.db.create_holding_alert(stock_id=int(stock["id"]), review_id=review_id, **alert)
        else:
            # 最新研究已不再触发预警时，清除上一轮遗留的当前预警。
            self.portfolio.db.clear_holding_alerts(int(stock["id"]))
        return review_id

    @staticmethod
    def _number(value: Any) -> float | None:
        try:
            number = float(value)
            return number if number > 0 else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _status(stance: str, pnl_percent: float | None, final: dict[str, Any]) -> str:
        text = " ".join(str(item) for item in (stance, final.get("risk_level"), final.get("operation_advice")) if item)
        if pnl_percent is not None and pnl_percent <= -8:
            return "caution"
        if any(word in text for word in ("高风险", "谨慎", "风险", "止损")):
            return "caution"
        if "观望" in text or "等待" in text:
            return "watch"
        return "stable"

    @staticmethod
    def _alert(
        *, stock: dict[str, Any], stock_info: dict[str, Any], result: dict[str, Any],
        pnl_percent: float | None, name: str, if_held: str,
    ) -> dict[str, str] | None:
        """只为可操作的重大变化建当前预警，不把普通研究限制当成异常。"""
        daily_change = next(
            (HoldingReviewService._signed_number(stock_info.get(key)) for key in ("change_percent", "change_pct", "pct_chg")
             if HoldingReviewService._signed_number(stock_info.get(key)) is not None),
            None,
        )
        trend = ((result.get("final_decision") or {}).get("price_trend") or {})
        review_change = HoldingReviewService._signed_number(trend.get("change_since_last_review_pct"))
        if daily_change is not None and daily_change <= -5:
            return {"level": "warning", "title": f"{name} 单日跌幅较大", "message": f"最新交易日下跌 {abs(daily_change):.2f}%，请复核价格趋势、技术支撑和风险暴露。"}
        if review_change is not None and review_change <= -5:
            return {"level": "warning", "title": f"{name} 近期回撤较大", "message": f"相对上次复盘下跌 {abs(review_change):.2f}%，请复核价格趋势与持仓风险。"}
        if pnl_percent is not None and pnl_percent <= -8:
            return {"level": "warning", "title": f"{name} 持仓回撤需要复核", "message": f"相对持仓成本已回撤 {abs(pnl_percent):.2f}%，请结合个人风险承受能力复核退出纪律。"}
        if HoldingReviewService._has_severe_event(result):
            return {"level": "warning", "title": f"{name} 出现重大事件风险", "message": "新闻或基本面出现需要优先核验的重大负面事件，请先核实事实和影响范围。"}
        return None

    @staticmethod
    def _signed_number(value: Any) -> float | None:
        try:
            parsed = float(value)
            return parsed if parsed == parsed else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _has_severe_event(cls, result: dict[str, Any]) -> bool:
        reports = result.get("agents_results") or {}
        news = reports.get("news") or {}
        final = result.get("final_decision") or {}
        thesis = ((final.get("decision_state") or {}).get("thesis") or {}).get("status")
        if thesis == "invalid":
            return True
        parts: list[str] = [str(news.get("analysis") or "")]
        parts.extend(str(item) for item in (news.get("risks") or []))
        parts.extend(str((item or {}).get("statement") or "") for item in (news.get("claims") or []) if isinstance(item, dict))
        severe_keywords = (
            "立案调查", "财务造假", "重大诉讼", "退市", "暂停上市", "重大事故",
            "监管处罚", "被处罚", "业绩预亏", "大幅亏损", "债务违约", "重大减持",
        )
        text = " ".join(parts)
        return any(keyword in text for keyword in severe_keywords)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
