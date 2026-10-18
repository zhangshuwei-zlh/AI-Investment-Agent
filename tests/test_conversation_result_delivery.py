from stock_platform.application.conversation_result_delivery import build_task_completion_message
from stock_platform.application.analysis_task_service import AnalysisTaskService
from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase


def test_task_result_is_delivered_to_its_origin_session_only_once(tmp_path):
    database = StockAnalysisDatabase(str(tmp_path / "delivery.db"))
    session = database.create_conversation_session(owner_id="user-1")
    origin = database.append_conversation_message(
        owner_id="user-1", session_id=session["id"], role="user", content="帮我研究贵州茅台",
    )
    task_id = database.create_analysis_task(
        symbol="600519", period="1y", model="test", enabled_analysts={},
        session_id=session["id"], origin_message_id=origin["id"],
    )

    first = database.deliver_analysis_task_result(
        task_id=task_id, owner_id="user-1", analysis_record_id=42, content="贵州茅台研究已完成。",
    )
    second = database.deliver_analysis_task_result(
        task_id=task_id, owner_id="user-1", analysis_record_id=42, content="不应重复写入。",
    )

    assert first["delivered"] is True
    assert second == {"delivered": False, "reason": "already_delivered"}
    task = database.get_analysis_task(task_id)
    assert task["delivery_status"] == "delivered"
    assert task["delivered_at"]
    messages = database.get_conversation_session(owner_id="user-1", session_id=session["id"])["messages"]
    assert [item["content"] for item in messages] == ["帮我研究贵州茅台", "贵州茅台研究已完成。"]
    assert messages[-1]["route_snapshot"] == {
        "kind": "task_final_result", "task_id": task_id,
        "analysis_record_id": 42, "origin_message_id": origin["id"],
    }


def test_console_task_without_session_never_writes_chat(tmp_path):
    database = StockAnalysisDatabase(str(tmp_path / "delivery.db"))
    task_id = database.create_analysis_task(symbol="600519", period="1y", model="test", enabled_analysts={})

    result = database.deliver_analysis_task_result(
        task_id=task_id, owner_id="user-1", analysis_record_id=42, content="不应写入会话。",
    )

    assert result == {"delivered": False, "reason": "no_origin_session"}
    assert database.get_analysis_task(task_id)["delivery_status"] == "not_applicable"


def test_chat_completion_message_is_compact_and_not_raw_agent_report():
    message = build_task_completion_message(
        task_id=9,
        analysis_record_id=10,
        research_context={"routing": {"sub_intents": ["company_quality"]}},
        result={
            "symbol": "600519",
            "stock_info": {"name": "贵州茅台", "symbol": "600519"},
            "final_decision": {"rating": "审慎关注", "summary": "盈利质量稳定，但估值仍需结合最新数据观察。", "risk_warning": "消费需求变化可能影响业绩。"},
            "agents_results": {"fundamental": {"analysis": "这是不应复制进会话的完整原始岗位报告。"}},
        },
    )

    assert "贵州茅台（600519）的公司经营分析已完成。" in message
    assert "核心结论：盈利质量稳定" in message
    assert "研究评级：审慎关注" in message
    assert "完整原始岗位报告" not in message
    assert "任务 #9 · 报告 #10" in message


def test_completed_service_task_writes_summary_back_to_origin_session(tmp_path):
    database = StockAnalysisDatabase(str(tmp_path / "delivery.db"))
    session = database.create_conversation_session(owner_id="user-1")
    origin = database.append_conversation_message(
        owner_id="user-1", session_id=session["id"], role="user", content="看看茅台经营怎么样",
    )
    record_id = database.save_analysis("600519", "贵州茅台", "1y", {}, {}, {}, {"summary": "经营质量稳定。"})

    class NoopTaskManager:
        def submit(self, *_args, **_kwargs):
            return None

    class FakeAnalyzer:
        def analyze(self, **_kwargs):
            return {
                "success": True, "saved_to_db": True, "analysis_record_id": record_id,
                "symbol": "600519", "stock_info": {"symbol": "600519", "name": "贵州茅台"},
                "final_decision": {"summary": "经营质量稳定。", "rating": "审慎关注"},
                "agents_results": {}, "data_snapshot": {},
            }

    service = AnalysisTaskService(
        database=database, task_manager=NoopTaskManager(), analysis_service_factory=FakeAnalyzer,
    )
    context = {
        "memory_owner_id": "user-1", "session_id": session["id"], "origin_message_id": origin["id"],
        # 这里验证会话交付本身，不依赖 Research Memory 的外键记录。
        "intent": "market_analysis", "sub_intent": "company_quality", "sub_intents": ["company_quality"],
        "query": "看看茅台经营怎么样", "entity": {"symbol": "600519", "name": "贵州茅台"},
        "workflow": {"key": "fundamental_quality", "label": "公司经营分析"},
    }
    task_id = service.submit(symbol="600519", period="1y", routing_context=context)
    task = database.get_analysis_task(task_id)
    service._run(
        task_id=task_id, symbol="600519", period=task["period"], research_mode=task["research_mode"],
        research_context=task["research_context"], selected_model="test",
    )

    messages = database.get_conversation_session(owner_id="user-1", session_id=session["id"])["messages"]
    assert database.get_analysis_task(task_id)["delivery_status"] == "delivered"
    assert len(messages) == 2
    assert "贵州茅台（600519）的公司经营分析已完成。" in messages[-1]["content"]
