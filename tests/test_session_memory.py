from pathlib import Path

from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase


def test_session_persists_messages_and_router_state(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "session.db")
    session = database.create_conversation_session(owner_id="user_001")
    database.append_conversation_message(
        owner_id="user_001", session_id=session["id"], role="user",
        content="帮我研究一下贵州茅台", route_snapshot={},
    )
    database.append_conversation_message(
        owner_id="user_001", session_id=session["id"], role="assistant",
        content="已识别为完整研究", route_snapshot={"routes": [{"intent": "investment_research"}]},
    )
    restored = database.update_conversation_session_state(
        owner_id="user_001", session_id=session["id"],
        recent_confirmed_security="600519", last_intent="investment_research",
    )

    assert restored is not None
    assert restored["recent_confirmed_security"] == "600519"
    assert restored["last_intent"] == "investment_research"
    assert [message["content"] for message in restored["messages"]] == ["帮我研究一下贵州茅台", "已识别为完整研究"]
    assert restored["messages"][1]["route_snapshot"]["routes"][0]["intent"] == "investment_research"


def test_session_keeps_pending_original_query_for_later_code_completion(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "session.db")
    session = database.create_conversation_session(owner_id="user_001")

    database.update_conversation_session_state(
        owner_id="user_001", session_id=session["id"],
        pending_clarification="具体股票名称或代码",
        pending_query="宇树科技公司怎么样？",
        last_intent="investment_research",
    )
    restored = database.get_conversation_session(owner_id="user_001", session_id=session["id"])

    assert restored is not None
    assert restored["pending_clarification"] == "具体股票名称或代码"
    assert restored["pending_query"] == "宇树科技公司怎么样？"


def test_conversation_session_is_isolated_by_owner(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "session.db")
    session = database.create_conversation_session(owner_id="user_001")

    assert database.get_conversation_session(owner_id="user_002", session_id=session["id"]) is None
