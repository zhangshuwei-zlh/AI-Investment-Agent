"""自然语言研究入口。"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from stock_platform.application.research_routing import (
    IntentRouter,
    LLMKnowledgeAnswerer,
    LLMPrimaryIntentClassifier,
    LLMReportFollowUpAnswerer,
    LLMStockResearchClassifier,
)
from stock_platform.infrastructure.security.api_security import ApiPrincipal

from ..dependencies import audit_success
from ..schemas import (
    ConversationSessionCreate,
    ConversationSessionDetailResponse,
    ConversationSessionResponse,
    ResearchQueryCreate,
    ResearchQueryResponse,
    UserProfileResponse,
)


def create_research_assistant_router(*, service: Any, security: Any, audit: Any, intent_router: IntentRouter | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/v1/research", tags=["research-assistant"])
    # 规则只能唯一判断时直达；否则主意图模型统一判断单/多任务并拆解，
    # 个股研究再由独立子意图模型结合会话上下文识别研究维度。
    intent_router = intent_router or IntentRouter(
        classifier=LLMStockResearchClassifier(),
        primary_classifier=LLMPrimaryIntentClassifier(),
        knowledge_answerer=LLMKnowledgeAnswerer(),
        report_follow_up_answerer=LLMReportFollowUpAnswerer(),
    )

    @router.get("/profile", response_model=UserProfileResponse, tags=["user-profile-memory"])
    def get_user_profile(principal: ApiPrincipal = Depends(security.require)) -> dict[str, Any]:
        """读取当前用户画像，用于验证长期记忆是否已被受控写入。"""
        get_profile = getattr(service, "get_user_profile", None)
        if not callable(get_profile):
            return {
                "industry_preferences": [], "risk_preference": "未明确",
                "investment_horizon": "未明确", "field_confidence": {}, "updated_at": None,
            }
        return get_profile(owner_id=principal.subject)

    @router.post("/sessions", response_model=ConversationSessionResponse, tags=["session-memory"])
    def create_conversation_session(
        payload: ConversationSessionCreate,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        """创建服务端会话；浏览器仅保存返回的 session_id。"""
        create_session = getattr(service, "create_conversation_session", None)
        if not callable(create_session):
            raise HTTPException(status_code=501, detail="当前服务未启用会话记忆")
        return create_session(owner_id=principal.subject, title=payload.title)

    @router.get("/sessions", response_model=list[ConversationSessionResponse], tags=["session-memory"])
    def list_conversation_sessions(
        limit: int = 40,
        principal: ApiPrincipal = Depends(security.require),
    ) -> list[dict[str, Any]]:
        list_sessions = getattr(service, "list_conversation_sessions", None)
        if not callable(list_sessions):
            raise HTTPException(status_code=501, detail="当前服务未启用会话记忆")
        return list_sessions(owner_id=principal.subject, limit=limit)

    @router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["session-memory"])
    def delete_conversation_session(
        session_id: str,
        principal: ApiPrincipal = Depends(security.require),
    ) -> None:
        delete_session = getattr(service, "delete_conversation_session", None)
        if not callable(delete_session):
            raise HTTPException(status_code=501, detail="当前服务未启用会话记忆")
        if not delete_session(owner_id=principal.subject, session_id=session_id):
            raise HTTPException(status_code=404, detail="会话不存在、已失效或无访问权限")

    @router.get("/sessions/{session_id}", response_model=ConversationSessionDetailResponse, tags=["session-memory"])
    def get_conversation_session(
        session_id: str,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        get_session = getattr(service, "get_conversation_session", None)
        session = get_session(owner_id=principal.subject, session_id=session_id, message_limit=20) if callable(get_session) else None
        if session is None:
            raise HTTPException(status_code=404, detail="会话不存在、已失效或无访问权限")
        return session

    @router.post("/query", response_model=ResearchQueryResponse)
    def submit_natural_language_query(
        payload: ResearchQueryCreate,
        request: Request,
        principal: ApiPrincipal = Depends(security.require),
    ) -> dict[str, Any]:
        """理解 Query，并为每项受控任务创建已有的研究后台任务。"""
        client_history = [{"role": item.role, "content": item.content} for item in payload.conversation_history]
        # 后端 Session 是 Router 的权威短期上下文；浏览器传入的 history 仅在
        # 首次建会话或旧客户端兼容时使用，不能覆盖已持久化的消息。
        get_session = getattr(service, "get_conversation_session", None)
        create_session = getattr(service, "create_conversation_session", None)
        session = get_session(owner_id=principal.subject, session_id=payload.session_id, message_limit=8) if payload.session_id and callable(get_session) else None
        if session is None and callable(create_session):
            session = create_session(owner_id=principal.subject)
        session_id = str((session or {}).get("id") or "")
        persisted_history = [
            {"role": item["role"], "content": item["content"]}
            for item in (session or {}).get("messages", [])
            if item.get("role") in {"user", "assistant"}
        ]
        history = persisted_history[-8:] or client_history[-8:]
        get_latest_report = getattr(service, "get_latest_conversation_report", None)
        session_report = (
            get_latest_report(owner_id=principal.subject, session_id=session_id)
            if session_id and callable(get_latest_report)
            else None
        )
        # 刷新页面后，前端未必还保留“原始研究需求”。若用户此时只补一个
        # 6 位代码，用 Session 中的 pending_query 恢复原意图，而不是把代码
        # 错当成一次新的、无上下文研究。
        raw_query = payload.query.strip()
        pending_query = str((session or {}).get("pending_query") or "").strip()
        effective_query = (
            f"原始研究需求：{pending_query}\n用户补充的沪深 A 股代码：{raw_query}"
            if pending_query and re.fullmatch(r"(?:00|30|60|68)\d{4}", raw_query)
            else raw_query
        )
        append_message = getattr(service, "append_conversation_message", None)
        origin_message = None
        if session_id and callable(append_message):
            origin_message = append_message(
                owner_id=principal.subject, session_id=session_id,
                role="user", content=raw_query, route_snapshot={},
            )
        # 画像提取独立于 Intent Router：它不会决定意图、实体或工具，只在用户
        # 明确表达偏好时更新长期记忆。单次研究一只科技股不会触发写入。
        profile_observation: dict[str, Any] = {"updated": False, "updates": []}
        observe_profile = getattr(service, "observe_user_profile", None)
        if callable(observe_profile):
            try:
                profile_observation = observe_profile(
                    owner_id=principal.subject,
                    query=payload.query,
                    conversation_history=history,
                    selected_model=payload.selected_model,
                )
            except Exception:
                # 用户画像是增强能力，不能阻断主要任务路由。
                profile_observation = {"updated": False, "updates": [], "reason": "profile_memory_unavailable"}
        get_profile = getattr(service, "get_user_profile", None)
        profile_context = get_profile(owner_id=principal.subject) if callable(get_profile) else {}
        routes = intent_router.route_many(
            effective_query,
            inherited_symbol=payload.context_symbol or (session or {}).get("recent_confirmed_security"),
            conversation_history=history,
            session_report=session_report,
            selected_model=payload.selected_model,
        )
        route_payloads: list[dict[str, Any]] = []
        created_tasks: list[dict[str, Any]] = []
        for route in routes:
            route_payload = route.to_dict()
            if route.status == "task_created" and route.entity is not None and route.workflow is not None:
                plan = route.workflow.to_dict()
                routing_context = {
                    "query": effective_query,
                    # 当前 API 鉴权主体是 P0 的 memory scope；注册/登录上线后
                    # 会替换为真实 user_id，但不能把不同用户的研究历史混在一起。
                    "memory_owner_id": principal.subject,
                    "session_id": session_id or None,
                    # 只做可追溯关联；完成结论按实际完成时间追加到会话，不能
                    # 倒插到历史消息中破坏用户阅读顺序。
                    "origin_message_id": (origin_message or {}).get("id"),
                    "user_profile": profile_context,
                    "intent": route.intent,
                    "sub_intent": route.sub_intent,
                    "entity": route.entity.to_dict(),
                    "workflow": plan,
                    "reason": route.reason,
                    "sub_intents": route.sub_intents,
                    "requested_dimensions": route.requested_dimensions,
                    "requested_capabilities": route.requested_capabilities,
                    "router_mode": route.router_mode,
                }
                task_id = service.submit(
                    symbol=route.entity.symbol,
                    period="1y",
                    research_mode="standard",
                    selected_model=payload.selected_model,
                    enabled_analysts_config=route.workflow.enabled_analysts,
                    routing_context=routing_context,
                )
                task = service.get_task(task_id)
                route_payload["task"] = task
                created_tasks.append(task)
                audit_success(audit, principal, "research_query.task_created", str(task_id), request, {
                    "symbol": route.entity.symbol,
                    "intent": route.intent,
                    "sub_intent": route.sub_intent,
                    "workflow": route.workflow.key,
                    "router_mode": route.router_mode,
                })
            else:
                audit_success(audit, principal, "research_query.routed", "no_task", request, {
                    "intent": route.intent,
                    "sub_intent": route.sub_intent,
                    "status": route.status,
                    "router_mode": route.router_mode,
                })
            route_payloads.append(route_payload)

        # 兼容原先的单任务响应；多任务时根字段只呈现会话摘要，前端从 routes[]
        # 渲染每一项的能力、补充信息和任务状态。
        response = dict(route_payloads[0])
        response["routes"] = route_payloads
        response["tasks"] = created_tasks
        response["profile_memory_updated"] = bool(profile_observation.get("updated"))
        response["session_id"] = session_id or None
        if len(route_payloads) > 1:
            response.update({
                "intent": "multi_task",
                "sub_intent": "multi_task",
                "message": _multi_task_message(route_payloads),
                "reason": "一次会话被拆解为多个独立目标，并分别经过后端实体校验和能力映射。",
                "router_mode": "conversation_llm_decomposition",
            })
        if session_id and callable(append_message):
            assistant_message = str(response["message"])
            if response["profile_memory_updated"]:
                assistant_message += "\n\n已记录你明确表达的投资偏好，后续研究会据此调整风险提示和观察周期。"
            append_message(
                owner_id=principal.subject,
                session_id=session_id,
                role="assistant",
                content=assistant_message,
                route_snapshot=_session_route_snapshot(route_payloads, created_tasks),
            )
        update_session = getattr(service, "update_conversation_session_state", None)
        if session_id and callable(update_session):
            first_stock_route = next((route for route in route_payloads if route.get("entity")), None)
            entity = (first_stock_route or {}).get("entity") or {}
            pending = "具体股票名称或代码" if any(
                route.get("status") == "clarification" and "具体股票名称或代码" in route.get("missing_information", [])
                for route in route_payloads
            ) else None
            update_session(
                owner_id=principal.subject,
                session_id=session_id,
                recent_confirmed_security=entity.get("symbol") or (session or {}).get("recent_confirmed_security"),
                pending_clarification=pending,
                pending_query=effective_query if pending else None,
                last_intent=str(response.get("intent") or ""),
            )
        return response

    return router


def _multi_task_message(routes: list[dict[str, Any]]) -> str:
    """给会话端一条简洁摘要；知识答案仍原样保留，避免用户只看到“已路由”。"""
    parts: list[str] = []
    for index, route in enumerate(routes, start=1):
        if route["status"] == "answer":
            parts.append(f"{index}. {route['message']}")
        elif route["status"] == "task_created":
            parts.append(f"{index}. {route['message']}")
        else:
            parts.append(f"{index}. {route['message']}")
    return f"我识别到 {len(routes)} 个独立目标，已分别处理：\n" + "\n".join(parts)


def _session_route_snapshot(routes: list[dict[str, Any]], tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Session 只保存路由索引，不复制任务 Context、Trace 或整份报告。"""
    return {
        "routes": [
            {
                "intent": route.get("intent"), "sub_intent": route.get("sub_intent"),
                "status": route.get("status"),
                "entity": (route.get("entity") or {}).get("symbol"),
                "workflow": ((route.get("workflow") or {}).get("key")),
            }
            for route in routes
        ],
        "task_ids": [task.get("id") for task in tasks if task.get("id") is not None],
    }
