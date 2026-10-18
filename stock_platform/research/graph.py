"""LangGraph 单股研究编排图。

图的职责是状态、条件路由和审计阶段；它不是“首席分析师”。方向判断来自
经过校验的岗位报告，风险闸门负责是否允许把判断变成行动条件。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from stock_platform.domain.investment_conclusion import InvestmentConclusionComposer
from stock_platform.domain.research_consensus import ConsensusEngine
from stock_platform.domain.research_models import AgentReport
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient
from stock_platform.research.agent_runtime import run_profiles_in_parallel
from stock_platform.research.coverage import assess_research_coverage
from stock_platform.research.profiles import AnalystProfile, active_profiles
from stock_platform.research.risk_gate import ResearchRiskGate
from stock_platform.research.risk_review import RiskReviewAgent
from stock_platform.research.synthesis import FinalReportAnalyst, ResearchDecisionStateBuilder
from stock_platform.domain.holding_metrics import build_position_snapshot, build_price_trend
from stock_platform.tools import ToolRegistry


class ResearchGraphState(TypedDict, total=False):
    model: str
    symbol: str
    period: str
    research_mode: str
    research_context: dict[str, Any]
    stock_info: dict[str, Any]
    stock_data: Any
    indicators: dict[str, Any]
    financial_data: dict[str, Any] | None
    fund_flow_data: dict[str, Any] | None
    sentiment_data: dict[str, Any] | None
    news_data: dict[str, Any] | None
    quarterly_data: dict[str, Any] | None
    risk_data: dict[str, Any] | None
    tool_results: dict[str, dict[str, Any]]
    enabled_analysts: dict[str, bool]
    profiles: list[AnalystProfile]
    evidence_ids_by_agent: dict[str, list[str]]
    reports: dict[str, AgentReport]
    coverage: dict[str, Any]
    rounds: list[dict[str, Any]]
    decision_state: dict[str, Any]
    risk_gate: dict[str, Any]
    consensus: dict[str, Any]
    final_report: dict[str, Any]
    final_decision: dict[str, Any]


class StockResearchGraph:
    """单股研究的状态图入口，向旧工作流返回兼容的结果结构。"""

    def __init__(
        self,
        *,
        model: str,
        tool_registry: ToolRegistry | None = None,
        client_factory: Callable[[], DeepSeekClient] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
        trace_callback: Callable[..., None] | None = None,
    ) -> None:
        self.model = model
        self.tool_registry = tool_registry
        self.client_factory = client_factory or (lambda: DeepSeekClient(model=model))
        self.progress_callback = progress_callback
        self.trace_callback = trace_callback
        self._compiled = self._build().compile()

    def run(
        self,
        *,
        stock_info: dict[str, Any],
        stock_data: Any,
        indicators: dict[str, Any],
        financial_data: dict[str, Any] | None,
        fund_flow_data: dict[str, Any] | None,
        sentiment_data: dict[str, Any] | None,
        news_data: dict[str, Any] | None,
        quarterly_data: dict[str, Any] | None,
        risk_data: dict[str, Any] | None,
        tool_results: dict[str, dict[str, Any]] | None,
        enabled_analysts: dict[str, bool],
        period: str,
        research_mode: str = "standard",
        research_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        symbol = str(stock_info.get("symbol", ""))
        state = self._compiled.invoke({
            "model": self.model,
            "symbol": symbol,
            "period": period,
            "research_mode": research_mode,
            "research_context": research_context or {},
            "stock_info": stock_info,
            "stock_data": stock_data,
            "indicators": indicators,
            "financial_data": financial_data,
            "fund_flow_data": fund_flow_data,
            "sentiment_data": sentiment_data,
            "news_data": news_data,
            "quarterly_data": quarterly_data,
            "risk_data": risk_data,
            "tool_results": tool_results or {},
            "enabled_analysts": enabled_analysts,
        }, config={"recursion_limit": 40})
        reports: dict[str, AgentReport] = state.get("reports", {})
        final_decision = state.get("final_decision", {})
        is_capability_answer = final_decision.get("response_type") == "capability_answer"
        discussion_result = (
            {
                "mode": "not_applicable",
                "reason": "单项研究能力完成后直接返回会话，不进入完整研究的跨维度综合与风险决策链。",
                "rounds": [], "challenges": [], "resolutions": [],
                "debate_summary": {"completed": True, "tool_calls": 0, "actions": []},
                "consensus_input": {}, "consensus": {},
                "research_governance": {"research_context": state.get("research_context", {})},
            }
            if is_capability_answer
            else {
                "mode": "constraint_synthesis",
                "reason": "五项研究保持独立，由后端按长期逻辑、短期执行和风险权限进行组合。",
                "rounds": state.get("rounds", []),
                "challenges": [],
                "resolutions": [],
                "debate_summary": {"completed": True, "tool_calls": 0, "actions": []},
                "decision_state": state.get("decision_state", {}),
                "consensus_input": {key: report.to_dict() for key, report in reports.items()},
                "consensus": state.get("consensus", {}),
                "research_governance": {
                    "coverage": state.get("coverage", {}),
                    "risk_gate": state.get("risk_gate", {}),
                    "research_context": state.get("research_context", {}),
                    "agent_lookback_policies": {
                        profile.key: profile.lookback_policy for profile in state.get("profiles", [])
                    },
                },
            }
        )
        return {
            "agents_results": {key: report.to_dict() for key, report in reports.items()},
            "discussion_result": discussion_result,
            "final_decision": final_decision,
            "tool_results": state.get("tool_results", {}),
            "research_data": {
                key: state.get(key)
                for key in ("financial_data", "quarterly_data", "fund_flow_data", "sentiment_data", "news_data", "risk_data")
            },
        }

    def _build(self) -> StateGraph:
        graph = StateGraph(ResearchGraphState)
        graph.add_node("prepare_research", self._prepare_research)
        graph.add_node("run_specialists", self._run_specialists)
        graph.add_node("compose_capability_answer", self._compose_capability_answer)
        graph.add_node("validate_reports", self._validate_reports)
        graph.add_node("build_decision_state", self._build_decision_state)
        graph.add_node("risk_gate", self._risk_gate)
        graph.add_node("compose_conclusion", self._compose_conclusion)
        graph.add_edge(START, "prepare_research")
        graph.add_edge("prepare_research", "run_specialists")
        graph.add_conditional_edges(
            "run_specialists", self._route_after_specialists,
            {"direct_answer": "compose_capability_answer", "full_research": "validate_reports"},
        )
        graph.add_edge("compose_capability_answer", END)
        graph.add_edge("validate_reports", "build_decision_state")
        graph.add_edge("build_decision_state", "risk_gate")
        graph.add_edge("risk_gate", "compose_conclusion")
        graph.add_edge("compose_conclusion", END)
        return graph

    def _prepare_research(self, state: ResearchGraphState) -> dict[str, Any]:
        profiles = active_profiles(state.get("enabled_analysts"))
        tool_results = state.get("tool_results") or {}
        evidence_ids_by_agent: dict[str, list[str]] = {}
        for profile in profiles:
            ids: list[str] = []
            for tool in profile.allowed_tools:
                for evidence in (tool_results.get(tool) or {}).get("evidence", []) or []:
                    if evidence.get("evidence_id"):
                        ids.append(str(evidence["evidence_id"]))
            evidence_ids_by_agent[profile.key] = list(dict.fromkeys(ids))
        self._progress("正在建立研究计划和证据权限", 50)
        self._trace("研究计划", "node_output", "研究岗位与证据权限已确定", {
            "profiles": [{"key": profile.key, "name": profile.display_name, "required_tools": profile.required_tools, "allowed_tools": profile.allowed_tools, "lookback_policy": profile.lookback_policy} for profile in profiles],
            "evidence_ids_by_agent": evidence_ids_by_agent,
        }, actor="orchestrator")
        return {"profiles": profiles, "evidence_ids_by_agent": evidence_ids_by_agent, "rounds": []}

    def _run_specialists(self, state: ResearchGraphState) -> dict[str, Any]:
        profile_count = len(state.get("profiles", []))
        risk_enabled = bool((state.get("enabled_analysts") or {}).get("risk", True))
        progress_text = f"正在执行 {profile_count} 项研究能力"
        if risk_enabled:
            progress_text += "与专用风险核验"
        self._progress(progress_text, 58)
        initial_tools = dict(state.get("tool_results") or {})
        should_collect_risk = (
            (state.get("enabled_analysts") or {}).get("risk", True)
            and "get_risk_data" not in initial_tools
            and self.tool_registry is not None
        )
        # 专用风险事实采集是独立 I/O，不再阻塞五项研究岗位的并行工作。
        # 它只产生 evidence，最终由 Risk Reviewer 消费，不是第六个 Agent。
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="special-risk-evidence") as executor:
            risk_future = executor.submit(self._fetch_special_risk_evidence, state["symbol"]) if should_collect_risk else None
            reports, contexts = run_profiles_in_parallel(
                state.get("profiles", []), dict(state), client_factory=self.client_factory,
                tool_registry=self.tool_registry, progress_callback=self.progress_callback,
                trace_callback=self.trace_callback,
            )
            risk_result = risk_future.result() if risk_future is not None else None
        tool_results = dict(state.get("tool_results") or {})
        if risk_result is not None:
            tool_results["get_risk_data"] = risk_result
        # 每个岗位的运行时都拥有独立上下文；此处只汇总成功的新工具结果，
        # 后续快照可记录真正用于本次研究的数据来源。
        for context in contexts.values():
            for tool, result in (context.get("tool_results") or {}).items():
                existing = tool_results.get(tool) or {}
                if result.get("success") and result.get("data") is not None:
                    tool_results[tool] = result
                elif tool not in tool_results:
                    tool_results[tool] = existing or result
        merged_data = self._data_from_tools(tool_results, state)
        self._trace("独立研究", "node_output", f"{len(reports)} 项研究能力已完成", {
            "reports": {key: item.to_dict() for key, item in reports.items()},
            "tool_results": tool_results,
        }, actor="orchestrator")
        return {
            "reports": reports,
            "tool_results": tool_results,
            **merged_data,
            "rounds": [{"name": "独立分析", "reports": {key: item.to_dict() for key, item in reports.items()}}],
        }

    @staticmethod
    def _route_after_specialists(state: ResearchGraphState) -> str:
        routing = (state.get("research_context") or {}).get("routing") or {}
        workflow = routing.get("workflow") or {}
        return "direct_answer" if workflow.get("key") in {
            "fundamental_quality", "fundamental_quality_with_risk",
            "event_impact", "event_impact_with_risk",
            "market_environment", "stock_sentiment",
        } else "full_research"

    def _compose_capability_answer(self, state: ResearchGraphState) -> dict[str, Any]:
        """单项能力不进入团队讨论与投资决策链，直接生成会话可消费的结果。"""
        routing = (state.get("research_context") or {}).get("routing") or {}
        workflow_key = str((routing.get("workflow") or {}).get("key") or "fundamental_quality")
        reports = state.get("reports", {})
        report_keys = {
            "fundamental_quality": ("fundamental",),
            "fundamental_quality_with_risk": ("fundamental", "risk"),
            "event_impact": ("news",),
            "event_impact_with_risk": ("news", "risk"),
            "market_environment": ("market_sentiment",),
            # 个股资金面是单股研究的独立子意图，不是“市场情绪 + 资金面”的
            # 缩小版完整研究。市场整体环境由 market_environment 独立回答。
            "stock_sentiment": ("fund_flow",),
        }.get(workflow_key, ("fundamental",))
        selected_reports = [reports[key] for key in report_keys if reports.get(key) is not None]
        report = selected_reports[0] if selected_reports else next(iter(reports.values()), None)
        is_sentiment = workflow_key in {"market_environment", "stock_sentiment"}
        capability_label = (
            "A 股市场环境分析" if workflow_key == "market_environment"
            else "资金面分析" if workflow_key == "stock_sentiment"
            else "新闻事件影响分析" if workflow_key in {"event_impact", "event_impact_with_risk"}
            else "公司经营分析"
        )
        if report is None:
            decision = {
                "response_type": "capability_answer", "workflow_key": workflow_key,
                "rating": "数据不足", "research_status": "capability_failed",
                "operation_advice": f"{capability_label}未能形成结果。",
                "structured_result": {}, "risks": [], "missing_data": [f"{capability_label}能力未返回结果"],
            }
        else:
            answer_reports = selected_reports or [report]
            structured = (
                {key: reports[key].structured_result or {} for key in report_keys if reports.get(key) is not None}
                if len(selected_reports) > 1
                else report.structured_result or {}
            )
            conclusion = structured.get("fundamental_conclusion") or {}
            status = str(conclusion.get("status") or ("insufficient" if report.failed else "neutral"))
            label = (
                "情绪分析已完成"
                if is_sentiment and not report.failed
                else "数据不足"
                if is_sentiment
                else "事件分析已完成"
                if workflow_key in {"event_impact", "event_impact_with_risk"} and not report.failed
                else "数据不足"
                if workflow_key in {"event_impact", "event_impact_with_risk"}
                else {"support": "基本面支持", "neutral": "基本面中性", "oppose": "基本面不支持", "insufficient": "数据不足"}.get(status, "基本面结论")
            )
            combined_analysis = "\n\n".join(
                item.analysis for item in answer_reports if item.analysis
            ) or report.analysis
            decision = {
                "response_type": "capability_answer",
                "workflow_key": workflow_key,
                "rating": label,
                "research_status": "capability_completed" if not report.failed else "capability_failed",
                "operation_advice": combined_analysis,
                "rationale": str(conclusion.get("summary") or combined_analysis),
                "structured_result": structured,
                "risks": list(dict.fromkeys(risk for item in answer_reports for risk in item.risks)),
                "missing_data": list(dict.fromkeys(value for item in answer_reports for value in item.missing_data)),
                "evidence_ids": list(dict.fromkeys(value for item in answer_reports for value in item.evidence_ids)),
                "action_plan": [],
            }
        self._trace("能力结果", "capability_response", f"{capability_label}结果已生成并返回会话", {
            "workflow_key": workflow_key,
            "decision": decision,
            "skipped_nodes": ["coverage_guard", "decision_state_builder", "risk_reviewer", "risk_gate", "final_report_analyst"],
        }, actor="capability_responder")
        self._progress(f"{capability_label}已完成，正在返回会话", 98)
        return {"final_decision": decision}

    def _fetch_special_risk_evidence(self, symbol: str) -> dict[str, Any]:
        """采集解禁、减持、监管等专用事实，并把失败显式写入证据层。"""
        try:
            result = self.tool_registry.execute("orchestrator", "get_risk_data", symbol, True)
            return result.to_dict() if hasattr(result, "to_dict") else dict(result)
        except Exception as exc:
            return {
                "success": False,
                "data": None,
                "source": "special_risk_evidence",
                "quality": "failed",
                "error": str(exc),
                "evidence": [],
            }

    @staticmethod
    def _data_from_tools(tool_results: dict[str, dict[str, Any]], state: ResearchGraphState) -> dict[str, Any]:
        """将岗位采集结果回写图状态，供快照和结论使用。"""
        mapping = {
            "get_financial_data": "financial_data",
            "get_quarterly_reports": "quarterly_data",
            "get_fund_flow": "fund_flow_data",
            "get_market_sentiment": "sentiment_data",
            "get_stock_news": "news_data",
            "get_risk_data": "risk_data",
        }
        values = {key: state.get(key) for key in mapping.values()}
        for tool, target in mapping.items():
            result = tool_results.get(tool) or {}
            if result.get("success") and result.get("data") is not None:
                values[target] = result["data"]
        return values

    def _validate_reports(self, state: ResearchGraphState) -> dict[str, Any]:
        reports = state.get("reports", {})
        role_coverage = {
            key: {
                "status": report.status,
                "data_quality": report.data_quality,
                "data_capability": report.data_capability,
                "claim_count": len(report.claims),
                "evidence_count": len(report.evidence_ids),
                "missing_data": report.missing_data,
            }
            for key, report in reports.items()
        }
        assessment = assess_research_coverage(
            reports,
            {profile.key for profile in state.get("profiles", [])},
            state.get("tool_results"),
        )
        self._trace("研究覆盖", "coverage_assessed", "研究完整度已评估", {
            "roles": role_coverage,
            "assessment": assessment.to_dict(),
        }, actor="coverage_guard")
        return {"coverage": {"roles": role_coverage, "assessment": assessment.to_dict()}}

    def _build_decision_state(self, state: ResearchGraphState) -> dict[str, Any]:
        """按维度依赖关系计算长期逻辑与短期执行状态，不做跨岗位投票。"""
        decision_state = ResearchDecisionStateBuilder().build(state.get("reports", {}))
        self._trace("综合状态", "constraint_state", "跨维度约束关系已计算", {
            "decision_state": decision_state,
        }, actor="decision_state_builder")
        self._progress("正在综合长期逻辑与短期执行条件", 88)
        return {"decision_state": decision_state}

    def _risk_gate(self, state: ResearchGraphState) -> dict[str, Any]:
        reports = state.get("reports", {})
        active_roles = {profile.key for profile in state.get("profiles", [])}
        coverage = (state.get("coverage") or {}).get("assessment", {})
        gate = ResearchRiskGate().evaluate(reports, active_roles, coverage)
        review = RiskReviewAgent(self.model, client=self._traced_client("risk_reviewer")).review(
            reports,
            state["stock_info"],
            risk_evidence=(state.get("tool_results") or {}).get("get_risk_data"),
            coverage=coverage,
        )
        if review:
            gate = self._combine_risk_gates(gate, review)
        decision_state = state.get("decision_state") or {}
        overall = decision_state.get("overall") or {}
        if not overall.get("action_condition_met"):
            gate = type(gate)(
                level=gate.level,
                action_allowed=False,
                reasons=list(gate.reasons),
                constraints=list(dict.fromkeys([
                    *gate.constraints,
                    "长期逻辑与短期执行条件尚未同时确认，只能输出观察与复核条件。",
                ])),
            )
        self._progress("正在执行研究风险闸门", 95)
        consensus = ConsensusEngine().resolve({
            key: report.to_dict()
            for key, report in reports.items()
            if not report.failed and report.status == "completed"
        })
        consensus.rating = str(overall.get("rating") or "观察")
        consensus.position = str(overall.get("position") or "neutral")
        consensus.explanation = (
            f"长期逻辑：{(decision_state.get('thesis') or {}).get('status', 'uncertain')}；"
            f"短期执行：{(decision_state.get('execution') or {}).get('status', 'uncertain')}。"
        )
        if gate.level in {"yellow", "red"} or not gate.action_allowed:
            consensus.rating = "观察"
            consensus.position = "neutral"
            consensus.risk_level = "high" if gate.level == "red" else "medium"
            consensus.risk_constraints = list(dict.fromkeys([*consensus.risk_constraints, *gate.constraints, *gate.reasons]))
        self._trace("风险闸门", "rule_hit", "Risk Gate 已完成并限制输出权限", {
            "gate": gate.to_dict(),
            "coverage": coverage,
            "fallback_rules": [
                {"rule": "coverage_requires_complete", "triggered": str(coverage.get("status", "limited")) != "complete", "effect": "限制主动行动建议"},
                {"rule": "decision_axes_require_confirmation", "triggered": not overall.get("action_condition_met"), "effect": "长期逻辑与短期执行未同时确认时不形成主动行动建议"},
            ],
        }, actor="risk_gate")
        decision_state = {**decision_state, "risk_gate": gate.to_dict()}
        return {"risk_gate": gate.to_dict(), "consensus": consensus.to_dict(), "decision_state": decision_state}

    @staticmethod
    def _combine_risk_gates(base, review):
        """规则闸门与风险 Agent 复核均可收紧结论，任何一方不能放宽另一方。"""
        order = {"green": 0, "yellow": 1, "red": 2}
        level = base.level if order.get(base.level, 1) >= order.get(review.level, 1) else review.level
        return type(base)(
            level=level,
            action_allowed=base.action_allowed and review.action_allowed and level == "green",
            reasons=list(dict.fromkeys([*base.reasons, *review.reasons])),
            constraints=list(dict.fromkeys([*base.constraints, *review.constraints])),
        )

    def _compose_conclusion(self, state: ResearchGraphState) -> dict[str, Any]:
        from stock_platform.domain.research_models import ConsensusResult

        consensus = ConsensusResult(**state.get("consensus", {}))
        technical_report = (state.get("reports") or {}).get("technical")
        technical_result = getattr(technical_report, "structured_result", {}) if technical_report is not None else {}
        decision = InvestmentConclusionComposer().compose(
            consensus, state["stock_info"], state["indicators"], technical_result=technical_result,
        )
        gate = state.get("risk_gate", {})
        coverage = (state.get("coverage") or {}).get("assessment", {})
        coverage_status = str(coverage.get("status", "limited"))
        if coverage_status == "complete" and gate.get("action_allowed"):
            decision["research_status"] = "action_eligible"
        elif coverage_status == "blocked" or gate.get("level") == "red":
            decision["research_status"] = "blocked_research"
            self._limit_decision(decision, coverage, blocked=True)
        else:
            decision["research_status"] = "limited_research"
            self._limit_decision(decision, coverage, blocked=False)
        decision["risk_gate"] = gate
        decision["research_coverage"] = coverage
        decision["decision_state"] = state.get("decision_state", {})
        research_context = state.get("research_context", {}) or {}
        holding_context = research_context.get("holding_monitor") if isinstance(research_context, dict) else None
        position_snapshot = None
        price_trend = None
        previous_review = research_context.get("previous_holding_review") if isinstance(research_context, dict) else None
        if isinstance(holding_context, dict) and holding_context:
            position_snapshot = build_position_snapshot(stock_info=state["stock_info"], holding_context=holding_context)
            price_trend = build_price_trend(
                stock_data=state.get("stock_data"), holding_context=holding_context,
                stock_info=state["stock_info"], previous_review=previous_review,
            )
        final_report = FinalReportAnalyst(
            self.model,
            client=self._traced_client("final_report_analyst"),
        ).summarize(
            state.get("reports", {}),
            state["stock_info"],
            state.get("research_context", {}),
            state.get("decision_state", {}),
            gate,
            position_snapshot=position_snapshot,
            price_trend=price_trend,
            previous_review=previous_review if isinstance(previous_review, dict) else None,
        )
        decision["final_report"] = final_report
        if position_snapshot is not None:
            decision["position_snapshot"] = position_snapshot
        if price_trend is not None:
            decision["price_trend"] = price_trend
        # 模型只替换解释性摘要；评级、执行状态、价格约束和风险权限仍来自
        # 上面的确定性规则，不能被最终报告分析师覆盖。
        if final_report.get("summary"):
            decision["operation_advice"] = final_report["summary"]
        decision["rationale"] = " ".join(filter(None, [
            str(final_report.get("thesis_interpretation") or ""),
            str(final_report.get("execution_interpretation") or ""),
        ])) or decision.get("rationale")
        decision["user_guidance"] = self._user_guidance(decision)
        self._trace("最终结论", "node_output", "最终结论与输出限制已生成", {
            "decision": decision,
            "fallback_rules": [
                {"rule": "limited_decision", "triggered": decision.get("research_status") != "action_eligible", "effect": "移除价格目标与主动执行计划"},
                {"rule": "final_report_is_explanatory", "triggered": True, "effect": "模型只能生成解释字段，不能修改后端决策状态"},
            ],
        }, actor="final_report_composer")
        self._progress("研究结论已形成", 98)
        return {"final_decision": decision}

    @staticmethod
    def _limit_decision(decision: dict[str, Any], coverage: dict[str, Any], *, blocked: bool) -> None:
        """受限研究保留条件化观察，移除个性化且伪精确的执行承诺。"""
        reasons = [str(item) for item in coverage.get("reasons", []) if item]
        existing_plan = [str(item) for item in decision.get("action_plan", []) if item]
        existing_advice = str(decision.get("operation_advice") or "当前结论需结合后续信号复核。")
        research_confidence = decision.get("confidence_level")
        decision["execution_mode"] = "风险阻断" if blocked else "受限研究"
        decision["confidence_level"] = None
        decision["research_confidence"] = research_confidence
        # 技术条件仍是用户最需要的研究信息；保留它们，但不将其包装为保证
        # 收益的目标价、进场指令或仓位建议。
        decision["operation_advice"] = existing_advice
        decision["target_price"] = "仅作技术观察，不构成目标价承诺"
        decision["take_profit"] = "不适用（当前不形成执行计划）"
        decision["stop_loss"] = "如已有仓位，请按个人风险承受能力设置退出纪律"
        decision["holding_period"] = decision.get("holding_period") or "数据补齐或出现重大事件后复核"
        decision["position_size"] = "暂不形成新增仓位建议"
        decision["action_plan"] = [
            *existing_plan[:3],
            *([f"待复核：{reason}" for reason in reasons[:2]] or []),
        ]

    @staticmethod
    def _user_guidance(decision: dict[str, Any]) -> dict[str, Any]:
        """把确定性结论翻译成普通用户一眼可读的条件化操作摘要。"""
        rating = str(decision.get("rating") or "观察")
        stance = {"偏多": "关注", "偏空": "谨慎", "观察": "观望"}.get(rating, "观望")
        return {
            "stance": stance,
            "summary": str(decision.get("operation_advice") or "结合关键条件继续观察。"),
            "if_unheld": str(decision.get("entry_range") or "等待趋势与成交信号确认。"),
            "if_held": str(decision.get("stop_loss") or "按个人风险承受能力设置退出纪律。"),
            "watch_signals": [str(item) for item in decision.get("action_plan", []) if item][:3],
        }

    def _progress(self, stage: str, progress: int) -> None:
        if self.progress_callback:
            self.progress_callback(stage, progress)

    def _trace(self, phase: str, event_type: str, title: str, payload: dict[str, Any], *, actor: str | None = None, status: str = "completed") -> None:
        if self.trace_callback:
            self.trace_callback(phase, event_type, title, payload, actor=actor, status=status)

    def _traced_client(self, actor: str) -> DeepSeekClient:
        """为风险审查和最终报告包装模型调用，完整保留输入输出供管理员回放。"""
        client = self.client_factory()
        original_call = client.call_api

        def traced_call(messages, *args, **kwargs):
            self._trace("模型调用", "model_prompt", "模型输入已发送", {"messages": messages, "params": kwargs}, actor=actor)
            response = original_call(messages, *args, **kwargs)
            self._trace("模型调用", "model_response", "模型原始输出已返回", {"response": response}, actor=actor, status="failed" if str(response).startswith("API调用失败") else "completed")
            return response

        client.call_api = traced_call
        return client
