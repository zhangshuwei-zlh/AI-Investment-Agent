"""五个分析师提示词输出契约的运行时校验实现。

``AgentReport`` 的 position/claims/risks 等字段是研究引擎内部的公共协作
字段。真正规定分析师“应该输出什么”的内容位于 ``prompts/stock/*.toml``；
本模块只在模型返回 JSON 后，按对应岗位的同一结构做缺省值、枚举和类型校验。
它不替代提示词，也不参与生成分析结论。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar


STRUCTURED_RESULT_VERSION = 1


def _text(value: Any, default: str = "") -> str:
    return default if value is None else str(value).strip()


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _text_list(value: Any, limit: int = 6) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_text(item) for item in value[:limit] if _text(item)]


def _dict_list(value: Any, limit: int = 6) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value[:limit] if isinstance(item, dict)]


def _enum(value: Any, allowed: set[str], default: str) -> str:
    candidate = _text(value).lower()
    return candidate if candidate in allowed else default


def _summary(value: Any, default_status: str = "unavailable") -> dict[str, str]:
    item = _mapping(value)
    return {"status": _text(item.get("status"), default_status), "summary": _text(item.get("summary"))}


@dataclass(frozen=True)
class TechnicalAnalysisResult:
    technical_assessment: dict[str, str]
    current_trend: dict[str, str]
    entry_assessment: dict[str, Any]
    key_levels: list[dict[str, Any]] = field(default_factory=list)
    watch_next: list[str] = field(default_factory=list)
    invalidation_conditions: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    data_limitations: list[str] = field(default_factory=list)
    schema_version: ClassVar[int] = STRUCTURED_RESULT_VERSION

    @classmethod
    def from_dict(cls, raw: Any) -> "TechnicalAnalysisResult":
        value = _mapping(raw)
        assessment = _mapping(value.get("technical_assessment"))
        trend = _mapping(value.get("current_trend"))
        entry = _mapping(value.get("entry_assessment"))
        return cls(
            technical_assessment={
                "status": _enum(assessment.get("status"), {"strong", "constructive", "neutral", "weak", "insufficient"}, "insufficient"),
                "summary": _text(assessment.get("summary")),
            },
            current_trend={"status": _text(trend.get("status"), "数据不足"), "summary": _text(trend.get("summary"))},
            entry_assessment={
                "status": _enum(entry.get("status"), {"eligible", "watch", "not_ready", "insufficient"}, "insufficient"),
                "setup_type": _text(entry.get("setup_type"), "none"),
                "conclusion": _text(entry.get("conclusion")),
                "rules_met": _text_list(entry.get("rules_met")),
                "rules_unmet": _text_list(entry.get("rules_unmet")),
                "watch_zone": entry.get("watch_zone") if isinstance(entry.get("watch_zone"), (dict, str)) else None,
                "confirmation": _text(entry.get("confirmation")),
                "invalidation": _text(entry.get("invalidation")),
            },
            key_levels=[
                {"type": _text(item.get("type")), "price": item.get("price"), "reason": _text(item.get("reason"))}
                for item in _dict_list(value.get("key_levels"))
            ],
            watch_next=_text_list(value.get("watch_next")),
            invalidation_conditions=_text_list(value.get("invalidation_conditions"), 4),
            contradictions=_text_list(value.get("contradictions"), 4),
            data_limitations=_text_list(value.get("data_limitations")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, **asdict(self)}


@dataclass(frozen=True)
class FundamentalAnalysisResult:
    fundamental_conclusion: dict[str, str]
    dimension_judgements: dict[str, dict[str, str]]
    positive_signals: list[str] = field(default_factory=list)
    risk_signals: list[str] = field(default_factory=list)
    watch_conditions: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    data_limitations: list[str] = field(default_factory=list)
    schema_version: ClassVar[int] = STRUCTURED_RESULT_VERSION

    DIMENSIONS: ClassVar[tuple[str, ...]] = ("profitability_quality", "earnings_momentum", "cashflow_quality", "financial_health")

    @classmethod
    def from_dict(cls, raw: Any) -> "FundamentalAnalysisResult":
        value = _mapping(raw)
        conclusion = _mapping(value.get("fundamental_conclusion"))
        source = _mapping(value.get("dimension_judgements"))
        judgements = {}
        for key in cls.DIMENSIONS:
            item = _mapping(source.get(key))
            judgements[key] = {
                "status": _enum(item.get("status"), {"positive", "neutral", "negative", "insufficient"}, "insufficient"),
                "summary": _text(item.get("summary")),
            }
        return cls(
            fundamental_conclusion={
                "status": _enum(conclusion.get("status"), {"support", "neutral", "oppose", "insufficient"}, "insufficient"),
                "summary": _text(conclusion.get("summary")),
            },
            dimension_judgements=judgements,
            positive_signals=_text_list(value.get("positive_signals")),
            risk_signals=_text_list(value.get("risk_signals")),
            watch_conditions=_text_list(value.get("watch_conditions")),
            contradictions=_text_list(value.get("contradictions"), 4),
            data_limitations=_text_list(value.get("data_limitations")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, **asdict(self)}


@dataclass(frozen=True)
class FundFlowAnalysisResult:
    data_scope: dict[str, Any]
    flow_assessment: dict[str, str]
    price_volume_confirmation: dict[str, str]
    trading_implication: dict[str, str]
    watch_next: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    data_limitations: list[str] = field(default_factory=list)
    schema_version: ClassVar[int] = STRUCTURED_RESULT_VERSION

    @classmethod
    def from_dict(cls, raw: Any) -> "FundFlowAnalysisResult":
        value = _mapping(raw)
        scope = _mapping(value.get("data_scope"))
        flow = _mapping(value.get("flow_assessment"))
        return cls(
            data_scope={
                "granularity": _enum(scope.get("granularity"), {"daily_detail", "snapshot", "proxy", "unavailable"}, "unavailable"),
                "as_of": _text(scope.get("as_of")),
                "coverage": _text(scope.get("coverage")),
                "limitations": _text_list(scope.get("limitations")),
            },
            flow_assessment={
                "status": _enum(flow.get("status"), {"support", "neutral", "pressure", "unavailable"}, "unavailable"),
                "direction": _text(flow.get("direction"), "unknown"),
                "persistence": _text(flow.get("persistence"), "not_available"),
                "summary": _text(flow.get("summary")),
            },
            price_volume_confirmation=_summary(value.get("price_volume_confirmation")),
            trading_implication=_summary(value.get("trading_implication")),
            watch_next=_text_list(value.get("watch_next")),
            contradictions=_text_list(value.get("contradictions"), 4),
            data_limitations=_text_list(value.get("data_limitations")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, **asdict(self)}


@dataclass(frozen=True)
class MarketSentimentAnalysisResult:
    data_scope: dict[str, Any]
    market_environment: dict[str, str]
    breadth: dict[str, str]
    risk_appetite: dict[str, str]
    liquidity_activity: dict[str, str]
    impact_on_stock: dict[str, str]
    watch_next: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    data_limitations: list[str] = field(default_factory=list)
    schema_version: ClassVar[int] = STRUCTURED_RESULT_VERSION

    @classmethod
    def from_dict(cls, raw: Any) -> "MarketSentimentAnalysisResult":
        value = _mapping(raw)
        scope = _mapping(value.get("data_scope"))
        environment = _mapping(value.get("market_environment"))
        return cls(
            data_scope={
                "available_dimensions": _text_list(scope.get("available_dimensions"), 8),
                "missing_dimensions": _text_list(scope.get("missing_dimensions"), 8),
                "as_of": _text(scope.get("as_of")),
            },
            market_environment={
                "status": _enum(environment.get("status"), {"supportive", "neutral", "cautious", "unavailable"}, "unavailable"),
                "summary": _text(environment.get("summary")),
            },
            breadth=_summary(value.get("breadth")),
            risk_appetite=_summary(value.get("risk_appetite")),
            liquidity_activity=_summary(value.get("liquidity_activity")),
            impact_on_stock=_summary(value.get("impact_on_stock")),
            watch_next=_text_list(value.get("watch_next")),
            contradictions=_text_list(value.get("contradictions"), 4),
            data_limitations=_text_list(value.get("data_limitations")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, **asdict(self)}


@dataclass(frozen=True)
class NewsAnalysisResult:
    event_summary: list[dict[str, str]]
    impact_assessment: dict[str, str]
    market_expectation: dict[str, str]
    follow_up_events: list[str] = field(default_factory=list)
    risk_signals: list[str] = field(default_factory=list)
    watch_next: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    data_limitations: list[str] = field(default_factory=list)
    schema_version: ClassVar[int] = STRUCTURED_RESULT_VERSION

    @classmethod
    def from_dict(cls, raw: Any) -> "NewsAnalysisResult":
        value = _mapping(raw)
        impact = _mapping(value.get("impact_assessment"))
        expectation = _mapping(value.get("market_expectation"))
        events = []
        for item in _dict_list(value.get("event_summary")):
            events.append({
                "title": _text(item.get("title")),
                "published_at": _text(item.get("published_at")),
                "source": _text(item.get("source")),
                "nature": _text(item.get("nature"), "unknown"),
                "credibility": _text(item.get("credibility"), "unknown"),
                "importance": _text(item.get("importance"), "unknown"),
                "fact": _text(item.get("fact")),
            })
        return cls(
            event_summary=events,
            impact_assessment={
                "status": _enum(impact.get("status"), {"positive", "neutral", "negative", "mixed", "unavailable"}, "unavailable"),
                "short_term": _text(impact.get("short_term")),
                "medium_term": _text(impact.get("medium_term")),
                "industry": _text(impact.get("industry")),
                "summary": _text(impact.get("summary")),
            },
            market_expectation={
                "surprise": _text(expectation.get("surprise"), "unknown"),
                "market_reaction": _text(expectation.get("market_reaction")),
                "prepriced_risk": _text(expectation.get("prepriced_risk")),
            },
            follow_up_events=_text_list(value.get("follow_up_events")),
            risk_signals=_text_list(value.get("risk_signals")),
            watch_next=_text_list(value.get("watch_next")),
            contradictions=_text_list(value.get("contradictions"), 4),
            data_limitations=_text_list(value.get("data_limitations")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, **asdict(self)}


ROLE_RESULT_TYPES = {
    "technical": TechnicalAnalysisResult,
    "fundamental": FundamentalAnalysisResult,
    "fund_flow": FundFlowAnalysisResult,
    "market_sentiment": MarketSentimentAnalysisResult,
    "news": NewsAnalysisResult,
}


def validate_role_result(agent: str, value: Any) -> dict[str, Any]:
    """按岗位选择唯一校验器；不允许用一个通用结果解释所有岗位。"""
    result_type = ROLE_RESULT_TYPES.get(agent)
    if result_type is None:
        return {"schema_version": STRUCTURED_RESULT_VERSION, **_mapping(value)}
    return result_type.from_dict(value).to_dict()


# 兼容已经接入该函数的旧调用方；新代码使用 validate_role_result。
normalize_structured_result = validate_role_result


def structured_result_contract(agent: str) -> str:
    contracts = {
        "technical": "technical_assessment/current_trend/entry_assessment/key_levels/watch_next/invalidation_conditions/contradictions/data_limitations",
        "fundamental": "fundamental_conclusion/dimension_judgements/positive_signals/risk_signals/watch_conditions/contradictions/data_limitations",
        "fund_flow": "data_scope/flow_assessment/price_volume_confirmation/trading_implication/watch_next/contradictions/data_limitations",
        "market_sentiment": "data_scope/market_environment/breadth/risk_appetite/liquidity_activity/impact_on_stock/watch_next/contradictions/data_limitations",
        "news": "event_summary/impact_assessment/market_expectation/follow_up_events/risk_signals/watch_next/contradictions/data_limitations",
    }
    return contracts.get(agent, "岗位专属结构化结果")
