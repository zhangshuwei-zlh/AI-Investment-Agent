"""单股研究的时间口径。

研究模式定义的是一次研究共同站立的事实边界与目标周期；它不是让所有
岗位使用同一个历史回看长度。岗位自己的历史窗口定义在
``stock_platform.research.profiles`` 中。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo


ResearchMode = Literal["quick_scan", "standard", "long_term"]


@dataclass(frozen=True)
class ResearchModeDefinition:
    key: ResearchMode
    label: str
    description: str
    chart_period: str
    thesis_horizon: str
    execution_horizon: str


RESEARCH_MODES: dict[ResearchMode, ResearchModeDefinition] = {
    "quick_scan": ResearchModeDefinition(
        key="quick_scan", label="快速扫描", description="短线初筛与近期风险确认",
        chart_period="3mo", thesis_horizon="1–3 个月", execution_horizon="1–5 个交易日",
    ),
    "standard": ResearchModeDefinition(
        key="standard", label="标准研究", description="投前研究与中期逻辑判断",
        chart_period="1y", thesis_horizon="6–12 个月", execution_horizon="5–20 个交易日",
    ),
    "long_term": ResearchModeDefinition(
        key="long_term", label="长期配置", description="长期配置与基本面复核",
        chart_period="3y", thesis_horizon="1–3 年", execution_horizon="不提供短期买卖时点",
    ),
}

LEGACY_PERIOD_MODE: dict[str, ResearchMode] = {
    "1mo": "quick_scan", "3mo": "quick_scan", "6mo": "standard", "1y": "standard", "3y": "long_term",
}


def normalize_research_mode(value: str | None, *, legacy_period: str | None = None) -> ResearchMode:
    if value in RESEARCH_MODES:
        return value  # type: ignore[return-value]
    return LEGACY_PERIOD_MODE.get(str(legacy_period or ""), "standard")


def latest_completed_a_share_close(now: datetime | None = None) -> datetime:
    """给默认收盘研究一个可解释的截止点。

    这里不伪装成交易日历：节假日可能仍需由数据源实际可用日期校正。因此
    结果还会在 ``ResearchTimeContext`` 中标注为 ``latest_completed_session``。
    """
    current = now.astimezone(ZoneInfo("Asia/Shanghai")) if now else datetime.now(ZoneInfo("Asia/Shanghai"))
    candidate = current.date()
    if current.time() < time(15, 0):
        candidate -= timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate -= timedelta(days=1)
    return datetime.combine(candidate, time(15, 0), tzinfo=ZoneInfo("Asia/Shanghai"))


@dataclass(frozen=True)
class ResearchTimeContext:
    research_mode: ResearchMode
    mode_label: str
    as_of: str
    as_of_policy: str
    thesis_horizon: str
    execution_horizon: str
    chart_period: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def create_research_time_context(
    research_mode: str | None,
    *,
    legacy_period: str | None = None,
    now: datetime | None = None,
) -> ResearchTimeContext:
    mode = normalize_research_mode(research_mode, legacy_period=legacy_period)
    definition = RESEARCH_MODES[mode]
    as_of = latest_completed_a_share_close(now)
    return ResearchTimeContext(
        research_mode=mode,
        mode_label=definition.label,
        as_of=as_of.isoformat(timespec="seconds"),
        as_of_policy="latest_completed_session",
        thesis_horizon=definition.thesis_horizon,
        execution_horizon=definition.execution_horizon,
        chart_period=definition.chart_period,
    )
