"""受限的专业分析师运行时。

它把“岗位 Prompt 调一次模型”升级为可审计的 Agent：模型只能在声明的
工具白名单内提出补数申请，运行时负责权限、预算、缓存和报告校验。模型
从不直接访问网络、数据库或其他岗位的原始数据。
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from typing import Any, Callable
from uuid import uuid4

import prompts

from stock_platform.domain.research_models import AgentReport, Claim
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, DeepSeekClient
from stock_platform.research.contracts import EvidencePacket, QualityGateResult
from stock_platform.research.data_capability import DataCapabilityEvaluator
from stock_platform.research.output_schema import structured_result_contract, validate_role_result
from stock_platform.research.profiles import AnalystProfile
from stock_platform.tools import ToolRegistry


POSITIONS = {"bullish", "neutral", "bearish", "unknown"}
RISK_LEVELS = {"green", "yellow", "red", "unknown"}
STANCE_BY_POSITION = {
    "bullish": "support",
    "bearish": "oppose",
    "neutral": "neutral",
    "unknown": "unknown",
}
DEFAULT_PROPOSITION_BY_AGENT = {
    "technical": "execution_confirmation",
    "fund_flow": "execution_confirmation",
    "market_sentiment": "execution_confirmation",
    "fundamental": "thesis_durability",
    "news": "thesis_durability",
}
ALLOWED_PROPOSITIONS_BY_AGENT = {
    "technical": {"execution_confirmation", "trend_state"},
    "fund_flow": {"execution_confirmation", "liquidity_state"},
    "market_sentiment": {"execution_confirmation", "sentiment_state"},
    "fundamental": {"thesis_durability", "earnings_quality"},
    "news": {"thesis_durability", "event_impact"},
}
DEFAULT_HORIZON_BY_AGENT = {
    "technical": "execution",
    "fund_flow": "execution",
    "market_sentiment": "execution",
    "fundamental": "thesis",
    "news": "thesis",
}


class ReportValidationError(ValueError):
    """模型输出无法成为可审计的岗位报告。"""


class SpecialistAgentRuntime:
    """运行一个具有明确岗位边界的专业分析师。"""

    def __init__(
        self,
        profile: AnalystProfile,
        *,
        client: DeepSeekClient,
        tool_registry: ToolRegistry | None = None,
        trace_callback: Callable[..., None] | None = None,
    ) -> None:
        self.profile = profile
        self.client = client
        self.tool_registry = tool_registry
        self.trace_callback = trace_callback
        self.subject = ""

    def run(self, context: dict[str, Any]) -> AgentReport:
        working = dict(context)
        self.subject = str((working.get("stock_info") or {}).get("symbol") or working.get("symbol") or "")
        tool_calls: list[dict[str, Any]] = []
        evidence_ids = list(working.get("evidence_ids_by_agent", {}).get(self.profile.key, []))

        # 先确保岗位的最低数据要求。当前服务会预取数据；这一步仍保留，
        # 以便未来图节点按岗位延迟取数时分析师可独立工作。
        quality = self._ensure_required_tools(working, evidence_ids, tool_calls)
        self._trace("Agent 输入", "agent_context", "分析师已获得研究材料与工具权限", {
            "required_tools": self.profile.required_tools,
            "allowed_tools": self.profile.allowed_tools,
            "available_tools": list((working.get("tool_results") or {}).keys()),
            "evidence_ids": evidence_ids,
            "data_quality": quality.__dict__,
        })
        for round_index in range(self.profile.max_tool_rounds + 1):
            payload = self._call_for_action(working, evidence_ids, quality, tool_calls)
            action = str(payload.get("action", "finalize"))
            if action == "request_tool":
                tool = str(payload.get("tool") or "")
                if round_index >= self.profile.max_tool_rounds:
                    payload = self._insufficient_payload(
                        f"已达到 {self.profile.display_name} 的补数上限，未执行 {tool or '未指定工具'}"
                    )
                    report = self._report_from_payload(payload, evidence_ids, quality, tool_calls, working)
                    self._trace("兜底规则", "rule_hit", "达到岗位补数上限，强制降级", {"max_tool_rounds": self.profile.max_tool_rounds, "report": report.to_dict()})
                    return report
                if not self._request_tool(tool, working, evidence_ids, tool_calls):
                    payload = self._insufficient_payload(f"无权、无效或调用失败的补数工具：{tool or '未指定'}")
                    report = self._report_from_payload(payload, evidence_ids, quality, tool_calls, working)
                    self._trace("兜底规则", "rule_hit", "补数工具无权、无效或失败，强制降级", {"tool": tool, "report": report.to_dict()})
                    return report
                quality = self._quality_gate(working)
                continue
            report = self._report_from_payload(payload, evidence_ids, quality, tool_calls, working)
            self._trace("独立研究", "agent_report", "分析师结构化报告已生成", report.to_dict(), status="failed" if report.failed else "completed")
            return report

        report = self._report_from_payload(
            self._insufficient_payload("岗位运行未能形成有效报告"), evidence_ids, quality, tool_calls, working
        )
        self._trace("兜底规则", "rule_hit", "岗位循环未形成有效报告，按证据不足处理", report.to_dict(), status="failed")
        return report

    def _ensure_required_tools(
        self,
        context: dict[str, Any],
        evidence_ids: list[str],
        tool_calls: list[dict[str, Any]],
    ) -> QualityGateResult:
        for tool in self.profile.required_tools:
            if self._tool_available(tool, context):
                continue
            self._request_tool(tool, context, evidence_ids, tool_calls, required=True)
        return self._quality_gate(context)

    def _tool_available(self, tool: str, context: dict[str, Any]) -> bool:
        result = (context.get("tool_results") or {}).get(tool)
        return bool(result and result.get("success") and result.get("data") is not None)

    def _quality_gate(self, context: dict[str, Any]) -> QualityGateResult:
        tool_results = context.get("tool_results") or {}
        missing = [tool for tool in self.profile.required_tools if not self._tool_available(tool, context)]
        warnings = []
        for tool in self.profile.required_tools:
            result = tool_results.get(tool) or {}
            if result and result.get("quality") not in {"available", "runtime", "complete", "unknown"}:
                warnings.append(f"{tool} 数据质量：{result.get('quality')}")
        capability = DataCapabilityEvaluator().evaluate(self.profile.key, context)
        warnings.extend(capability.reasons)
        return QualityGateResult(
            # 工具存在不代表数据足够；反过来，历史窗口较短也不等于失败。
            # 只有无数据、标的错误等 unavailable 才是硬性阻断。
            passed=not missing and not capability.is_hard_blocked,
            status=capability.level,
            missing_requirements=missing,
            warnings=list(dict.fromkeys(warnings)),
            capability=capability.to_dict(),
        )

    def _call_for_action(
        self,
        context: dict[str, Any],
        evidence_ids: list[str],
        quality: QualityGateResult,
        tool_calls: list[dict[str, Any]],
    ) -> dict[str, Any]:
        prompt_context = self.profile.context_builder(context)
        messages, params = prompts.render(self.profile.prompt_name, **prompt_context)
        # 原岗位提示词在前，运行时契约作为更高优先级的第二条 system 消息，
        # 再给用户材料；不修改 prompts/stock 中原有业务内容。
        messages = [messages[0], {
            "role": "system",
            "content": self._runtime_contract(context, evidence_ids, quality, tool_calls),
        }, messages[1]]
        # 原有 stock.technical 提示词只消费指标截面。为不改写用户已有的
        # Prompt，这里以独立的、只读补充材料形式提供真实 K 线序列；其他
        # 岗位仍只看到其 profile 定义的数据边界。
        if self.profile.key == "technical" and prompt_context.get("technical_series"):
            messages.append({
                "role": "user",
                "content": "技术岗位补充材料：以下为本次快照的近期 OHLCV 与均线序列，只可据此判断趋势和量价，不能补造缺失行情。\n"
                + json.dumps(prompt_context["technical_series"], ensure_ascii=False, separators=(",", ":")),
            })
        self._trace("模型调用", "model_prompt", "已向模型发送分析师 Prompt", {
            "prompt_name": self.profile.prompt_name,
            "prompt_context": prompt_context,
            "messages": messages,
            "params": params,
        })
        raw = self.client.call_api(messages, **params)
        self._trace("模型调用", "model_response", "模型返回原始输出", {"response": raw}, status="failed" if str(raw).startswith(API_FAILURE_PREFIX) else "completed")
        payload = self._parse_json(raw)
        if payload is not None and payload.get("action") in {"request_tool", "finalize", "insufficient_data"}:
            return payload

        # 结构化失败不是静默降级为 unknown：只允许一次 JSON 修复，再失败即
        # 明确标记该领域不足，避免把不可用文本伪装成专业观点。
        repaired = self._repair_json(raw, evidence_ids)
        return repaired if repaired is not None else self._insufficient_payload("模型未返回可校验的结构化报告", raw)

    def _runtime_contract(
        self,
        context: dict[str, Any],
        evidence_ids: list[str],
        quality: QualityGateResult,
        tool_calls: list[dict[str, Any]],
    ) -> str:
        tools = ", ".join(self.profile.allowed_tools) or "无"
        missing = "、".join(quality.missing_requirements) or "无"
        capability = quality.capability or {}
        allowed_scope = "；".join(capability.get("allowed_scope", [])) or "无"
        restricted_scope = "；".join(capability.get("restricted_scope", [])) or "无"
        capability_reasons = "；".join(capability.get("reasons", [])) or "无"
        capability_level = capability.get("level", quality.status)
        time_context = context.get("research_context") or {}
        as_of = time_context.get("as_of", "未声明")
        thesis = time_context.get("thesis_horizon", "未声明")
        execution = time_context.get("execution_horizon", "未声明")
        historical_memory = time_context.get("historical_memory") or {}
        historical_matches = historical_memory.get("matches", []) if isinstance(historical_memory, dict) else []
        history_summary = json.dumps(historical_matches[:3], ensure_ascii=False, separators=(",", ":")) if historical_matches else "无"
        user_profile = time_context.get("user_profile") or {}
        profile_summary = json.dumps(user_profile, ensure_ascii=False, separators=(",", ":")) if isinstance(user_profile, dict) else "无"
        lookback = "；".join(f"{key}：{value}" for key, value in self.profile.lookback_policy.items())
        propositions = sorted(ALLOWED_PROPOSITIONS_BY_AGENT.get(
            self.profile.key,
            {DEFAULT_PROPOSITION_BY_AGENT.get(self.profile.key, self.profile.key)},
        ))
        return f"""
你在受控研究运行时中担任{self.profile.display_name}。前面的岗位提示词保留其原有业务范围；以下为运行时约束：
1. 共同研究截止时点（as_of）：{as_of}；投资逻辑周期：{thesis}；短期执行观察：{execution}。不得引用晚于 as_of 的事实；若来源时间无法确认，必须列为数据缺口。
2. 本岗位历史回看策略：{lookback}。它是岗位专属窗口，不要求与其他岗位一致。
3. 只能使用本岗位提供的材料，不能编造数字、来源或其他领域事实。系统会在报告入库时绑定本岗位实际取得的数据来源，无需输出任何事实或证据编号。
4. 可申请的补数工具仅有：{tools}。已执行工具：{[item.get('tool') for item in tool_calls]}。
5. 关键缺口：{missing}。
6. 本次数据能力等级：{capability_level}。允许输出范围：{allowed_scope}。禁止或限制的范围：{restricted_scope}。降级原因：{capability_reasons}。
   数据能力是硬约束：snapshot/limited 仍可描述允许范围内的事实和观察，不得因数据不完整而编造完整趋势；也不得对限制范围作推断。
7. proposition 只能从 {propositions} 中选择；horizon 只能是 thesis 或 execution。更细的数据期间写入 data_period。
8. 只输出一个 JSON 对象，不能使用 Markdown 或输出隐藏推理过程。
9. 可参考以下同股历史研究索引，但它不是当前事实，也不能替代本次工具数据。若本次证据能够验证或削弱历史结论，可在 analysis 中明确说明变化；若无法验证，必须说明数据不足。历史记忆：{history_summary}
10. 可参考用户画像来调整风险提示和“需要关注的时间尺度”的表达；它不代表市场事实、不能改变数据结论、不能替用户做交易决策，也不能据此推荐股票。字段为“未明确”时不得猜测。用户画像：{profile_summary}
11. report.structured_result 必须使用本岗位专属结构，字段为：{structured_result_contract(self.profile.key)}。这些字段用于用户报告分点展示，不能用一段长文本代替，也不能输出其他岗位的判断。

若证据不足且需要补数：
{{"action":"request_tool","tool":"允许的工具名","reason":"缺失数据及用途"}}

若无法在当前证据下形成专业判断：
{{"action":"insufficient_data","reason":"原因","report":{{"analysis":"仅描述已知范围","position":"unknown","claims":[],"risks":[],"missing_data":["缺失项"]}}}}

若可以报告：
{{
  "action":"finalize",
  "report":{{
    "analysis":"本领域结论摘要（只基于已有证据）",
    "position":"bullish|neutral|bearish|unknown",
    "claims":[{{"statement":"可核验主张","proposition":"标准命题，如 execution_confirmation 或 thesis_durability","subject":"{context.get('symbol') or (context.get('stock_info') or {}).get('symbol', '')}","horizon":"thesis|execution|明确周期","stance":"support|oppose|neutral|unknown","kind":"fact|inference|assumption","data_period":"证据覆盖期间","invalidation_conditions":["失效条件"]}}],
    "risks":["本领域风险"],
    "missing_data":["仍缺少的数据"],
    "structured_result":{{"schema_version":1,"本岗位字段":"按岗位提示词定义输出"}},
    "risk_level":"unknown（风险等级由研究后的独立风险审查器生成）",
    "risk_constraints":[],
    "action_allowed":null
  }}
}}
""".strip()

    def _repair_json(self, raw: str, evidence_ids: list[str]) -> dict[str, Any] | None:
        messages = [
            {"role": "system", "content": "你是结构化研究报告校验器。仅修复格式，不补充任何事实；只输出 JSON。"},
            {"role": "user", "content": f"可引用证据：{evidence_ids}\n原始输出：\n{raw}\n\n请转换为 action/report JSON。"},
        ]
        self._trace("模型调用", "model_prompt", "结构化输出校验失败，发送一次 JSON 修复请求", {"messages": messages, "params": {"temperature": 0.0, "max_tokens": 1800}})
        response = self.client.call_api(messages, temperature=0.0, max_tokens=1800)
        self._trace("模型调用", "model_response", "JSON 修复响应已返回", {"response": response}, status="failed" if str(response).startswith(API_FAILURE_PREFIX) else "completed")
        return self._parse_json(response)

    @staticmethod
    def _parse_json(raw: str) -> dict[str, Any] | None:
        if not raw or raw.startswith(API_FAILURE_PREFIX):
            return None
        match = re.search(r"\{[\s\S]*\}", raw)
        if not match:
            return None
        try:
            parsed = json.loads(match.group())
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def _request_tool(
        self,
        tool: str,
        context: dict[str, Any],
        evidence_ids: list[str],
        tool_calls: list[dict[str, Any]],
        *,
        required: bool = False,
    ) -> bool:
        if tool not in self.profile.allowed_tools or self.tool_registry is None:
            self._trace("工具调用", "tool_denied", "工具调用被岗位权限拒绝", {"tool": tool, "allowed_tools": self.profile.allowed_tools}, status="failed")
            return False
        if self._tool_available(tool, context):
            tool_calls.append({"tool": tool, "status": "cached", "required": required})
            self._trace("工具调用", "tool_result", "复用已获取的数据工具结果", {"tool": tool, "status": "cached", "required": required})
            return True
        try:
            self._trace("工具调用", "tool_requested", "分析师请求获取数据", {"tool": tool, "args": self._tool_args(tool, context), "required": required})
            result = self.tool_registry.execute(self.profile.key, tool, *self._tool_args(tool, context))
        except Exception as exc:
            tool_calls.append({"tool": tool, "status": "failed", "reason": str(exc)[:300], "required": required})
            self._trace("工具调用", "tool_result", "数据工具调用异常", {"tool": tool, "error": str(exc)[:2000], "required": required}, status="failed")
            return False
        item = result.to_dict() if hasattr(result, "to_dict") else dict(result)
        context.setdefault("tool_results", {})[tool] = item
        self._merge_tool_data(tool, item.get("data"), context)
        new_ids = [str(e.get("evidence_id")) for e in item.get("evidence", []) if e.get("evidence_id")]
        evidence_ids.extend(value for value in new_ids if value not in evidence_ids)
        tool_calls.append({
            "tool": tool,
            "status": "completed" if item.get("success") else "failed",
            "source": item.get("source", "unknown"),
            "quality": item.get("quality", "unknown"),
            "latency_ms": item.get("latency_ms", 0),
            "required": required,
        })
        self._trace("工具调用", "tool_result", "数据工具调用已返回", {"tool": tool, "required": required, "result": item}, status="completed" if item.get("success") else "failed")
        quality = str(item.get("quality", "unknown"))
        if not item.get("success") or quality in {"partial", "degraded", "failed", "unverified"}:
            self._trace("兜底规则", "rule_hit", "数据质量触发研究降级约束", {
                "rule": "data_quality_degradation",
                "tool": tool,
                "source": item.get("source", "unknown"),
                "quality": quality,
                "success": bool(item.get("success")),
                "effect": "该岗位将把数据缺口写入报告；最终 Coverage 与 Risk Gate 决定是否限制结论。",
                "error": item.get("error"),
            }, status="failed" if not item.get("success") else "completed")
        return bool(item.get("success") and item.get("data") is not None)

    def _trace(self, phase: str, event_type: str, title: str, payload: dict[str, Any], *, status: str = "completed") -> None:
        if self.trace_callback:
            self.trace_callback(phase, event_type, title, payload, actor=self.profile.key, status=status)

    @staticmethod
    def _tool_args(tool: str, context: dict[str, Any]) -> tuple[Any, ...]:
        symbol = context["stock_info"].get("symbol") or context.get("symbol")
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

    def _report_from_payload(
        self,
        payload: dict[str, Any],
        evidence_ids: list[str],
        quality: QualityGateResult,
        tool_calls: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> AgentReport:
        action = str(payload.get("action", "finalize"))
        if action not in {"finalize", "insufficient_data"}:
            action = "insufficient_data"
        body = payload.get("report") if isinstance(payload.get("report"), dict) else {}
        # 大盘环境与资金流向都是辅助确认层。只要工具已经返回任一有效维度，
        # 模型就应保留该范围内的观察和数据缺口，而不能因缺少长周期字段把
        # 已有证据标成失败。真正没有数据时 capability 为 unavailable，仍沿用
        # insufficient_data。
        auxiliary_observation = (
            self.profile.key in {"fund_flow", "market_sentiment"}
            and action == "insufficient_data"
            and quality.passed
            and str((quality.capability or {}).get("level")) in {"snapshot", "limited"}
        )
        if action == "insufficient_data":
            body = {**body, "missing_data": [*body.get("missing_data", []), payload.get("reason", "证据不足")]}
            if auxiliary_observation:
                action = "finalize"
        try:
            report = self._validate_report(body, evidence_ids, quality, tool_calls, insufficient=action == "insufficient_data")
        except ReportValidationError as exc:
            return AgentReport(
                agent=self.profile.key,
                display_name=self.profile.display_name,
                role=self.profile.role,
                analysis=str(body.get("analysis") or "未能形成可校验的本领域报告"),
                evidence_ids=evidence_ids,
                missing_data=[str(exc)],
                failed=True,
                error=str(exc),
                status="failed",
                data_quality=quality.status,
                tool_calls=tool_calls,
            )
        if self.profile.key == "technical":
            # 价格、形态状态和观察带均由后端事实规则生成；模型只能解释，
            # 不能把任意均线或布林带拼成一个看似精确的买入区间。
            prompt_context = self.profile.context_builder(context)
            policy = prompt_context.get("entry_policy") if isinstance(prompt_context, dict) else None
            if isinstance(policy, dict):
                structured = dict(report.structured_result or {})
                model_entry = structured.get("entry_assessment") if isinstance(structured.get("entry_assessment"), dict) else {}
                structured["current_price"] = policy.get("current_price")
                structured["price_as_of"] = (prompt_context.get("meta") or {}).get("as_of")
                structured["trend_state"] = (structured.get("current_trend") or {}).get("status") or (prompt_context.get("trend") or {}).get("trend_flag")
                structured["entry_assessment"] = {
                    **policy,
                    # 允许模型压缩解释，但不允许覆盖规则、价格或条件。
                    "conclusion": str(model_entry.get("conclusion") or policy.get("conclusion") or ""),
                }
                report.structured_result = structured
        return report

    def _validate_report(
        self,
        body: dict[str, Any],
        evidence_ids: list[str],
        quality: QualityGateResult,
        tool_calls: list[dict[str, Any]],
        *,
        insufficient: bool,
    ) -> AgentReport:
        if not isinstance(body, dict):
            raise ReportValidationError("报告主体必须是 JSON 对象")
        position = str(body.get("position", "unknown")).lower()
        if position not in POSITIONS:
            raise ReportValidationError("position 必须是 bullish/neutral/bearish/unknown")
        try:
            confidence = max(0.0, min(1.0, float(body.get("confidence", 0.0))))
        except (TypeError, ValueError) as exc:
            raise ReportValidationError("confidence 必须为 0 到 1 的数字") from exc
        capability = quality.capability or {}
        multiplier = float(capability.get("confidence_multiplier", 1.0) or 0.0)
        # 模型可以给出其在既有证据内的主观把握；系统再按实际数据能力
        # 收缩它，避免 13 日资金流被包装成高置信度中期趋势。
        confidence = round(confidence * max(0.0, min(1.0, multiplier)), 4)
        claims: list[Claim] = []
        allowed_evidence = set(evidence_ids)
        for index, item in enumerate(body.get("claims", []) or [], start=1):
            if not isinstance(item, dict) or not item.get("statement"):
                continue
            claim_evidence = [str(value) for value in item.get("evidence_ids", []) if str(value) in allowed_evidence]
            # 证据来源由运行时绑定，避免要求模型选择或伪造内部事实编号。
            # 老 Prompt 仍可显式提供 evidence_ids，新的岗位 Prompt 则无需知道它们。
            if not claim_evidence and allowed_evidence:
                claim_evidence = list(evidence_ids)
            # 没有任何岗位数据来源时，推断/事实不能进入讨论。
            if not claim_evidence:
                continue
            claim_confidence = item.get("confidence", confidence)
            try:
                claim_confidence = max(0.0, min(1.0, float(claim_confidence))) * max(0.0, min(1.0, multiplier))
            except (TypeError, ValueError):
                claim_confidence = confidence
            kind = str(item.get("kind", "inference"))
            if kind not in {"fact", "inference", "assumption"}:
                kind = "inference"
            stance = str(item.get("stance") or STANCE_BY_POSITION.get(position, "unknown")).lower()
            if stance not in {"support", "oppose", "neutral", "unknown"}:
                stance = "unknown"
            try:
                version = max(1, int(item.get("version", 1) or 1))
            except (TypeError, ValueError):
                version = 1
            allowed_propositions = ALLOWED_PROPOSITIONS_BY_AGENT.get(self.profile.key, set())
            proposition = str(item.get("proposition") or "")
            if proposition not in allowed_propositions:
                proposition = DEFAULT_PROPOSITION_BY_AGENT.get(self.profile.key, self.profile.key)
            horizon = str(item.get("horizon") or "")
            if horizon not in {"thesis", "execution"}:
                horizon = DEFAULT_HORIZON_BY_AGENT.get(self.profile.key, "thesis")
            claims.append(Claim(
                claim_id=str(item.get("claim_id") or f"{self.profile.key}_{index}_{uuid4().hex[:6]}"),
                statement=str(item["statement"]), evidence_ids=claim_evidence,
                confidence=claim_confidence,
                kind=kind,
                data_period=str(item.get("data_period")) if item.get("data_period") else None,
                invalidation_conditions=[str(value) for value in item.get("invalidation_conditions", []) if value],
                proposition=proposition,
                subject=str(item.get("subject") or self.subject),
                horizon=horizon,
                stance=stance,
                version=version,
                supersedes_claim_id=str(item.get("supersedes_claim_id")) if item.get("supersedes_claim_id") else None,
            ))
        missing_data = [str(item) for item in body.get("missing_data", []) if item]
        if quality.missing_requirements:
            missing_data.extend(f"缺少必需数据工具：{tool}" for tool in quality.missing_requirements)
        risk_level = self._normalize_risk_level(body.get("risk_level"))
        return AgentReport(
            agent=self.profile.key,
            display_name=self.profile.display_name,
            role=self.profile.role,
            analysis=str(body.get("analysis") or "本领域未形成文字结论"),
            position=position,
            confidence=confidence,
            claims=claims,
            risks=[str(item) for item in body.get("risks", []) if item],
            missing_data=list(dict.fromkeys(missing_data)),
            evidence_ids=list(dict.fromkeys(evidence_ids)),
            failed=False,
            status="insufficient_data" if insufficient or not quality.passed else "completed",
            data_quality=quality.status,
            data_capability=capability,
            tool_calls=tool_calls,
            risk_level=risk_level if self.profile.risk_veto else "unknown",
            risk_constraints=[str(item) for item in body.get("risk_constraints", []) if item] if self.profile.risk_veto else [],
            action_allowed=bool(body.get("action_allowed")) if self.profile.risk_veto and body.get("action_allowed") is not None else None,
            # 提示词负责规定岗位必须输出什么；这里仅在模型返回后按同一岗位
            # 契约做兜底校验，避免缺字段或越权字段进入后续报告。
            structured_result=validate_role_result(
                self.profile.key,
                body.get("structured_result"),
            ),
        )

    @staticmethod
    def _normalize_risk_level(value: Any) -> str:
        text = str(value or "unknown").strip().lower()
        mapping = {
            "low": "green", "green": "green", "低": "green", "低风险": "green",
            "medium": "yellow", "yellow": "yellow", "中": "yellow", "中等": "yellow", "中风险": "yellow",
            "high": "red", "red": "red", "高": "red", "高风险": "red",
        }
        return mapping.get(text, "unknown")

    @staticmethod
    def _insufficient_payload(reason: str, raw: str = "") -> dict[str, Any]:
        return {
            "action": "insufficient_data",
            "reason": reason,
            "report": {"analysis": raw[:4000] if raw else "本领域证据不足，未形成可靠结论。", "position": "unknown", "claims": [], "risks": [], "missing_data": [reason]},
        }


def run_profiles_in_parallel(
    profiles: list[AnalystProfile],
    context: dict[str, Any],
    *,
    client_factory: Callable[[], DeepSeekClient],
    tool_registry: ToolRegistry | None,
    progress_callback: Callable[[str, int], None] | None = None,
    trace_callback: Callable[..., None] | None = None,
    start_progress: int = 58,
    end_progress: int = 76,
) -> tuple[dict[str, AgentReport], dict[str, dict[str, Any]]]:
    """不同岗位没有前置依赖时并行运行，输出顺序仍按 profile 顺序稳定。"""
    if not profiles:
        return {}, {}

    def run_one(profile: AnalystProfile) -> tuple[str, AgentReport, dict[str, Any]]:
        # 每位分析师拥有独立的工作副本；补数不能污染其他岗位的证据包。
        local_context = dict(context)
        local_context["tool_results"] = dict(context.get("tool_results") or {})
        local_context["evidence_ids_by_agent"] = {
            key: list(value) for key, value in (context.get("evidence_ids_by_agent") or {}).items()
        }
        report = SpecialistAgentRuntime(
            profile,
            client=client_factory(),
            tool_registry=tool_registry,
            trace_callback=trace_callback,
        ).run(local_context)
        return profile.key, report, local_context

    completed: dict[str, AgentReport] = {}
    contexts: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(4, len(profiles)), thread_name_prefix="research-specialist") as executor:
        futures = {executor.submit(run_one, profile): profile for profile in profiles}
        for count, future in enumerate(as_completed(futures), start=1):
            profile = futures[future]
            try:
                key, report, runtime_context = future.result()
            except Exception as exc:  # 单岗位失败不得阻断其他专业报告
                key = profile.key
                report = AgentReport(
                    agent=profile.key, display_name=profile.display_name, role=profile.role,
                    analysis="本领域运行失败，未纳入结论。", failed=True, error=str(exc), status="failed",
                )
                runtime_context = {}
            completed[key] = report
            contexts[key] = runtime_context
            if progress_callback:
                progress = start_progress + int((end_progress - start_progress) * count / len(profiles))
                progress_callback(f"{profile.display_name}已完成（{count}/{len(profiles)}）", progress)
    ordered = {profile.key: completed[profile.key] for profile in profiles if profile.key in completed}
    return ordered, contexts
