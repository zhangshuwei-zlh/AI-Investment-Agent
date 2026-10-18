"""分析任务应用服务。

将任务创建、后台执行和状态持久化从旧页面入口移出，供 React 页面与 HTTP API
共享。当前仍使用进程内执行器；未来替换为 Redis/Celery 时只需替换任务基础设施。
"""

from __future__ import annotations

from typing import Callable, Optional

from stock_platform.infrastructure.configuration import runtime as config

from stock_platform.domain.research_time import create_research_time_context, normalize_research_mode
from stock_platform.infrastructure.jobs.analysis_task_manager import AnalysisTaskManager, analysis_task_manager
from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase, db
from stock_platform.application.research_memory import build_research_memory, memory_context
from stock_platform.application.conversation_result_delivery import build_task_completion_message, build_task_completion_report
from stock_platform.application.user_profile_memory import UserProfileMemoryService
from stock_platform.application.stock_analysis_service import StockAnalysisService


AnalysisServiceFactory = Callable[[], StockAnalysisService]


class AnalysisTaskCancelled(Exception):
    """任务已被合并或取消，后台执行器应安静退出。"""


class AnalysisTaskService:
    """提交并跟踪单股多智能体分析任务。"""

    def __init__(
        self,
        *,
        database: StockAnalysisDatabase = db,
        task_manager: AnalysisTaskManager = analysis_task_manager,
        analysis_service_factory: AnalysisServiceFactory = StockAnalysisService,
        user_profile_memory: UserProfileMemoryService | None = None,
    ) -> None:
        self.database = database
        self.task_manager = task_manager
        self.analysis_service_factory = analysis_service_factory
        self.user_profile_memory = user_profile_memory or UserProfileMemoryService(database=database)

    def observe_user_profile(
        self,
        *,
        owner_id: str,
        query: str,
        conversation_history: list[dict[str, str]] | None = None,
        selected_model: str | None = None,
    ) -> dict:
        """从明确偏好表达中更新用户画像；失败不影响正常会话路由。"""
        return self.user_profile_memory.observe(
            owner_id=owner_id,
            query=query,
            conversation_history=conversation_history,
            selected_model=selected_model,
        )

    def get_user_profile(self, *, owner_id: str) -> dict:
        return self.user_profile_memory.get_context(owner_id)

    def create_conversation_session(self, *, owner_id: str, title: str = "投资研究会话") -> dict:
        return self.database.create_conversation_session(owner_id=owner_id, title=title)

    def list_conversation_sessions(self, *, owner_id: str, limit: int = 40) -> list[dict]:
        return self.database.list_conversation_sessions(owner_id=owner_id, limit=limit)

    def delete_conversation_session(self, *, owner_id: str, session_id: str) -> bool:
        return self.database.delete_conversation_session(owner_id=owner_id, session_id=session_id)

    def get_conversation_session(self, *, owner_id: str, session_id: str, message_limit: int = 20) -> dict | None:
        return self.database.get_conversation_session(
            owner_id=owner_id, session_id=session_id, message_limit=message_limit,
        )

    def get_latest_conversation_report(self, *, owner_id: str, session_id: str) -> dict | None:
        return self.database.get_latest_conversation_report(owner_id=owner_id, session_id=session_id)

    def append_conversation_message(
        self,
        *,
        owner_id: str,
        session_id: str,
        role: str,
        content: str,
        route_snapshot: dict | None = None,
    ) -> dict:
        return self.database.append_conversation_message(
            owner_id=owner_id, session_id=session_id, role=role,
            content=content, route_snapshot=route_snapshot,
        )

    def update_conversation_session_state(self, **kwargs) -> dict | None:
        return self.database.update_conversation_session_state(**kwargs)

    def submit(
        self,
        *,
        symbol: str,
        period: str,
        research_mode: str | None = None,
        enabled_analysts_config: Optional[dict[str, bool]] = None,
        selected_model: Optional[str] = None,
        routing_context: Optional[dict] = None,
    ) -> int:
        """创建任务并交由当前任务执行器运行，返回任务 ID。"""
        mode = normalize_research_mode(research_mode, legacy_period=period)
        research_context = create_research_time_context(mode, legacy_period=period).to_dict()
        if routing_context:
            # 路由信息属于任务的可审计上下文：会写入任务、数据快照和运行 Trace，
            # 但不会改变研究时间口径。
            research_context["routing"] = dict(routing_context)
            owner_id = str(routing_context.get("memory_owner_id") or "local-development")
            # 画像仅是表达与风险呈现约束；不会改变本次 Workflow、工具权限或
            # 当前数据事实。没有明确偏好时会得到全“未明确”的安全默认值。
            research_context["user_profile"] = self.get_user_profile(owner_id=owner_id)
        # period 只保留为图表数据周期，不能再被误当成六个岗位共用的历史窗口。
        period = str(research_context["chart_period"])
        model = selected_model or config.DEFAULT_MODEL_NAME
        enabled_analysts = enabled_analysts_config or {}
        normalized_symbol = symbol.strip().upper()

        # 单股研究在开始前只取回轻量的历史记忆索引。完整报告仍由 memory 中的
        # task_id / analysis_record_id 按需关联，避免把历史原始数据塞入 Prompt。
        routing = research_context.get("routing") if isinstance(research_context.get("routing"), dict) else {}
        if routing.get("intent") == "investment_research":
            retrieve = getattr(self.database, "retrieve_research_memories", None)
            if callable(retrieve):
                try:
                    owner_id = str(routing.get("memory_owner_id") or "local-development")
                    sub_intents = routing.get("sub_intents") or routing.get("sub_intent") or []
                    if isinstance(sub_intents, str):
                        sub_intents = [sub_intents]
                    records = retrieve(
                        owner_id=owner_id,
                        symbol=normalized_symbol,
                        sub_intents=[str(item) for item in sub_intents],
                        query=str(routing.get("query") or ""),
                    )
                    research_context["historical_memory"] = {
                        "owner_id": owner_id,
                        "stock_code": normalized_symbol,
                        "matches": memory_context(records),
                    }
                except Exception:
                    # 记忆召回不能阻断一项新的研究；失败会在后台 Trace 中可见。
                    research_context["historical_memory"] = {
                        "owner_id": str(routing.get("memory_owner_id") or "local-development"),
                        "stock_code": normalized_symbol,
                        "matches": [],
                        "retrieval_error": "historical_memory_unavailable",
                    }

        # 同一份一次性研究只应有一个后台任务。返回已存在的任务能让浏览器
        # 立即恢复真实进度，而不是把相同请求继续塞进单线程队列。
        find_active = getattr(self.database, "find_active_task", None)
        if callable(find_active):
            try:
                existing = find_active(normalized_symbol, period, mode)
            except TypeError:  # 兼容测试替身和尚未升级的仓储实现。
                existing = find_active(normalized_symbol, period)
            if existing and (existing.get("enabled_analysts") or {}) == enabled_analysts:
                merge_duplicates = getattr(self.database, "merge_queued_duplicates", None)
                if callable(merge_duplicates):
                    merge_duplicates(normalized_symbol, period, existing["id"])
                return int(existing["id"])

        clear_previous_result = getattr(self.database, "clear_transient_records_for_next_task", None)
        if callable(clear_previous_result):
            clear_previous_result()
        task_id = self.database.create_analysis_task(
            symbol=normalized_symbol,
            period=period,
            research_mode=mode,
            research_context=research_context,
            model=model,
            enabled_analysts=enabled_analysts,
            session_id=(str(routing.get("session_id")) if routing.get("session_id") else None),
            origin_message_id=(int(routing["origin_message_id"]) if routing.get("origin_message_id") else None),
        )
        try:
            self.task_manager.submit(
                task_id,
                lambda: self._run(
                    task_id=task_id,
                    symbol=normalized_symbol,
                    period=period,
                    research_mode=mode,
                    research_context=research_context,
                    enabled_analysts_config=enabled_analysts,
                    selected_model=model,
                ),
            )
        except Exception as error:
            # 数据库任务已经创建，入队失败时不能留下永久 queued 任务。
            self.database.update_analysis_task(
                task_id,
                status="failed",
                stage="任务提交失败",
                progress=100,
                error=str(error)[:2000],
            )
        return task_id

    def get_task(self, task_id: int) -> Optional[dict]:
        return self.database.get_analysis_task(task_id)

    def get_latest_active_task(self) -> Optional[dict]:
        return self.database.get_latest_active_task()

    def list_tasks(self, *, active_only: bool = False, limit: int = 20) -> list[dict]:
        return self.database.list_analysis_tasks(active_only=active_only, limit=limit)

    def list_trace_events(self, task_id: int) -> list[dict]:
        return self.database.list_trace_events(task_id)

    def list_research_memories(self, *, owner_id: str, symbol: str, limit: int = 20) -> list[dict]:
        list_memories = getattr(self.database, "list_research_memories", None)
        if not callable(list_memories):
            return []
        return list_memories(owner_id=owner_id, symbol=symbol.strip().upper(), limit=limit)

    def recover_after_restart(self) -> int:
        """将不可能继续执行的旧进程任务标记为中断。"""
        interrupted = self.database.mark_unfinished_tasks_interrupted()
        reconcile = getattr(self.database, "reconcile_task_record_references", None)
        if callable(reconcile):
            reconcile()
        return interrupted

    def _run(
        self,
        *,
        task_id: int,
        symbol: str,
        period: str,
        research_mode: str = "standard",
        research_context: dict | None = None,
        enabled_analysts_config: dict[str, bool] | None = None,
        selected_model: str = "",
    ) -> None:
        def trace(
            phase: str,
            event_type: str,
            title: str,
            payload: dict | None = None,
            *,
            actor: str | None = None,
            status: str = "completed",
        ) -> None:
            self.database.append_trace_event(
                task_id,
                phase=phase,
                event_type=event_type,
                title=title,
                payload=payload,
                actor=actor,
                status=status,
            )

        def ensure_not_cancelled() -> None:
            current = self.database.get_analysis_task(task_id)
            if current and current.get("status") == "cancelled":
                raise AnalysisTaskCancelled()

        def update_progress(stage: str, progress: int) -> None:
            # SQLite 的状态是任务是否仍被允许执行的唯一事实来源。不能只把
            # 排队记录标为 cancelled，否则旧 ThreadPoolExecutor 仍会在稍后
            # 取出 Future 并覆盖该状态。
            ensure_not_cancelled()
            self.database.update_analysis_task(
                task_id, status="running", stage=stage, progress=progress
            )

        try:
            ensure_not_cancelled()
            trace("任务", "task_started", "研究任务已启动", {
                "symbol": symbol,
                "period": period,
                "research_mode": research_mode,
                "research_context": research_context or {},
                "model": selected_model,
                "enabled_analysts": enabled_analysts_config or {},
            }, actor="orchestrator")
            routing = (research_context or {}).get("routing")
            if isinstance(routing, dict):
                workflow = routing.get("workflow") if isinstance(routing.get("workflow"), dict) else {}
                trace(
                    "任务路由",
                    "workflow_selected",
                    f"自然语言请求已路由至 {workflow.get('label', '研究 Workflow')}",
                    routing,
                    actor="intent_router",
                )
            user_profile = (research_context or {}).get("user_profile") or {}
            if isinstance(user_profile, dict):
                trace(
                    "用户画像", "profile_context_applied", "用户画像已作为研究表达约束加载",
                    {"profile": user_profile}, actor="user_profile_memory",
                )
            historical_memory = (research_context or {}).get("historical_memory") or {}
            matches = historical_memory.get("matches") if isinstance(historical_memory, dict) else []
            if matches:
                trace(
                    "长期记忆", "memory_retrieved", f"已召回 {len(matches)} 条同股历史研究记忆",
                    {"retrieval": historical_memory}, actor="research_memory",
                )
            elif isinstance(historical_memory, dict) and historical_memory:
                trace(
                    "长期记忆", "memory_not_found", "未命中可用的同股历史研究记忆",
                    {"retrieval": historical_memory}, actor="research_memory",
                )
            update_progress("正在启动分析", 1)
            result = self.analysis_service_factory().analyze(
                symbol=symbol,
                period=period,
                research_mode=research_mode,
                research_context=research_context or create_research_time_context(research_mode, legacy_period=period).to_dict(),
                enabled_analysts_config=enabled_analysts_config or {},
                selected_model=selected_model,
                progress_callback=update_progress,
                trace_callback=trace,
            )
            if not result.get("success"):
                trace("任务", "task_failed", "研究任务失败", {"error": result.get("error", "未知错误")}, actor="orchestrator", status="failed")
                self.database.update_analysis_task(
                    task_id,
                    status="failed",
                    stage="分析失败",
                    progress=100,
                    error=str(result.get("error", "未知错误"))[:2000],
                )
                return

            if result.get("saved_to_db"):
                trace("任务", "task_completed", "研究结果已写入临时会话", {"analysis_record_id": result.get("analysis_record_id")}, actor="orchestrator")
                memory_document = build_research_memory(
                    owner_id=str(((research_context or {}).get("routing") or {}).get("memory_owner_id") or "local-development"),
                    task_id=task_id,
                    analysis_record_id=int(result["analysis_record_id"]),
                    result=result,
                    research_context=research_context or {},
                )
                if memory_document is not None:
                    try:
                        memory = self.database.create_research_memory(**memory_document)
                        trace(
                            "长期记忆", "memory_created", "单股研究记忆索引已写入",
                            {
                                "memory_id": memory["id"], "task_id": task_id,
                                "analysis_record_id": result.get("analysis_record_id"),
                                "sub_intents": memory.get("sub_intents", []),
                                "tags": memory.get("tags", []),
                                "data_as_of": memory.get("data_as_of"),
                                "event_times": memory.get("event_times", []),
                            }, actor="research_memory",
                        )
                    except Exception as memory_error:
                        trace(
                            "长期记忆", "memory_write_failed", "研究完成但长期记忆写入失败",
                            {"error": str(memory_error)[:2000]}, actor="research_memory", status="failed",
                        )
                self.database.update_analysis_task(
                    task_id,
                    status="completed",
                    stage="分析完成",
                    progress=100,
                    analysis_record_id=result.get("analysis_record_id"),
                )
                # 研究台的完整报告不再由浏览器在任意时刻自动塞回聊天。任务
                # 完成后，后端只向它的来源会话交付一次用户可读摘要；原始结果
                # 仍在数据看板、过程和结论页，便于调试与追溯。
                routing = (research_context or {}).get("routing") or {}
                session_id = routing.get("session_id") if isinstance(routing, dict) else None
                if session_id:
                    try:
                        completion_report = build_task_completion_report(
                            task_id=task_id,
                            analysis_record_id=result.get("analysis_record_id"),
                            result=result,
                            research_context=research_context or {},
                        )
                        delivery = self.database.deliver_analysis_task_result(
                            task_id=task_id,
                            owner_id=str(routing.get("memory_owner_id") or "local-development"),
                            analysis_record_id=result.get("analysis_record_id"),
                            content=build_task_completion_message(
                                task_id=task_id,
                                analysis_record_id=result.get("analysis_record_id"),
                                result=result,
                                research_context=research_context or {},
                            ),
                            report=completion_report,
                        )
                        if delivery.get("delivered"):
                            trace(
                                "会话交付", "task_result_delivered", "研究结论已写回发起会话",
                                {"session_id": delivery.get("session_id"), "message_id": delivery.get("message_id")},
                                actor="conversation_delivery",
                            )
                        else:
                            trace(
                                "会话交付", "task_result_not_delivered", "研究完成，但未向会话重复交付",
                                {"reason": delivery.get("reason")}, actor="conversation_delivery",
                            )
                    except Exception as delivery_error:
                        self.database.update_analysis_task(task_id, delivery_status="failed")
                        trace(
                            "会话交付", "task_result_delivery_failed", "研究完成，但会话结论写入失败",
                            {"error": str(delivery_error)[:2000]}, actor="conversation_delivery", status="failed",
                        )
            else:
                trace("任务", "record_write_failed", "报告未能写入临时会话", {"error": result.get("db_error")}, actor="orchestrator", status="failed")
                self.database.update_analysis_task(
                    task_id,
                    status="completed",
                    stage="分析完成，但报告保存失败",
                    progress=100,
                    error=str(result.get("db_error", "报告未写入历史记录"))[:2000],
                )
        except AnalysisTaskCancelled:
            # 任务合并是正常控制流，不应把它误报成分析失败。
            return
        except Exception as error:
            trace("任务", "task_failed", "研究任务异常中断", {"error": str(error)[:2000]}, actor="orchestrator", status="failed")
            self.database.update_analysis_task(
                task_id,
                status="failed",
                stage="分析失败",
                progress=100,
                error=str(error)[:2000],
            )
