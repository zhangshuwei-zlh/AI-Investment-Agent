from pathlib import Path

from stock_platform.application.user_profile_memory import ProfileCandidate, UserProfileMemoryService
from stock_platform.infrastructure.persistence.stock_analysis_database import StockAnalysisDatabase


class _FakeExtractor:
    def __init__(self, candidates: list[ProfileCandidate]):
        self.candidates = candidates
        self.calls = 0

    def extract(self, *_args, **_kwargs) -> list[ProfileCandidate]:
        self.calls += 1
        return self.candidates


def test_single_stock_research_does_not_become_an_industry_preference(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "profile.db")
    extractor = _FakeExtractor([
        ProfileCandidate("industry_preferences", ["科技"], 0.95, "explicit_statement", "append"),
    ])
    service = UserProfileMemoryService(database=database, extractor=extractor)

    outcome = service.observe(owner_id="user_001", query="帮我分析宁德时代", conversation_history=[])

    assert outcome["updated"] is False
    assert extractor.calls == 0
    assert service.get_context("user_001")["industry_preferences"] == []


def test_explicit_preference_is_versioned_with_evidence(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "profile.db")
    extractor = _FakeExtractor([
        ProfileCandidate("industry_preferences", ["科技", "医药"], 0.92, "explicit_statement", "append"),
        ProfileCandidate("risk_preference", "稳健", 0.91, "explicit_statement"),
        ProfileCandidate("investment_horizon", "长期", 0.90, "explicit_statement"),
    ])
    service = UserProfileMemoryService(database=database, extractor=extractor)

    outcome = service.observe(
        owner_id="user_001",
        query="我主要关注科技和医药，风险偏好稳健，长期投资。",
        conversation_history=[],
    )

    assert outcome["updated"] is True
    profile = service.get_context("user_001")
    assert profile["industry_preferences"] == ["科技", "医药"]
    assert profile["risk_preference"] == "稳健"
    assert profile["investment_horizon"] == "长期"
    assert profile["field_confidence"]["risk_preference"] == 0.91
    evidence = database.list_user_profile_evidence(owner_id="user_001")
    assert len(evidence) == 3
    assert all(item["source_text"].startswith("我主要关注") for item in evidence)


def test_weaker_conflicting_candidate_does_not_overwrite_existing_profile(tmp_path: Path):
    database = StockAnalysisDatabase(tmp_path / "profile.db")
    first = UserProfileMemoryService(database=database, extractor=_FakeExtractor([
        ProfileCandidate("risk_preference", "稳健", 0.95, "explicit_statement"),
    ]))
    first.observe(owner_id="user_001", query="我的风险偏好稳健", conversation_history=[])
    second = UserProfileMemoryService(database=database, extractor=_FakeExtractor([
        ProfileCandidate("risk_preference", "进取", 0.80, "explicit_statement"),
    ]))

    outcome = second.observe(owner_id="user_001", query="我现在比较进取", conversation_history=[])

    assert outcome["updated"] is False
    assert second.get_context("user_001")["risk_preference"] == "稳健"
