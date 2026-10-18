"""两级自然语言路由的离线测试，不调用真实模型或外部行情。"""

from stock_platform.application.research_routing import (
    ConversationTask,
    ConversationTaskDecision,
    IntentRouter,
    LLMConversationTaskDecomposer,
    LLMPrimaryIntentClassifier,
    LLMStockResearchClassifier,
    PrimaryIntentDecision,
    PrimaryIntentTask,
    RouterDecision,
)
from stock_platform.infrastructure.llm.deepseek_client import LLMCallError


class StubClassifier:
    def __init__(self, decision: RouterDecision | Exception) -> None:
        self.decision = decision
        self.calls: list[dict[str, object]] = []

    def classify(self, query: str, **kwargs: object) -> RouterDecision:
        self.calls.append({"query": query, **kwargs})
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


class StubKnowledgeAnswerer:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    def answer(self, query: str, **kwargs: object) -> str:
        self.calls.append({"query": query, **kwargs})
        return self.response


class StubReportFollowUpAnswerer:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    def answer(self, query: str, **kwargs: object) -> str:
        self.calls.append({"query": query, **kwargs})
        return self.response


class StubPrimaryClassifier:
    def __init__(self, decision: PrimaryIntentDecision | Exception) -> None:
        self.decision = decision
        self.calls: list[dict[str, object]] = []

    def classify(self, query: str, **kwargs: object) -> PrimaryIntentDecision:
        self.calls.append({"query": query, **kwargs})
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


class StubTaskDecomposer:
    def __init__(self, decision: ConversationTaskDecision | Exception) -> None:
        self.decision = decision
        self.calls: list[dict[str, object]] = []

    def classify(self, query: str, **kwargs: object) -> ConversationTaskDecision:
        self.calls.append({"query": query, **kwargs})
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


def decision(*sub_intents: str, mentions: tuple[str, ...] = ("贵州茅台",)) -> RouterDecision:
    return RouterDecision(
        research_mode="comprehensive" if "comprehensive_research" in sub_intents else "targeted",
        sub_intents=sub_intents,
        entity_mentions=mentions,
        clarification_question=None,
    )


def conversation_decision(*tasks: ConversationTask) -> ConversationTaskDecision:
    return ConversationTaskDecision(is_multi_task=len(tasks) > 1, tasks=tasks)


def test_primary_market_rule_skips_stock_subintent_llm_and_security_resolution():
    classifier = StubClassifier(decision("company_quality"))
    result = IntentRouter(classifier=classifier).route(
        "现在 A 股整体市场情绪怎么样？",
        inherited_symbol="600519",
    )

    assert classifier.calls == []
    assert result.router_mode == "primary_rule"
    assert result.intent == "market_analysis"
    assert result.sub_intents == []
    assert result.entity is not None and result.entity.symbol == "CN_A_SHARE_MARKET"
    assert result.workflow is not None and result.workflow.key == "market_environment"
    assert result.requested_capabilities == ["MarketContextSkill"]


def test_primary_knowledge_rule_skips_subintent_llm_but_calls_knowledge_answerer():
    classifier = StubClassifier(decision("company_quality"))
    answerer = StubKnowledgeAnswerer("先看公司持续赚钱能力，再结合价格和风险。")
    result = IntentRouter(classifier=classifier, knowledge_answerer=answerer).route(
        "有什么投资方法？",
        conversation_history=[{"role": "user", "content": "我是投资新手"}],
    )

    assert classifier.calls == []
    assert result.router_mode == "primary_rule+knowledge_llm"
    assert result.status == "answer"
    assert result.intent == "investment_knowledge"
    assert result.sub_intents == []
    assert result.message == answerer.response
    assert answerer.calls[0]["sub_intents"] == []


def test_primary_portfolio_rule_skips_stock_subintent_llm():
    classifier = StubClassifier(decision("entry_assessment"))
    result = IntentRouter(classifier=classifier).route("我持有贵州茅台，成本1500，现在怎么办？")

    assert classifier.calls == []
    assert result.router_mode == "primary_rule"
    assert result.status == "redirect"
    assert result.intent == "portfolio_management"


def test_rule_does_not_force_comma_separated_knowledge_and_stock_into_one_intent():
    router = IntentRouter(primary_classifier=StubPrimaryClassifier(LLMCallError("not used")))
    assert router.fallback.classify_primary_rule("PE是什么，茅台股票怎么样") is None


def test_primary_unsupported_rule_skips_stock_subintent_llm():
    classifier = StubClassifier(decision("comprehensive_research"))
    result = IntentRouter(classifier=classifier).route("帮我查天气")

    assert classifier.calls == []
    assert result.router_mode == "primary_rule"
    assert result.status == "unsupported"


def test_ambiguous_primary_request_uses_llm_fallback_then_stock_subintent_classifier():
    primary = StubPrimaryClassifier(PrimaryIntentDecision("investment_research", None))
    stock = StubClassifier(decision("company_quality", mentions=("贵州茅台",)))
    result = IntentRouter(classifier=stock, primary_classifier=primary).route("白酒龙头值不值得研究？")

    assert len(primary.calls) == 1
    assert len(stock.calls) == 1
    assert result.status == "task_created"
    assert result.workflow is not None and result.workflow.key == "fundamental_quality"
    assert result.router_mode == "primary_llm_fallback+llm_subintent"


def test_ambiguous_primary_llm_can_route_to_knowledge_without_stock_subintent_llm():
    primary = StubPrimaryClassifier(PrimaryIntentDecision("investment_knowledge", None))
    stock = StubClassifier(decision("company_quality"))
    result = IntentRouter(classifier=stock, primary_classifier=primary).route("估值高低通常怎么判断？")

    assert len(primary.calls) == 1
    assert stock.calls == []
    assert result.status == "answer"
    assert result.intent == "investment_knowledge"
    assert result.router_mode == "primary_llm_fallback"


def test_ambiguous_primary_llm_failure_requests_clarification_without_stock_subintent_llm():
    primary = StubPrimaryClassifier(LLMCallError("模拟模型超时"))
    stock = StubClassifier(decision("company_quality"))
    result = IntentRouter(classifier=stock, primary_classifier=primary).route("最近有什么值得看的吗？")

    assert len(primary.calls) == 1
    assert stock.calls == []
    assert result.status == "clarification"
    assert result.router_mode == "primary_llm_clarification"


def test_asset_scope_guard_runs_before_stock_subintent_llm():
    classifier = StubClassifier(decision("comprehensive_research", mentions=("腾讯",)))
    result = IntentRouter(classifier=classifier).route("帮我研究腾讯")

    assert classifier.calls == []
    assert result.status == "unsupported"
    assert result.sub_intent == "unsupported_asset"


def test_only_stock_research_calls_llm_subintent_classifier():
    classifier = StubClassifier(decision("comprehensive_research", mentions=("茅台",)))
    result = IntentRouter(classifier=classifier).route("帮我研究一下贵州茅台")

    assert len(classifier.calls) == 1
    assert result.router_mode == "primary_rule+llm_subintent"
    assert result.status == "task_created"
    assert result.sub_intent == "comprehensive_research"
    assert result.entity is not None and result.entity.symbol == "600519"
    assert result.workflow is not None and result.workflow.key == "full_stock_research"
    assert "RiskVerificationSkill" in result.requested_capabilities


def test_multi_task_query_is_decomposed_once_then_each_task_is_routed_independently():
    decomposer = StubTaskDecomposer(conversation_decision(
        ConversationTask(
            intent="investment_research",
            task_query="帮我研究茅台这个股票",
            sub_intents=("comprehensive_research",),
            entity_mentions=("茅台",),
        ),
        ConversationTask(
            intent="investment_knowledge",
            task_query="股票要怎么看",
        ),
    ))
    answerer = StubKnowledgeAnswerer("看股票先看经营、估值、价格位置和风险。")
    stock = StubClassifier(decision("company_quality"))
    results = IntentRouter(
        classifier=stock,
        task_decomposer=decomposer,
        knowledge_answerer=answerer,
    ).route_many("帮我分析茅台这个股票，并告诉我股票要怎么看。")

    assert len(decomposer.calls) == 1
    assert stock.calls == []  # 拆解器已一次给出单股子意图，不再重复调用模型。
    assert len(results) == 2
    assert results[0].status == "task_created"
    assert results[0].entity is not None and results[0].entity.symbol == "600519"
    assert results[0].workflow is not None and results[0].workflow.key == "full_stock_research"
    assert results[1].status == "answer"
    assert results[1].message == answerer.response


def test_primary_intent_model_decomposes_but_stock_subintent_model_still_classifies_with_context():
    primary = StubPrimaryClassifier(PrimaryIntentDecision(
        intent=None,
        clarification_question=None,
        is_multi_task=True,
        tasks=(
            PrimaryIntentTask("investment_research", "研究茅台", ("茅台",)),
            PrimaryIntentTask("investment_knowledge", "股票要怎么看"),
        ),
    ))
    stock = StubClassifier(decision("company_quality", mentions=()))
    answerer = StubKnowledgeAnswerer("先看经营质量，再看估值与风险。")
    history = [{"role": "user", "content": "我主要想看它的经营质量"}]

    results = IntentRouter(
        classifier=stock,
        primary_classifier=primary,
        knowledge_answerer=answerer,
    ).route_many(
        "研究茅台，并告诉我股票要怎么看",
        conversation_history=history,
    )

    assert len(primary.calls) == 1
    assert len(stock.calls) == 1
    assert stock.calls[0]["conversation_history"] == history
    assert results[0].sub_intents == ["company_quality"]
    assert results[0].entity is not None and results[0].entity.symbol == "600519"
    assert results[1].intent == "investment_knowledge"


def test_primary_intent_model_splits_comma_separated_independent_goals():
    primary = StubPrimaryClassifier(PrimaryIntentDecision(
        intent=None,
        clarification_question=None,
        is_multi_task=True,
        tasks=(
            PrimaryIntentTask("investment_knowledge", "PE是什么"),
            PrimaryIntentTask("investment_research", "茅台股票怎么样", ("茅台",)),
        ),
    ))
    stock = StubClassifier(decision("comprehensive_research", mentions=("茅台",)))
    results = IntentRouter(classifier=stock, primary_classifier=primary).route_many(
        "PE是什么，茅台股票怎么样"
    )

    assert len(results) == 2
    assert [item.intent for item in results] == ["investment_knowledge", "investment_research"]
    assert results[1].entity is not None and results[1].entity.symbol == "600519"


def test_single_route_handles_new_primary_tasks_shape_and_passes_report_context():
    primary = StubPrimaryClassifier(PrimaryIntentDecision(
        intent=None,
        clarification_question=None,
        is_multi_task=False,
        tasks=(PrimaryIntentTask("investment_research", "根据报告看看茅台现在能买吗", ("茅台",)),),
    ))
    stock = StubClassifier(decision("entry_assessment", mentions=()))
    report = {"kind": "research_report", "summary": {"conclusion": "当前倾向观望"}}
    result = IntentRouter(classifier=stock, primary_classifier=primary).route(
        "结合刚才报告给个结论", session_report=report,
    )

    assert result.status == "task_created"
    assert result.sub_intent == "entry_assessment"
    assert primary.calls[0]["session_report"] == report
    assert stock.calls[0]["session_report"] == report


def test_single_route_does_not_silently_drop_extra_primary_tasks():
    primary = StubPrimaryClassifier(PrimaryIntentDecision(
        intent=None,
        clarification_question=None,
        is_multi_task=True,
        tasks=(
            PrimaryIntentTask("investment_knowledge", "PE是什么"),
            PrimaryIntentTask("investment_research", "茅台股票怎么样", ("茅台",)),
        ),
    ))
    result = IntentRouter(primary_classifier=primary).route("PE是什么，那个股票怎么样")

    assert result.status == "clarification"
    assert result.router_mode == "primary_llm_multi_task_requires_route_many"


def test_same_stock_multiple_dimensions_remain_one_multi_label_task():
    stock = StubClassifier(decision("company_quality", "entry_assessment", mentions=("茅台",)))
    results = IntentRouter(classifier=stock).route_many("茅台经营怎么样，同时现在能买吗？")

    assert len(results) == 1
    assert results[0].status == "task_created"
    assert results[0].sub_intents == ["company_quality", "entry_assessment"]
    assert results[0].workflow is not None and results[0].workflow.key == "full_stock_research"


def test_session_report_follow_up_uses_main_intent_model_and_does_not_create_task():
    decomposer = StubTaskDecomposer(conversation_decision(ConversationTask(
        intent="report_follow_up", task_query="根据刚才报告，现在能买吗？",
    )))
    answerer = StubReportFollowUpAnswerer("基于报告当前倾向观望，等待趋势与量能确认。")
    report = {
        "kind": "research_report", "title": "贵州茅台（600519）研究报告",
        "generated_at": "2026-09-08T20:00:00", "summary": {"conclusion": "当前倾向观望"},
    }
    results = IntentRouter(
        task_decomposer=decomposer,
        report_follow_up_answerer=answerer,
    ).route_many(
        "现在适合买入吗？",
        inherited_symbol="600519",
        conversation_history=[{"role": "assistant", "content": "报告已完成"}],
        session_report=report,
    )

    assert len(decomposer.calls) == 1
    assert decomposer.calls[0]["session_report"] == report
    assert len(results) == 1
    assert results[0].status == "answer"
    assert results[0].intent == "report_follow_up"
    assert results[0].message == answerer.response
    assert len(answerer.calls) == 1
    assert answerer.calls[0]["session_report"] == report


def test_high_confidence_single_knowledge_request_skips_task_decomposer():
    decomposer = StubTaskDecomposer(conversation_decision(ConversationTask(
        intent="investment_knowledge", task_query="PE 是什么",
    )))
    result = IntentRouter(task_decomposer=decomposer).route_many("PE 是什么？")

    assert decomposer.calls == []
    assert len(result) == 1 and result[0].intent == "investment_knowledge"


def test_decomposition_failure_returns_clarification_instead_of_running_partial_task():
    decomposer = StubTaskDecomposer(LLMCallError("模拟模型超时"))
    result = IntentRouter(task_decomposer=decomposer).route_many("研究茅台，并告诉我股票要怎么看")

    assert len(result) == 1
    assert result[0].status == "clarification"
    assert result[0].router_mode == "conversation_decomposition_clarification"


def test_multi_label_stock_query_is_merged_by_backend_into_full_workflow():
    classifier = StubClassifier(decision("company_quality", "entry_assessment", mentions=("茅台",)))
    result = IntentRouter(classifier=classifier).route(
        "茅台经营怎么样，现在什么位置值得关注？",
        conversation_history=[{"role": "user", "content": "帮我看看茅台"}],
    )

    assert result.status == "task_created"
    assert result.sub_intent == "comprehensive_research"
    assert result.sub_intents == ["company_quality", "entry_assessment"]
    assert result.workflow is not None and result.workflow.key == "full_stock_research"
    assert classifier.calls[0]["conversation_history"] == [{"role": "user", "content": "帮我看看茅台"}]


def test_company_quality_maps_to_fundamental_only_and_direct_answer_workflow():
    classifier = StubClassifier(decision("company_quality"))
    result = IntentRouter(classifier=classifier).route("贵州茅台公司经营怎么样？")

    assert result.sub_intent == "company_quality"
    assert result.workflow is not None and result.workflow.key == "fundamental_quality"
    assert result.workflow.enabled_analysts["fundamental"] is True
    assert sum(result.workflow.enabled_analysts.values()) == 1
    assert result.requested_capabilities == ["FundamentalQualitySkill"]


def test_entry_assessment_maps_to_controlled_supporting_capabilities():
    classifier = StubClassifier(decision("entry_assessment"))
    result = IntentRouter(classifier=classifier).route("现在贵州茅台股票能买吗？")

    assert result.sub_intent == "entry_assessment"
    assert result.workflow is not None and result.workflow.key == "entry_timing"
    assert result.workflow.enabled_analysts["technical"] is True
    assert result.workflow.enabled_analysts["fundamental"] is False
    assert result.workflow.enabled_analysts["sentiment"] is True
    assert "RiskVerificationSkill" in result.requested_capabilities


def test_event_impact_maps_to_news_only_workflow():
    classifier = StubClassifier(decision("event_impact"))
    result = IntentRouter(classifier=classifier).route("贵州茅台最近这个公告有什么影响？")

    assert result.sub_intent == "event_impact"
    assert result.workflow is not None and result.workflow.key == "event_impact"
    assert result.workflow.required_skills == ("EventImpactSkill",)
    assert result.workflow.enabled_analysts["news"] is True
    assert sum(result.workflow.enabled_analysts.values()) == 1


def test_event_impact_with_major_risk_adds_risk_verification():
    classifier = StubClassifier(decision("event_impact"))
    result = IntentRouter(classifier=classifier).route("贵州茅台被处罚这个重大风险有什么影响？")

    assert result.workflow is not None and result.workflow.key == "event_impact_with_risk"
    assert result.workflow.enabled_analysts["risk"] is True
    assert result.requested_capabilities == ["EventImpactSkill", "RiskVerificationSkill"]


def test_trading_sentiment_maps_to_fund_flow_capability_only():
    classifier = StubClassifier(decision("trading_sentiment"))
    result = IntentRouter(classifier=classifier).route("贵州茅台最近交易情绪是否过热？")

    assert result.sub_intent == "trading_sentiment"
    assert result.workflow is not None and result.workflow.key == "stock_sentiment"
    assert result.workflow.enabled_analysts["sentiment"] is False
    assert result.workflow.enabled_analysts["fund_flow"] is True
    assert result.requested_capabilities == ["FundFlowConfirmationSkill"]


def test_trading_sentiment_does_not_expand_to_technical_workflow():
    classifier = StubClassifier(decision("trading_sentiment"))
    result = IntentRouter(classifier=classifier).route("贵州茅台交易情绪过热吗，现在价格位置高不高？")

    assert result.workflow is not None and result.workflow.key == "stock_sentiment"
    assert result.workflow.enabled_analysts["technical"] is False
    assert result.requested_capabilities == ["FundFlowConfirmationSkill"]


def test_unknown_company_remains_stock_research_then_requests_a_share_code():
    classifier = StubClassifier(decision("company_quality", mentions=("宇树科技",)))
    result = IntentRouter(classifier=classifier).route("宇树科技公司怎么样？")

    assert len(classifier.calls) == 1
    assert result.status == "clarification"
    assert result.intent == "investment_research"
    assert result.sub_intent == "security_resolution"
    assert "A 股代码" in result.message


def test_explicit_code_completes_previous_unknown_company_request():
    classifier = StubClassifier(decision("company_quality", mentions=("宇树科技", "688836")))
    result = IntentRouter(classifier=classifier).route(
        "原始研究需求：宇树科技公司怎么样？\n用户补充的沪深 A 股代码：688836"
    )

    assert result.status == "task_created"
    assert result.entity is not None and result.entity.symbol == "688836"
    assert result.workflow is not None and result.workflow.key == "fundamental_quality"


def test_follow_up_can_inherit_confirmed_stock():
    classifier = StubClassifier(decision("entry_assessment", mentions=()))
    result = IntentRouter(classifier=classifier).route(
        "它现在什么位置值得关注？",
        inherited_symbol="600519",
    )

    assert result.status == "task_created"
    assert result.entity is not None and result.entity.symbol == "600519"


def test_multiple_explicit_codes_are_rejected_by_backend():
    classifier = StubClassifier(decision("comprehensive_research", mentions=("600519", "000858")))
    result = IntentRouter(classifier=classifier).route("研究一下600519和000858")

    # 主规则先识别到多股比较并拦截，因此不会调用子意图模型。
    assert classifier.calls == []
    assert result.status == "unsupported"


def test_structured_subintent_output_is_strict_and_deduplicated():
    result = LLMStockResearchClassifier._normalise({
        "research_mode": "targeted",
        "sub_intents": ["company_quality", "entry_assessment", "company_quality"],
        "entity_mentions": [{"raw_name": "茅台", "entity_type": "company_or_stock"}],
        "clarification_question": None,
    })

    assert result.research_mode == "targeted"
    assert result.sub_intents == ("company_quality", "entry_assessment")
    assert result.entity_mentions == ("茅台",)


def test_comprehensive_subintent_excludes_redundant_labels():
    result = LLMStockResearchClassifier._normalise({
        "research_mode": "targeted",
        "sub_intents": ["comprehensive_research", "company_quality"],
        "entity_mentions": [{"raw_name": "600519", "entity_type": "code"}],
        "clarification_question": None,
    })

    assert result.research_mode == "comprehensive"
    assert result.sub_intents == ("comprehensive_research",)


def test_primary_intent_structured_output_is_strict():
    result = LLMPrimaryIntentClassifier._normalise({
        "intent": "clarification",
        "clarification_question": None,
    })

    assert result.intent == "clarification"
    assert result.clarification_question is not None


def test_primary_intent_structured_output_has_no_stock_subintent_field():
    result = LLMPrimaryIntentClassifier._normalise({
        "is_multi_task": True,
        "tasks": [
            {
                "intent": "investment_research",
                "task_query": "研究茅台",
                "entity_mentions": [{"raw_name": "茅台", "entity_type": "company_or_stock"}],
                "clarification_question": None,
            },
            {
                "intent": "market_analysis",
                "task_query": "看看 A 股市场情绪",
                "entity_mentions": [],
                "clarification_question": None,
            },
        ],
    })

    assert result.is_multi_task is True
    assert [task.intent for task in result.tasks] == ["investment_research", "market_analysis"]
    assert result.tasks[0].entity_mentions == ("茅台",)


def test_primary_intent_normalise_rejects_subintent_payload():
    try:
        LLMPrimaryIntentClassifier._normalise({
            "is_multi_task": False,
            "tasks": [{
                "intent": "investment_research",
                "task_query": "研究茅台",
                "sub_intents": ["company_quality"],
                "entity_mentions": [],
                "clarification_question": None,
            }],
        })
    except ValueError as exc:
        assert "sub_intents" in str(exc)
    else:
        raise AssertionError("主意图任务不应接受 sub_intents 字段")


def test_conversation_task_structured_output_keeps_stock_multi_labels_and_separate_knowledge_task():
    result = LLMConversationTaskDecomposer._normalise({
        "is_multi_task": True,
        "tasks": [
            {
                "intent": "investment_research",
                "task_query": "茅台经营怎么样，现在能买吗",
                "sub_intents": ["company_quality", "entry_assessment"],
                "entity_mentions": [{"raw_name": "茅台", "entity_type": "company_or_stock"}],
                "clarification_question": None,
            },
            {
                "intent": "investment_knowledge",
                "task_query": "股票要怎么看",
                "sub_intents": [],
                "entity_mentions": [],
                "clarification_question": None,
            },
        ],
    })

    assert result.is_multi_task is True
    assert result.tasks[0].sub_intents == ("company_quality", "entry_assessment")
    assert result.tasks[1].intent == "investment_knowledge"


def test_conversation_task_structured_output_allows_report_follow_up_without_stock_subintent():
    result = LLMConversationTaskDecomposer._normalise({
        "is_multi_task": False,
        "tasks": [{
            "intent": "report_follow_up",
            "task_query": "根据刚才报告，现在能买吗？",
            "sub_intents": [],
            "entity_mentions": [],
            "clarification_question": None,
        }],
    })

    assert result.is_multi_task is False
    assert result.tasks[0].intent == "report_follow_up"


def test_stock_subintent_llm_failure_falls_back_to_rule_mapping():
    classifier = StubClassifier(LLMCallError("模拟模型超时"))
    result = IntentRouter(classifier=classifier).route("技术上贵州茅台什么位置值得关注？")

    assert len(classifier.calls) == 1
    assert result.router_mode == "primary_rule+subintent_rule_fallback"
    assert result.status == "task_created"
    assert result.sub_intent == "entry_assessment"


def test_any_supported_a_share_code_can_create_a_research_task_without_name_mapping():
    classifier = StubClassifier(decision("comprehensive_research", mentions=("688001",)))
    result = IntentRouter(classifier=classifier).route("帮我研究 688001")

    assert result.status == "task_created"
    assert result.entity is not None and result.entity.symbol == "688001"


if __name__ == "__main__":
    tests = [value for name, value in globals().copy().items() if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
    print("✅ 主意图规则、单股子意图结构化输出与能力映射测试通过")
