"""基于 Claim 的受控定向质询 Agent Loop。

确定性规则先对齐命题、标的和周期，再把真正相反的 Claim 放入冲突队列。
LLM 只负责提出具体问题、申请本岗位证据和修订观点；工具权限、预算、
证据编号、停止条件和冲突裁定均由运行时控制。
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any, Callable
from uuid import uuid4

import prompts

from stock_platform.domain.research_models import (
    AgentReport,
    Challenge,
    Claim,
    DebateAction,
    DebateResolution,
)
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, DeepSeekClient
from stock_platform.research.profiles import PROFILES, RESEARCH_ROLE_KEYS
from stock_platform.tools import ToolRegistry


OPPOSITE_STANCES = {("support", "oppose"), ("oppose", "support")}
STANCE_BY_POSITION = {
    "bullish": "support",
    "bearish": "oppose",
    "neutral": "neutral",
    "unknown": "unknown",
}
DEFAULT_PROPOSITION = {
    "technical": "execution_confirmation",
    "fund_flow": "execution_confirmation",
    "market_sentiment": "execution_confirmation",
    "fundamental": "thesis_durability",
    "news": "thesis_durability",
}
DEFAULT_HORIZON = {
    "technical": "execution",
    "fund_flow": "execution",
    "market_sentiment": "execution",
    "fundamental": "thesis",
    "news": "thesis",
}
DEBATE_ACTIONS = {
    "answer", "request_evidence", "revise_claim", "withdraw_claim",
    "maintain_claim", "mark_unresolved",
}


class ConflictDetector:
    """只把同标的、同命题、同周期且方向相反的 Claim 送入讨论。"""

    def detect(self, reports: dict[str, AgentReport]) -> list[Challenge]:
        candidates: list[tuple[float, Challenge]] = []
        seen: set[tuple[str, str]] = set()
        for source_key in RESEARCH_ROLE_KEYS:
            source = reports.get(source_key)
            if not self._eligible(source):
                continue
            for target_key in PROFILES[source_key].challenge_targets:
                target = reports.get(target_key)
                if not self._eligible(target):
                    continue
                for source_claim in source.claims:
                    for target_claim in target.claims:
                        if not self._same_question(source_key, source_claim, target_key, target_claim):
                            continue
                        if not self._opposite(source, source_claim, target, target_claim):
                            continue
                        identity = tuple(sorted((source_claim.claim_id, target_claim.claim_id)))
                        if identity in seen:
                            continue
                        seen.add(identity)
                        proposition = self._proposition(source_key, source_claim)
                        horizon = self._horizon(source_key, source_claim)
                        evidence_ids = list(dict.fromkeys([
                            *source_claim.evidence_ids, *target_claim.evidence_ids,
                        ]))
                        candidates.append((min(source_claim.confidence, target_claim.confidence), Challenge(
                            challenge_id=f"ch_{uuid4().hex[:10]}",
                            from_agent=source_key,
                            target_agent=target_key,
                            source_claim_id=source_claim.claim_id,
                            target_claim_id=target_claim.claim_id,
                            proposition=proposition,
                            subject=source_claim.subject or target_claim.subject,
                            horizon=horizon,
                            challenge=(
                                f"{source.display_name}与{target.display_name}对“{proposition}”在{horizon}周期的"
                                "判断相反；请只围绕对应 Claim、证据和失效条件回应。"
                            ),
                            evidence_ids=evidence_ids,
                            severity="high",
                            issue_type="direction_conflict",
                            resolution_rule="补证后修订、撤回或维持主张；无法证实时保留未解决分歧。",
                        )))
        candidates.sort(key=lambda item: -item[0])
        return [item for _priority, item in candidates[:3]]

    @staticmethod
    def _eligible(report: AgentReport | None) -> bool:
        return bool(report and not report.failed and report.status == "completed")

    @staticmethod
    def _proposition(agent: str, claim: Claim) -> str:
        return claim.proposition or DEFAULT_PROPOSITION.get(agent, agent)

    @staticmethod
    def _horizon(agent: str, claim: Claim) -> str:
        return claim.horizon or DEFAULT_HORIZON.get(agent, "thesis")

    @classmethod
    def _same_question(cls, source_agent: str, source: Claim, target_agent: str, target: Claim) -> bool:
        if cls._proposition(source_agent, source) != cls._proposition(target_agent, target):
            return False
        if cls._horizon(source_agent, source) != cls._horizon(target_agent, target):
            return False
        return not (source.subject and target.subject and source.subject != target.subject)

    @staticmethod
    def _opposite(source_report: AgentReport, source: Claim, target_report: AgentReport, target: Claim) -> bool:
        source_stance = source.stance or STANCE_BY_POSITION.get(source_report.position, "unknown")
        target_stance = target.stance or STANCE_BY_POSITION.get(target_report.position, "unknown")
        return (source_stance, target_stance) in OPPOSITE_STANCES


class DebateAgentLoop:
    """执行一次图循环步骤；是否继续由 LangGraph 条件边决定。"""

    def __init__(
        self,
        model: str,
        *,
        client: DeepSeekClient | None = None,
        tool_registry: ToolRegistry | None = None,
        trace_callback: Callable[..., None] | None = None,
        max_rounds_per_conflict: int = 2,
        max_tool_calls_per_conflict: int = 2,
        max_total_tool_calls: int = 4,
    ) -> None:
        self.client = client or DeepSeekClient(model=model)
        self.tool_registry = tool_registry
        self.trace_callback = trace_callback
        self.max_rounds_per_conflict = max_rounds_per_conflict
        self.max_tool_calls_per_conflict = max_tool_calls_per_conflict
        self.max_total_tool_calls = max_total_tool_calls

    def _trace(
        self, event_type: str, title: str, payload: dict[str, Any], *, actor: str, status: str = "completed"
    ) -> None:
        if self.trace_callback:
            self.trace_callback("Agent Loop", event_type, title, payload, actor=actor, status=status)

    def prepare(
        self,
        reports: dict[str, AgentReport],
        stock_info: dict[str, Any],
        candidates: list[Challenge],
    ) -> dict[str, Any]:
        challenges = [self._ask_challenger(reports, stock_info, item) for item in candidates]
        return {
            "queue": [item.to_dict() for item in challenges],
            "current_index": 0,
            "total_tool_calls": 0,
            "completed": not challenges,
            "actions": [],
            "resolutions": [],
        }

    def step(
        self,
        reports: dict[str, AgentReport],
        stock_info: dict[str, Any],
        debate_state: dict[str, Any],
        runtime_context: dict[str, Any],
    ) -> dict[str, Any]:
        state = self._copy_state(debate_state)
        queue = state["queue"]
        index = int(state.get("current_index", 0))
        if index >= len(queue):
            state["completed"] = True
            return self._step_result(reports, state, runtime_context, None)

        challenge = Challenge(**queue[index])
        acting_agent = challenge.target_agent if challenge.round_count == 0 else challenge.from_agent
        target_claim_id = challenge.target_claim_id if acting_agent == challenge.target_agent else challenge.source_claim_id
        action = self._ask_agent_action(
            reports, stock_info, challenge, acting_agent, target_claim_id, runtime_context, state,
        )
        state["actions"].append(action.to_dict())

        if action.action == "request_evidence":
            updated_reports, challenge, tool_result = self._request_evidence(
                reports, challenge, action, runtime_context, state,
            )
            if tool_result.get("new_evidence"):
                queue[index] = challenge.to_dict()
                return self._step_result(updated_reports, state, runtime_context, {
                    "name": "补充证据",
                    "challenge_id": challenge.challenge_id,
                    "agent": acting_agent,
                    "action": action.to_dict(),
                    "tool_result": tool_result,
                })
            challenge.round_count += 1
            action = DebateAction(
                action="mark_unresolved", agent=acting_agent,
                challenge_id=challenge.challenge_id, target_claim_id=target_claim_id,
                reason=tool_result.get("reason", "补充证据失败"),
                evidence_ids=action.evidence_ids,
            )
        else:
            updated_reports = self._apply_action(reports, challenge, action)
            challenge.round_count += 1

        resolution = self._judge(challenge, updated_reports, action)
        if resolution is not None:
            challenge.status = resolution.status
            challenge.resolution_reason = resolution.reason
            state["resolutions"].append(resolution.to_dict())
            state["current_index"] = index + 1
        elif challenge.round_count >= self.max_rounds_per_conflict:
            challenge.status = "unresolved"
            challenge.resolution_reason = "达到最大讨论轮数，双方仍保留有证据支持的不同判断"
            state["resolutions"].append(DebateResolution(
                challenge_id=challenge.challenge_id,
                status="unresolved",
                reason=challenge.resolution_reason,
                rounds=challenge.round_count,
                remaining_uncertainty="需要新证据或后续数据验证，不能强行形成表面共识",
            ).to_dict())
            state["current_index"] = index + 1
        queue[index] = challenge.to_dict()
        state["completed"] = int(state.get("current_index", 0)) >= len(queue)
        return self._step_result(updated_reports, state, runtime_context, {
            "name": "定向质询回应",
            "challenge_id": challenge.challenge_id,
            "round": challenge.round_count,
            "agent": acting_agent,
            "action": action.to_dict(),
            "status": challenge.status,
            "resolution_reason": challenge.resolution_reason,
            "reports": {acting_agent: updated_reports[acting_agent].to_dict()} if acting_agent in updated_reports else {},
        })

    @staticmethod
    def _copy_state(state: dict[str, Any]) -> dict[str, Any]:
        return {
            **state,
            "queue": [dict(item) for item in state.get("queue", [])],
            "actions": [dict(item) for item in state.get("actions", [])],
            "resolutions": [dict(item) for item in state.get("resolutions", [])],
        }

    @staticmethod
    def _step_result(
        reports: dict[str, AgentReport],
        state: dict[str, Any],
        runtime_context: dict[str, Any],
        round_record: dict[str, Any] | None,
    ) -> dict[str, Any]:
        return {
            "reports": reports,
            "debate_state": state,
            "challenges": state.get("queue", []),
            "resolutions": state.get("resolutions", []),
            "tool_results": runtime_context.get("tool_results", {}),
            "round": round_record,
        }

    def _ask_challenger(
        self,
        reports: dict[str, AgentReport],
        stock_info: dict[str, Any],
        candidate: Challenge,
    ) -> Challenge:
        source = reports.get(candidate.from_agent)
        target = reports.get(candidate.target_agent)
        if not source or not target:
            return candidate
        messages, params = prompts.render(
            "stock.cross_challenge",
            agent={"key": source.agent, "display_name": source.display_name, "role": source.role},
            stock=stock_info,
            report=source.analysis[:3500],
            reports=[{
                "agent": target.agent,
                "display_name": target.display_name,
                "role": target.role,
                "analysis": target.analysis[:3500],
                "claims": [claim.__dict__ for claim in target.claims],
                "evidence_ids": target.evidence_ids,
            }],
        )
        self._trace("model_prompt", "已向模型发送质询问题生成 Prompt", {
            "prompt_name": "stock.cross_challenge", "messages": messages, "params": params,
        }, actor="debate_challenger")
        raw = self.client.call_api(messages, **params)
        self._trace("model_response", "模型返回质询问题", {"response": raw}, actor="debate_challenger",
                    status="failed" if str(raw).startswith(API_FAILURE_PREFIX) else "completed")
        payload = self._parse_json(raw) or {}
        for item in payload.get("challenges", []) or []:
            if not isinstance(item, dict) or str(item.get("target_agent")) != target.agent:
                continue
            text = str(item.get("challenge") or "").strip()
            if not text:
                continue
            return replace(
                candidate,
                challenge=text,
                target_claim_id=str(item.get("target_claim_id") or candidate.target_claim_id),
                evidence_ids=[
                    str(value) for value in item.get("evidence_ids", [])
                    if str(value) in source.evidence_ids
                ] or candidate.evidence_ids,
                severity=str(item.get("severity") or candidate.severity),
            )
        return candidate

    def _ask_agent_action(
        self,
        reports: dict[str, AgentReport],
        stock_info: dict[str, Any],
        challenge: Challenge,
        acting_agent: str,
        target_claim_id: str,
        runtime_context: dict[str, Any],
        state: dict[str, Any],
    ) -> DebateAction:
        base = reports[acting_agent]
        profile = PROFILES[acting_agent]
        allowed_evidence = list(dict.fromkeys(base.evidence_ids))
        messages, params = prompts.render(
            "stock.revision",
            agent={"key": base.agent, "display_name": base.display_name, "role": base.role},
            stock=stock_info,
            report=base.analysis[:4500],
            challenges=[challenge.to_dict()],
        )
        messages = [messages[0], {
            "role": "system",
            "content": self._debate_contract(
                challenge, acting_agent, target_claim_id, allowed_evidence,
                profile.allowed_tools, state,
            ),
        }, messages[1]]
        # 补证后的真实数据仍按岗位 context_builder 裁剪；不把其他岗位的
        # 原始工具响应或全局 tool_results 暴露给当前分析师。
        safe_context = {
            **runtime_context,
            "stock_info": runtime_context.get("stock_info") or stock_info,
            "indicators": runtime_context.get("indicators") or {},
        }
        evidence_context = profile.context_builder(safe_context)
        evidence_context.pop("stock", None)
        if evidence_context:
            messages.append({
                "role": "user",
                "content": "本岗位当前可用的证据材料（只可与已授权 Evidence ID 一起引用）：\n"
                + json.dumps(evidence_context, ensure_ascii=False, default=str, separators=(",", ":"))[:12000],
            })
        self._trace("model_prompt", "已向模型发送定向质询回应 Prompt", {
            "prompt_name": "stock.revision", "messages": messages, "params": params,
        }, actor=f"debate_{acting_agent}")
        raw = self.client.call_api(messages, **params)
        self._trace("model_response", "模型返回定向质询回应", {"response": raw}, actor=f"debate_{acting_agent}",
                    status="failed" if str(raw).startswith(API_FAILURE_PREFIX) else "completed")
        payload = self._parse_json(raw) or {}
        action_name = str(payload.get("action") or "").lower()
        if action_name == "request_tool":
            action_name = "request_evidence"
        elif action_name == "finalize":
            action_name = "revise_claim"
        elif action_name not in DEBATE_ACTIONS:
            action_name = "revise_claim" if payload.get("position") or payload.get("revised_analysis") else "mark_unresolved"
        evidence_ids = [
            str(value) for value in payload.get("evidence_ids", [])
            if str(value) in allowed_evidence
        ]
        return DebateAction(
            action=action_name,
            agent=acting_agent,
            challenge_id=challenge.challenge_id,
            target_claim_id=str(payload.get("target_claim_id") or target_claim_id),
            reason=str(payload.get("reason") or payload.get("response") or ""),
            tool=str(payload.get("tool")) if payload.get("tool") else None,
            response=str(payload.get("response") or payload.get("revised_analysis") or ""),
            evidence_ids=evidence_ids,
            payload=payload,
        )

    @staticmethod
    def _debate_contract(
        challenge: Challenge,
        agent: str,
        target_claim_id: str,
        evidence_ids: list[str],
        tools: tuple[str, ...],
        state: dict[str, Any],
    ) -> str:
        previous_tools = [item.get("tool") for item in challenge.tool_calls if item.get("agent") == agent]
        return f"""
你正在受控的定向质询 Agent Loop 中。原岗位提示词继续有效，并增加以下运行时约束：
1. 只处理冲突 {challenge.challenge_id}，标准命题为 {challenge.proposition}，周期为 {challenge.horizon}，目标 Claim 为 {target_claim_id}。
2. 只能引用证据编号：{evidence_ids or ['无']}。不得把其他分析师的推断当作事实。
3. 可申请的本岗位工具：{list(tools) or ['无']}；本冲突已申请：{previous_tools or ['无']}。
4. 允许动作：answer、request_evidence、revise_claim、withdraw_claim、maintain_claim、mark_unresolved。
5. request_evidence 时只输出 tool 和 reason；运行时决定是否授权。其他动作必须说明 response，并在修改观点时输出 position、confidence、claims。
6. 当前全局补证调用数：{state.get('total_tool_calls', 0)}。只输出一个 JSON 对象，不输出 Markdown 或隐藏推理过程。
""".strip()

    def _request_evidence(
        self,
        reports: dict[str, AgentReport],
        challenge: Challenge,
        action: DebateAction,
        runtime_context: dict[str, Any],
        state: dict[str, Any],
    ) -> tuple[dict[str, AgentReport], Challenge, dict[str, Any]]:
        agent = action.agent
        tool = action.tool or ""
        profile = PROFILES[agent]
        if tool not in profile.allowed_tools:
            return reports, challenge, {"new_evidence": False, "reason": f"{agent} 无权调用 {tool or '未指定工具'}"}
        if self.tool_registry is None:
            return reports, challenge, {"new_evidence": False, "reason": "讨论运行时未配置工具注册表"}
        if len(challenge.tool_calls) >= self.max_tool_calls_per_conflict:
            return reports, challenge, {"new_evidence": False, "reason": "已达到本冲突补证上限"}
        if int(state.get("total_tool_calls", 0)) >= self.max_total_tool_calls:
            return reports, challenge, {"new_evidence": False, "reason": "已达到本次研究讨论补证总上限"}
        if any(item.get("agent") == agent and item.get("tool") == tool for item in challenge.tool_calls):
            return reports, challenge, {"new_evidence": False, "reason": "同一分析师不得为同一冲突重复申请同一工具"}

        record = {"agent": agent, "tool": tool, "status": "failed"}
        try:
            result = self.tool_registry.execute(agent, tool, *self._tool_args(tool, runtime_context))
            item = result.to_dict() if hasattr(result, "to_dict") else dict(result)
        except Exception as exc:
            record["reason"] = str(exc)[:300]
            challenge.tool_calls.append(record)
            state["total_tool_calls"] = int(state.get("total_tool_calls", 0)) + 1
            return reports, challenge, {"new_evidence": False, "reason": record["reason"], **record}

        state["total_tool_calls"] = int(state.get("total_tool_calls", 0)) + 1
        record.update({
            "status": "completed" if item.get("success") else "failed",
            "source": item.get("source", "unknown"),
            "quality": item.get("quality", "unknown"),
        })
        challenge.tool_calls.append(record)
        if not item.get("success") or item.get("data") is None:
            return reports, challenge, {"new_evidence": False, "reason": str(item.get("error") or "工具没有返回可用数据"), **record}

        evidence_ids = [
            str(value.get("evidence_id")) for value in item.get("evidence", [])
            if isinstance(value, dict) and value.get("evidence_id")
        ]
        if not evidence_ids:
            return reports, challenge, {"new_evidence": False, "reason": "工具结果没有可审计 Evidence ID", **record}
        runtime_context.setdefault("tool_results", {})[tool] = item
        self._merge_tool_data(tool, item.get("data"), runtime_context)
        challenge.requested_evidence.extend(value for value in evidence_ids if value not in challenge.requested_evidence)
        challenge.response_evidence_ids.extend(value for value in evidence_ids if value not in challenge.response_evidence_ids)
        base = reports[agent]
        updated_report = replace(
            base,
            evidence_ids=list(dict.fromkeys([*base.evidence_ids, *evidence_ids])),
            tool_calls=[*base.tool_calls, record],
        )
        return {**reports, agent: updated_report}, challenge, {"new_evidence": True, "evidence_ids": evidence_ids, **record}

    def _apply_action(
        self,
        reports: dict[str, AgentReport],
        challenge: Challenge,
        action: DebateAction,
    ) -> dict[str, AgentReport]:
        base = reports[action.agent]
        if action.action == "withdraw_claim":
            claims = [claim for claim in base.claims if claim.claim_id != action.target_claim_id]
            updated = replace(
                base,
                claims=claims,
                position="neutral" if not claims else base.position,
                confidence=min(base.confidence, 0.45),
                analysis=action.response or f"撤回证据不足的主张 {action.target_claim_id}",
                revised=True,
            )
            return {**reports, action.agent: updated}
        if action.action in {"mark_unresolved", "maintain_claim", "answer"}:
            updated = replace(
                base,
                analysis=action.response or base.analysis,
                revised=action.action != "mark_unresolved" or base.revised,
            )
            return {**reports, action.agent: updated}
        return {**reports, action.agent: self._merge_revision(base, action.payload, challenge, action.target_claim_id)}

    @staticmethod
    def _merge_revision(
        base: AgentReport,
        payload: dict[str, Any],
        challenge: Challenge,
        target_claim_id: str,
    ) -> AgentReport:
        position = str(payload.get("position", base.position)).lower()
        if position not in {"bullish", "neutral", "bearish", "unknown"}:
            position = "unknown"
        try:
            confidence = max(0.0, min(1.0, float(payload.get("confidence", base.confidence))))
        except (TypeError, ValueError):
            confidence = base.confidence
        allowed_evidence = set(base.evidence_ids)
        revised_claims: list[Claim] = []
        for index, item in enumerate(payload.get("claims", []) or [], start=1):
            if not isinstance(item, dict) or not item.get("statement"):
                continue
            ids = [str(value) for value in item.get("evidence_ids", []) if str(value) in allowed_evidence]
            if not ids:
                continue
            old = next((claim for claim in base.claims if claim.claim_id == target_claim_id), None)
            try:
                claim_confidence = max(0.0, min(1.0, float(item.get("confidence", confidence))))
            except (TypeError, ValueError):
                claim_confidence = confidence
            revised_claims.append(Claim(
                claim_id=str(item.get("claim_id") or f"{base.agent}_rev_{index}_{uuid4().hex[:6]}"),
                statement=str(item["statement"]), evidence_ids=ids,
                confidence=claim_confidence,
                kind=str(item.get("kind") or (old.kind if old else "inference")),
                data_period=str(item.get("data_period")) if item.get("data_period") else (old.data_period if old else None),
                invalidation_conditions=[str(value) for value in item.get("invalidation_conditions", []) if value]
                or (old.invalidation_conditions if old else []),
                proposition=str(item.get("proposition") or (old.proposition if old else challenge.proposition)),
                subject=str(item.get("subject") or (old.subject if old else challenge.subject)),
                horizon=str(item.get("horizon") or (old.horizon if old else challenge.horizon)),
                stance=str(item.get("stance") or STANCE_BY_POSITION.get(position, "unknown")),
                version=(old.version + 1) if old else 1,
                supersedes_claim_id=old.claim_id if old else target_claim_id or None,
            ))
        if revised_claims:
            untouched = [claim for claim in base.claims if claim.claim_id != target_claim_id]
            claims = [*untouched, *revised_claims]
        else:
            claims = []
            for claim in base.claims:
                if claim.claim_id == target_claim_id or (
                    claim.proposition == challenge.proposition and claim.horizon == challenge.horizon
                ):
                    claims.append(replace(
                        claim,
                        stance=STANCE_BY_POSITION.get(position, "unknown"),
                        version=claim.version + 1,
                        supersedes_claim_id=claim.claim_id,
                    ))
                else:
                    claims.append(claim)
        return replace(
            base,
            analysis=str(payload.get("revised_analysis") or payload.get("response") or base.analysis),
            position=position,
            confidence=confidence,
            claims=claims,
            risks=[str(item) for item in payload.get("risks", []) if item] or base.risks,
            missing_data=[str(item) for item in payload.get("missing_data", []) if item] or base.missing_data,
            revised=True,
        )

    @staticmethod
    def _judge(
        challenge: Challenge,
        reports: dict[str, AgentReport],
        action: DebateAction,
    ) -> DebateResolution | None:
        if action.action == "withdraw_claim":
            return DebateResolution(challenge.challenge_id, "resolved", "一方撤回了证据不足的原主张", challenge.round_count)
        if action.action == "mark_unresolved":
            return DebateResolution(
                challenge.challenge_id, "unresolved", action.reason or "当前证据无法解决冲突",
                challenge.round_count, "需要新的可核验证据",
            )
        source = reports.get(challenge.from_agent)
        target = reports.get(challenge.target_agent)
        if not source or not target:
            return DebateResolution(challenge.challenge_id, "invalid", "冲突参与者报告不存在", challenge.round_count)
        source_stance = DebateAgentLoop._claim_stance(source, challenge.source_claim_id, challenge)
        target_stance = DebateAgentLoop._claim_stance(target, challenge.target_claim_id, challenge)
        if (source_stance, target_stance) not in OPPOSITE_STANCES:
            return DebateResolution(
                challenge.challenge_id, "resolved", "质询后双方不再对同一命题持直接相反立场",
                challenge.round_count,
            )
        return None

    @staticmethod
    def _claim_stance(report: AgentReport, claim_id: str, challenge: Challenge) -> str:
        claim = next((item for item in report.claims if item.claim_id == claim_id), None)
        if claim is None:
            claim = next((item for item in report.claims if (
                item.proposition == challenge.proposition and item.horizon == challenge.horizon
            )), None)
        return (claim.stance if claim else None) or STANCE_BY_POSITION.get(report.position, "unknown")

    @staticmethod
    def _tool_args(tool: str, context: dict[str, Any]) -> tuple[Any, ...]:
        symbol = (context.get("stock_info") or {}).get("symbol") or context.get("symbol")
        if tool == "get_stock_snapshot":
            return symbol, context.get("period", "1y")
        if tool == "get_market_sentiment":
            return symbol, context.get("stock_data"), True
        if tool == "get_fund_flow":
            return symbol, True, context.get("stock_data")
        if tool in {"get_quarterly_reports", "get_stock_news", "get_risk_data"}:
            return symbol, True
        return (symbol,)

    @staticmethod
    def _merge_tool_data(tool: str, data: Any, context: dict[str, Any]) -> None:
        key_by_tool = {
            "get_financial_data": "financial_data",
            "get_quarterly_reports": "quarterly_data",
            "get_fund_flow": "fund_flow_data",
            "get_market_sentiment": "sentiment_data",
            "get_stock_news": "news_data",
            "get_risk_data": "risk_data",
        }
        if tool == "get_stock_snapshot" and isinstance(data, dict):
            context.update({key: data[key] for key in ("stock_info", "stock_data", "indicators") if key in data})
        elif tool in key_by_tool:
            context[key_by_tool[tool]] = data

    @staticmethod
    def _parse_json(raw: str) -> dict[str, Any] | None:
        if not raw or raw.startswith(API_FAILURE_PREFIX):
            return None
        match = re.search(r"\{[\s\S]*\}", raw)
        if not match:
            return None
        try:
            value = json.loads(match.group())
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None


# 兼容旧导入名；新图使用 DebateAgentLoop 的逐步接口。
TargetedDebate = DebateAgentLoop
