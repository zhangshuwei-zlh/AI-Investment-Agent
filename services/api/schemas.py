"""HTTP API 输入输出契约。"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class AnalysisTaskCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=20, description="股票代码或名称")
    # period 保留给旧客户端和图表接口；新任务由 research_mode 决定。
    period: str = Field(default="1y", pattern=r"^(3y|1y|6mo|3mo|1mo)$")
    research_mode: Literal["quick_scan", "standard", "long_term"] = "standard"
    selected_model: Optional[str] = Field(default=None, max_length=200)
    enabled_analysts: dict[str, bool] = Field(default_factory=dict)


class AnalysisTaskResponse(BaseModel):
    id: int
    symbol: str
    period: str
    research_mode: str = "standard"
    research_context: dict[str, Any] = Field(default_factory=dict)
    model: Optional[str] = None
    enabled_analysts: dict[str, bool]
    status: str
    stage: str
    progress: int
    error: Optional[str] = None
    analysis_record_id: Optional[int] = None
    # 会话端交付状态与任务执行状态分开：分析完成不等于结果已被写入来源会话。
    delivery_status: str = "not_applicable"
    delivered_at: Optional[str] = None
    trace_event_count: int = 0
    created_at: str
    updated_at: str


class ResearchQueryCreate(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="用户自然语言研究请求")
    context_symbol: Optional[str] = Field(default=None, max_length=20, description="多轮对话中继承的当前标的")
    selected_model: Optional[str] = Field(default=None, max_length=200)
    conversation_history: list["ResearchConversationTurn"] = Field(default_factory=list, max_length=8)
    session_id: Optional[str] = Field(default=None, min_length=1, max_length=80)


class ResearchConversationTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class SecurityEntityResponse(BaseModel):
    mention: str
    symbol: str
    name: str
    exchange: str
    canonical_id: str
    asset_type: str


class ResearchWorkflowResponse(BaseModel):
    key: str
    label: str
    description: str
    enabled_analysts: dict[str, bool]
    required_skills: list[str] = Field(default_factory=list)
    optional_skills: list[str] = Field(default_factory=list)


class ResearchRouteResponse(BaseModel):
    status: Literal["task_created", "clarification", "redirect", "unsupported", "answer"]
    intent: str
    sub_intent: str
    message: str
    entity: Optional[SecurityEntityResponse] = None
    workflow: Optional[ResearchWorkflowResponse] = None
    missing_information: list[str] = Field(default_factory=list)
    reason: str = ""
    sub_intents: list[str] = Field(default_factory=list)
    requested_dimensions: list[str] = Field(default_factory=list)
    requested_capabilities: list[str] = Field(default_factory=list)
    router_mode: str = "rule_fallback"
    task: Optional[AnalysisTaskResponse] = None


class ResearchQueryResponse(ResearchRouteResponse):
    """一次会话请求的聚合响应。

    单任务时 ``routes`` 也保留一项，便于前端使用统一渲染逻辑；根字段与该项
    保持兼容。多任务时根字段仅用于会话摘要，具体执行结果以 ``routes`` 为准。
    """

    routes: list[ResearchRouteResponse] = Field(default_factory=list)
    tasks: list[AnalysisTaskResponse] = Field(default_factory=list)
    profile_memory_updated: bool = False
    session_id: Optional[str] = None


class ConversationSessionCreate(BaseModel):
    title: str = Field(default="投资研究会话", max_length=120)


class ConversationMessageResponse(BaseModel):
    id: int
    session_id: str
    role: Literal["user", "assistant"]
    content: str
    route_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class ConversationSessionResponse(BaseModel):
    id: str
    title: str
    recent_confirmed_security: Optional[str] = None
    pending_clarification: Optional[str] = None
    last_intent: Optional[str] = None
    summary: str = ""
    status: str
    created_at: str
    updated_at: str


class ConversationSessionDetailResponse(ConversationSessionResponse):
    messages: list[ConversationMessageResponse] = Field(default_factory=list)


class UserProfileResponse(BaseModel):
    """当前用户画像的可调用快照，不返回原始会话文本。"""

    industry_preferences: list[str] = Field(default_factory=list)
    risk_preference: str = "未明确"
    investment_horizon: str = "未明确"
    field_confidence: dict[str, float] = Field(default_factory=dict)
    updated_at: Optional[str] = None


class AnalysisTraceEventResponse(BaseModel):
    id: int
    task_id: int
    phase: str
    event_type: str
    actor: Optional[str] = None
    status: str
    title: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class ResearchMemoryResponse(BaseModel):
    """一条轻量的股票研究长期记忆索引。"""

    id: int
    task_id: int
    analysis_record_id: int
    symbol: str
    stock_name: str
    workflow_key: str
    sub_intents: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    summary: str
    event_times: list[str] = Field(default_factory=list)
    data_as_of: Optional[str] = None
    analysis_completed_at: str
    evidence_ids: list[str] = Field(default_factory=list)
    status: str
    version: int
    created_at: str
    updated_at: str


class HealthResponse(BaseModel):
    status: str
    service: str


class StrategyRunRequest(BaseModel):
    model: Optional[str] = Field(default=None, max_length=200)
    options: dict[str, Any] = Field(default_factory=dict)

    def merged_options(self) -> dict[str, Any]:
        return {**self.options, **({"model": self.model} if self.model else {})}


class SelectionRunRequest(BaseModel):
    top_n: int = Field(default=10, ge=1, le=50)


class AnalysisRecordSummary(BaseModel):
    id: int
    symbol: str
    stock_name: str
    analysis_date: str
    period: str
    rating: str
    created_at: str
    is_saved: bool = False


class AnalysisRecordDetail(AnalysisRecordSummary):
    stock_info: dict[str, Any]
    agents_results: dict[str, Any]
    discussion_result: Any
    final_decision: Any
    data_snapshot: dict[str, Any] = Field(default_factory=dict)


class ResearchFeedbackCreate(BaseModel):
    """用户对研究体验的反馈，不用于判断投资结果。"""

    usefulness: int = Field(ge=1, le=5, description="研究是否有用")
    clarity: int = Field(ge=1, le=5, description="结论是否清晰")
    trust: int = Field(ge=1, le=5, description="证据和风险提示是否可信")
    issue_tags: list[Literal["incomplete_data", "factual_error", "unclear_explanation", "low_actionability", "other"]] = Field(default_factory=list, max_length=5)
    comment: str = Field(default="", max_length=500)


class ResearchFeedbackResponse(ResearchFeedbackCreate):
    analysis_record_id: int
    created_at: str
    updated_at: str


class StockChartPoint(BaseModel):
    date: str
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    close: float
    volume: Optional[float] = None
    ma5: Optional[float] = None
    ma20: Optional[float] = None


class StockChartResponse(BaseModel):
    symbol: str
    period: str
    points: list[StockChartPoint]


class MonitorCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    rating: str = Field(default="买入", max_length=50)
    entry_range: dict[str, float]
    take_profit: Optional[float] = None
    stop_loss: Optional[float] = None
    check_interval: int = Field(default=30, ge=5, le=120)
    notification_enabled: bool = True
    quant_enabled: bool = False
    quant_config: Optional[dict[str, Any]] = None
    refresh_price: bool = False

    @model_validator(mode="after")
    def validate_entry_range(self):
        minimum = self.entry_range.get("min")
        maximum = self.entry_range.get("max")
        if minimum is None or maximum is None or minimum <= 0 or maximum <= minimum:
            raise ValueError("entry_range 必须包含正数 min/max，且 max 大于 min")
        return self


class MonitorUpdate(BaseModel):
    rating: str = Field(max_length=50)
    entry_range: dict[str, float]
    take_profit: Optional[float] = None
    stop_loss: Optional[float] = None
    check_interval: int = Field(ge=5, le=120)
    notification_enabled: bool
    quant_enabled: bool = False
    quant_config: Optional[dict[str, Any]] = None

    @model_validator(mode="after")
    def validate_entry_range(self):
        minimum = self.entry_range.get("min")
        maximum = self.entry_range.get("max")
        if minimum is None or maximum is None or minimum <= 0 or maximum <= minimum:
            raise ValueError("entry_range 必须包含正数 min/max，且 max 大于 min")
        return self


class MonitorResponse(BaseModel):
    id: int
    symbol: str
    name: str
    rating: str
    entry_range: dict[str, Any]
    take_profit: Optional[float] = None
    stop_loss: Optional[float] = None
    current_price: Optional[float] = None
    last_checked: Optional[str] = None
    check_interval: int
    notification_enabled: bool
    trading_hours_only: bool
    quant_enabled: bool
    quant_config: Optional[dict[str, Any]] = None
    created_at: str
    updated_at: str


class MonitorNotificationResponse(BaseModel):
    id: int
    stock_id: int
    symbol: str
    name: str
    type: str
    message: str
    triggered_at: str
    sent: bool


class MonitoringRuntimeResponse(BaseModel):
    monitored_stock_count: int
    pending_notification_count: int
    monitoring_active: bool


class SchedulerStateResponse(BaseModel):
    status: dict[str, Any]
    config: dict[str, Any]


class SchedulerConfigUpdate(BaseModel):
    enabled: bool
    market: Literal["CN", "US", "HK"]
    trading_days: list[int] = Field(min_length=1)
    auto_stop: bool
    pre_market_minutes: int = Field(ge=0, le=30)
    post_market_minutes: int = Field(ge=0, le=30)

    @model_validator(mode="after")
    def validate_trading_days(self):
        if any(day < 1 or day > 7 for day in self.trading_days):
            raise ValueError("trading_days 只能包含 1 到 7")
        if len(set(self.trading_days)) != len(self.trading_days):
            raise ValueError("trading_days 不能包含重复日期")
        return self


class QuantConnectionResponse(BaseModel):
    success: bool
    message: str


class PortfolioStockCreate(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    cost_price: Optional[float] = Field(default=None, ge=0)
    quantity: Optional[int] = Field(default=None, ge=0)
    note: str = Field(default="", max_length=1000)
    auto_monitor: bool = True
    opened_at: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class PortfolioStockUpdate(BaseModel):
    code: Optional[str] = Field(default=None, min_length=1, max_length=20)
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    cost_price: Optional[float] = Field(default=None, ge=0)
    quantity: Optional[int] = Field(default=None, ge=0)
    note: Optional[str] = Field(default=None, max_length=1000)
    auto_monitor: Optional[bool] = None
    opened_at: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        if not self.model_fields_set:
            raise ValueError("至少提供一个待更新字段")
        return self


class PortfolioStockResponse(BaseModel):
    id: int
    code: str
    name: str
    cost_price: Optional[float] = None
    quantity: Optional[int] = None
    note: Optional[str] = None
    auto_monitor: bool
    opened_at: Optional[str] = None
    created_at: str
    updated_at: str


class PortfolioAnalysisTaskCreate(BaseModel):
    mode: Literal["sequential", "parallel"] = "sequential"
    period: str = Field(default="1y", pattern=r"^(1y|6mo|3mo|1mo)$")
    selected_agents: Optional[list[str]] = None
    max_workers: int = Field(default=3, ge=1, le=10)
    sync_monitor: bool = False
    send_notification: bool = False


class PortfolioAnalysisTaskResponse(BaseModel):
    id: int
    stock_codes: list[str]
    mode: str
    period: str
    selected_agents: list[str]
    max_workers: int
    sync_monitor: bool
    send_notification: bool
    total: int
    completed: int
    succeeded: int
    failed: int
    status: str
    stage: str
    progress: int
    result_summary: Optional[dict[str, Any]] = None
    result_items: list[dict[str, Any]] = Field(default_factory=list)
    error: Optional[str] = None
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    updated_at: str
