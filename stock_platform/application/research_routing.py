"""自然语言研究入口的受控路由。

后端规则能唯一确认主意图时直接路由；规则无法确认时，主意图模型判断当前
输入是单任务还是多任务，并将每项任务匹配到已有一级意图。主意图模型不判断
单股研究子意图；每个单股任务再由独立模型结合会话上下文识别研究维度。
真正的 Skill 与 Workflow 仍由后端白名单决定，并写入 ``research_context``。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import json
import logging
import re
from typing import Any, Literal, Protocol

import prompts
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, DeepSeekClient, LLMCallError


RouteStatus = Literal["task_created", "clarification", "redirect", "unsupported", "answer"]


@dataclass(frozen=True)
class SecurityEntity:
    mention: str
    symbol: str
    name: str
    exchange: str = "SSE"
    canonical_id: str = ""
    asset_type: str = "cn_stock"

    def to_dict(self) -> dict[str, str]:
        value = asdict(self)
        value["canonical_id"] = self.canonical_id or f"{self.symbol}.{self.exchange}"
        return value


@dataclass(frozen=True)
class WorkflowDefinition:
    key: str
    label: str
    description: str
    enabled_analysts: dict[str, bool]
    required_skills: tuple[str, ...]
    optional_skills: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "enabled_analysts": dict(self.enabled_analysts),
            "required_skills": list(self.required_skills),
            "optional_skills": list(self.optional_skills),
        }


@dataclass
class RouteResult:
    status: RouteStatus
    intent: str
    sub_intent: str
    message: str
    entity: SecurityEntity | None = None
    workflow: WorkflowDefinition | None = None
    missing_information: list[str] = field(default_factory=list)
    reason: str = ""
    sub_intents: list[str] = field(default_factory=list)
    requested_dimensions: list[str] = field(default_factory=list)
    requested_capabilities: list[str] = field(default_factory=list)
    router_mode: str = "rule_fallback"

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "intent": self.intent,
            "sub_intent": self.sub_intent,
            "message": self.message,
            "entity": self.entity.to_dict() if self.entity else None,
            "workflow": self.workflow.to_dict() if self.workflow else None,
            "missing_information": self.missing_information,
            "reason": self.reason,
            "sub_intents": self.sub_intents or ([self.sub_intent] if self.sub_intent else []),
            "requested_dimensions": self.requested_dimensions,
            "requested_capabilities": self.requested_capabilities,
            "router_mode": self.router_mode,
        }


logger = logging.getLogger(__name__)


def _report_context_text(report: dict[str, Any] | None) -> str:
    """把会话报告压缩为主意图和问答模型可消费的事实包。

    不传入整个原始分析记录，既控制 Prompt 体积，也避免让“历史报告”被误读为
    报告之后发生的实时事实。这里保留用户继续追问需要的结论、条件、风险和来源。
    """
    if not isinstance(report, dict) or report.get("kind") != "research_report":
        return "无"
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    guidance = report.get("guidance") if isinstance(report.get("guidance"), dict) else {}
    lines = [
        f"报告：{str(report.get('title') or '研究报告')}",
        f"报告 ID：{str(report.get('analysis_record_id') or '未标注')}",
        f"数据截至：{str(report.get('generated_at') or '未标注')}",
        f"整体结论：{str(summary.get('conclusion') or '未标注')}",
        f"研究评级：{str(summary.get('rating') or '未标注')}",
    ]
    if guidance:
        for label, key in (("当前倾向", "stance"), ("未持有时", "if_unheld"), ("已持有时", "if_held")):
            value = str(guidance.get(key) or "").strip()
            if value:
                lines.append(f"{label}：{value}")
        signals = guidance.get("watch_signals") or []
        if isinstance(signals, list) and signals:
            lines.append("接下来关注：" + "；".join(str(item) for item in signals[:3] if item))
    for dimension in report.get("dimensions") or []:
        if not isinstance(dimension, dict):
            continue
        title = str(dimension.get("title") or dimension.get("key") or "研究维度")
        conclusion = str(dimension.get("conclusion") or "").strip()
        if conclusion:
            lines.append(f"{title}：{conclusion[:1200]}")
        sources = dimension.get("sources") or []
        if isinstance(sources, list):
            labels = [str(item.get("description") or item.get("source") or "") for item in sources[:3] if isinstance(item, dict)]
            labels = [item for item in labels if item]
            if labels:
                lines.append(f"{title}来源：" + "；".join(labels))
    risk_and_gaps = report.get("risk_and_gaps") if isinstance(report.get("risk_and_gaps"), dict) else {}
    for label, key in (("已识别风险", "risks"), ("数据限制", "gaps")):
        values = risk_and_gaps.get(key) or []
        if isinstance(values, list) and values:
            lines.append(f"{label}：" + "；".join(str(item) for item in values[:6] if item))
    return "\n".join(lines)[:14000]


@dataclass(frozen=True)
class RouterDecision:
    """单股研究子意图模型的受控输出；它尚不是可执行任务。"""

    research_mode: str
    sub_intents: tuple[str, ...]
    entity_mentions: tuple[str, ...]
    clarification_question: str | None


@dataclass(frozen=True)
class PrimaryIntentDecision:
    """规则无法确定时的受控一级意图输出。

    ``tasks`` 是主意图模型对当前消息的拆解结果。它只包含一级意图和任务
    原文，不包含单股研究子意图；子意图必须在任务落地时结合会话上下文再由
    ``RouterClassifier`` 判断。保留 ``intent`` 字段是为了兼容旧版调用方。
    """

    intent: str | None
    clarification_question: str | None
    is_multi_task: bool = False
    tasks: tuple["PrimaryIntentTask", ...] = ()


@dataclass(frozen=True)
class PrimaryIntentTask:
    """主意图模型拆出的单项任务；不允许携带子意图。"""

    intent: str
    task_query: str
    entity_mentions: tuple[str, ...] = ()
    clarification_question: str | None = None


@dataclass(frozen=True)
class ConversationTask:
    """一次会话中可独立执行的一项用户任务。

    这个对象只是 LLM 对用户目标的结构化理解；股票实体校验、Skill 选择和
    Workflow 映射仍全部在后端完成。
    """

    intent: str
    task_query: str
    sub_intents: tuple[str, ...] = ()
    entity_mentions: tuple[str, ...] = ()
    clarification_question: str | None = None


@dataclass(frozen=True)
class ConversationTaskDecision:
    """多任务拆解器的受控输出。"""

    is_multi_task: bool
    tasks: tuple[ConversationTask, ...]


class RouterClassifier(Protocol):
    """仅用于已经被主意图规则判定为单股投前研究的 Query。"""

    def classify(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        recent_confirmed_security: str | None,
        session_report: dict[str, Any] | None = None,
        selected_model: str | None,
    ) -> RouterDecision: ...


class PrimaryIntentClassifier(Protocol):
    """只用于规则未命中的一级意图判断与拆解，不参与子意图或能力选择。"""

    def classify(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        recent_confirmed_security: str | None,
        session_report: dict[str, Any] | None = None,
        selected_model: str | None,
    ) -> PrimaryIntentDecision: ...


class ConversationTaskDecomposer(Protocol):
    """处理疑似多任务或一级意图模糊的 Query。

    它一次输出 ``tasks[]``，避免先拆句、再对每句分别调用模型造成额外延迟。
    """

    def classify(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        recent_confirmed_security: str | None,
        session_report: dict[str, Any] | None,
        selected_model: str | None,
    ) -> ConversationTaskDecision: ...


class KnowledgeAnswerer(Protocol):
    """知识问答的执行契约；Router 只选择它，不承担回答本身。"""

    def answer(
        self,
        query: str,
        *,
        sub_intents: list[str],
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
    ) -> str: ...


class ReportFollowUpAnswerer(Protocol):
    """已完成报告的受控问答契约。"""

    def answer(
        self,
        query: str,
        *,
        session_report: dict[str, Any],
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
    ) -> str: ...


class LLMKnowledgeAnswerer:
    """无 RAG 第一版的基础知识回答器。

    后续接入知识库时实现相同的 ``KnowledgeAnswerer`` 契约即可，不需要改变
    Intent Router、API 或前端会话协议。
    """

    def __init__(self, *, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient()

    def answer(
        self,
        query: str,
        *,
        sub_intents: list[str],
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
    ) -> str:
        messages, params = prompts.render(
            "investment.knowledge_qa",
            user_query=query,
            sub_intents=sub_intents,
            conversation_history=conversation_history[-8:],
        )
        response = self.client.call_api(
            messages,
            model=selected_model or None,
            temperature=float(params.get("temperature", 0.2)),
            max_tokens=int(params.get("max_tokens", 700)),
        ).strip()
        if not response or response.startswith(API_FAILURE_PREFIX):
            raise LLMCallError(response or "知识问答模型返回空内容")
        return response


class LLMReportFollowUpAnswerer:
    """只使用当前会话已完成报告的问答执行器。"""

    def __init__(self, *, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient()

    def answer(
        self,
        query: str,
        *,
        session_report: dict[str, Any],
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
    ) -> str:
        messages, params = prompts.render(
            "investment.report_follow_up_qa",
            user_query=query,
            session_report=_report_context_text(session_report),
            conversation_history=conversation_history[-8:],
        )
        response = self.client.call_api(
            messages,
            model=selected_model or None,
            temperature=float(params.get("temperature", 0.2)),
            max_tokens=int(params.get("max_tokens", 700)),
        ).strip()
        if not response or response.startswith(API_FAILURE_PREFIX):
            raise LLMCallError(response or "报告解读模型返回空内容")
        return response


class SecurityEntityResolver:
    """把自然语言中的标的名称或代码转换为当前数据层能调用的 A 股代码。

    P0 使用本地受控标的表，避免让模型凭空编造代码。后续接入股票基础信息
    数据源后，可替换 ``_ALIASES`` 的查询实现，Router 的契约无需变化。
    """

    _ALIASES: dict[str, SecurityEntity] = {
        "贵州茅台": SecurityEntity("贵州茅台", "600519", "贵州茅台", "SH", "600519.SH"),
        "茅台": SecurityEntity("茅台", "600519", "贵州茅台", "SH", "600519.SH"),
        "宁德时代": SecurityEntity("宁德时代", "300750", "宁德时代", "SZ", "300750.SZ"),
        "五粮液": SecurityEntity("五粮液", "000858", "五粮液", "SZ", "000858.SZ"),
        "平安银行": SecurityEntity("平安银行", "000001", "平安银行", "SZ", "000001.SZ"),
        "比亚迪": SecurityEntity("比亚迪", "002594", "比亚迪", "SZ", "002594.SZ"),
        "中国平安": SecurityEntity("中国平安", "601318", "中国平安", "SH", "601318.SH"),
        "东方财富": SecurityEntity("东方财富", "300059", "东方财富", "SZ", "300059.SZ"),
        "隆基绿能": SecurityEntity("隆基绿能", "601012", "隆基绿能", "SH", "601012.SH"),
        "紫金矿业": SecurityEntity("紫金矿业", "601899", "紫金矿业", "SH", "601899.SH"),
    }
    _BY_SYMBOL = {item.symbol: item for item in _ALIASES.values()}
    _CODE_PATTERN = re.compile(r"(?<!\d)(\d{6})(?!\d)")
    _A_SHARE_CODE_PATTERN = re.compile(r"^(?:00|30|60|68)\d{4}$")

    def resolve(self, query: str, *, inherited_symbol: str | None = None) -> SecurityEntity | None:
        matches: list[SecurityEntity] = []
        for code in self._CODE_PATTERN.findall(query):
            if item := self._BY_SYMBOL.get(code):
                matches.append(item)
            elif self.is_supported_a_share_code(code):
                matches.append(self._unknown_code(code))
        for alias, item in self._ALIASES.items():
            if alias in query:
                matches.append(item)
        if not matches and inherited_symbol:
            item = self._BY_SYMBOL.get(inherited_symbol)
            if item:
                matches.append(item)

        unique = {item.symbol: item for item in matches}
        return next(iter(unique.values())) if len(unique) == 1 else None

    @classmethod
    def is_supported_a_share_code(cls, symbol: str) -> bool:
        """P0 仅允许沪深 A 股常用 6 位代码，避免误把 B 股或其他资产送入数据源。"""
        return bool(cls._A_SHARE_CODE_PATTERN.fullmatch(symbol))

    @staticmethod
    def _unknown_code(symbol: str) -> SecurityEntity:
        exchange = "SH" if symbol.startswith(("5", "6", "9")) else "SZ"
        return SecurityEntity(symbol, symbol, symbol, exchange, f"{symbol}.{exchange}")


class CapabilityRegistry:
    """Capability 到受控 Workflow 的白名单。

    LLM 只能输出用户意图和研究维度；此注册表才决定某个 Capability 能启用
    哪些 Skill、哪些 Skill 必须执行。这样不会把底层工具选择权交给模型。
    """

    FULL_RESEARCH = WorkflowDefinition(
        key="full_stock_research",
        label="单股完整研究",
        description="核验经营、技术、事件与专用风险；资金和情绪作为辅助研究能力。",
        enabled_analysts={"technical": True, "fundamental": True, "fund_flow": True, "sentiment": True, "news": True, "risk": True},
        required_skills=("FundamentalQualitySkill", "TechnicalTimingSkill", "EventImpactSkill", "RiskVerificationSkill"),
        optional_skills=("FundFlowConfirmationSkill",),
    )
    FUNDAMENTAL = WorkflowDefinition(
        key="fundamental_quality",
        label="公司经营分析",
        description="只围绕财务质量、经营趋势、现金流与财务健康展开研究；完成后直接返回会话。",
        enabled_analysts={"technical": False, "fundamental": True, "fund_flow": False, "sentiment": False, "news": False, "risk": False},
        required_skills=("FundamentalQualitySkill",),
    )
    ENTRY_TIMING = WorkflowDefinition(
        key="entry_timing",
        label="技术趋势与关注位置",
        description="判断技术趋势与关注条件，并结合资金、近期事件和专用风险进行核验；不替代完整投资研究。",
        enabled_analysts={"technical": True, "fundamental": False, "fund_flow": True, "sentiment": True, "news": True, "risk": True},
        required_skills=("TechnicalTimingSkill", "EventImpactSkill", "RiskVerificationSkill"),
        optional_skills=("FundFlowConfirmationSkill",),
    )
    EVENT_IMPACT = WorkflowDefinition(
        key="event_impact",
        label="新闻事件影响分析",
        description="核验指定股票的新闻与公告，并解释事件对经营逻辑或交易风险的可能影响；完成后直接返回会话。",
        enabled_analysts={"technical": False, "fundamental": False, "fund_flow": False, "sentiment": False, "news": True, "risk": False},
        required_skills=("EventImpactSkill",),
    )
    MARKET_ENVIRONMENT = WorkflowDefinition(
        key="market_environment",
        label="A 股市场环境分析",
        description="分析 A 股整体涨跌家数、涨跌停、融资情绪和市场热度；不需要个股代码。",
        enabled_analysts={"technical": False, "fundamental": False, "fund_flow": False, "sentiment": True, "news": False, "risk": False},
        required_skills=("MarketContextSkill",),
    )
    STOCK_SENTIMENT = WorkflowDefinition(
        key="stock_sentiment",
        label="资金面分析",
        description="仅基于指定股票的资金流与成交资金结构，观察短期资金热度、流入流出和交易拥挤风险；不混入 A 股整体市场情绪。",
        enabled_analysts={"technical": False, "fundamental": False, "fund_flow": True, "sentiment": False, "news": False, "risk": False},
        required_skills=("FundFlowConfirmationSkill",),
    )

    @classmethod
    def resolve_research_capability(
        cls,
        sub_intents: tuple[str, ...],
        *,
        query: str = "",
    ) -> WorkflowDefinition:
        """由后端把研究子意图映射到唯一可执行 Capability。"""
        research_subs = set(sub_intents)
        if len(research_subs) > 1 or "comprehensive_research" in research_subs:
            return cls.FULL_RESEARCH
        if "company_quality" in research_subs:
            if cls._requires_risk_verification(query):
                return replace(
                    cls.FUNDAMENTAL,
                    key="fundamental_quality_with_risk",
                    label="公司经营与风险核验",
                    description="核验公司经营质量，并针对用户关注的风险进行专用风险核验。",
                    enabled_analysts={**cls.FUNDAMENTAL.enabled_analysts, "risk": True},
                    required_skills=("FundamentalQualitySkill", "RiskVerificationSkill"),
                )
            return cls.FUNDAMENTAL
        if "entry_assessment" in research_subs:
            return cls.ENTRY_TIMING
        if "event_impact" in research_subs:
            if cls._requires_risk_verification(query):
                return replace(
                    cls.EVENT_IMPACT,
                    key="event_impact_with_risk",
                    label="新闻事件与风险核验",
                    description="分析新闻或公告的影响，并核验其中的重大风险事项。",
                    enabled_analysts={**cls.EVENT_IMPACT.enabled_analysts, "risk": True},
                    required_skills=("EventImpactSkill", "RiskVerificationSkill"),
                )
            return cls.EVENT_IMPACT
        if "trading_sentiment" in research_subs:
            return cls.STOCK_SENTIMENT
        return cls.FULL_RESEARCH

    @staticmethod
    def _requires_risk_verification(query: str) -> bool:
        return any(word in query for word in ("风险", "处罚", "立案", "退市", "违约", "暴雷", "重大"))

    @staticmethod
    def _requires_price_state(query: str) -> bool:
        return any(word in query for word in ("价格", "价位", "位置", "高位", "低位", "支撑", "压力", "趋势"))

    @staticmethod
    def capabilities(workflow: WorkflowDefinition) -> list[str]:
        """返回后端实际允许调度的能力，供 API、前端和 Trace 展示。"""
        return list(dict.fromkeys((*workflow.required_skills, *workflow.optional_skills)))


class RuleBasedIntentRouter:
    """可解释规则 Router，同时作为 LLM Router 的业务降级。

    它不负责主路径的自然语言理解，但在模型调用、结构化解析或实体校验失败时
    保证用户仍可使用明确的单股研究入口。
    """

    def __init__(self, *, resolver: SecurityEntityResolver | None = None) -> None:
        self.resolver = resolver or SecurityEntityResolver()

    # P0 的数据工具只覆盖沪深 A 股。这里使用的是资产类别和典型境外标的
    # 保护规则，不把“黄金”作为泛关键词，避免将 A 股“山东黄金”等名称误伤。
    _NON_A_SHARE_ASSET_KEYWORDS = (
        "港股", "港交所", "美股", "纳斯达克", "纽交所", "nyse", "nasdaq",
        "基金", "etf", "期货", "加密货币", "比特币", "现货黄金", "黄金期货",
        "原油期货", "商品期货",
    )
    _TYPICAL_NON_A_SHARE_NAMES = ("腾讯", "阿里巴巴", "苹果", "英伟达", "特斯拉")
    _NON_A_SHARE_MESSAGE = (
        "当前研究数据仅覆盖沪深 A 股，暂不支持港股、美股、基金、商品及其他资产。"
        "请提供一只沪深 A 股的 6 位代码，例如“600519”；已收录的名称（如“贵州茅台”）也可以直接使用。"
    )
    _UNSUPPORTED_REQUEST_MESSAGE = "暂不支持该功能哦，可以试试说：分析某某股票。"

    _TASK_CONNECTORS = ("并且", "并", "同时", "另外", "顺便", "再", "以及", "还有")

    def is_multi_task_candidate(self, query: str) -> bool:
        """只判断是否值得调用一次任务拆解 LLM，不决定任务数。

        同一股票的“经营怎么样、现在能买吗”虽然有两个研究维度，却通常应合并
        为一项多标签研究任务；因此规则只在同时出现两种不同业务目标时触发。
        最终是否拆分仍由结构化 LLM 输出决定。
        """
        text = " ".join(query.split())
        if not any(token in text for token in self._TASK_CONNECTORS):
            return False

        has_knowledge = bool(re.search(r"(是什么|什么意思|怎么看|怎么理解|投资方法|价值投资|指标)", text))
        has_market = self._is_market_sentiment_question(text)
        has_portfolio = self._is_portfolio_request(text)
        explicit_entity = self.resolver.resolve(text)
        has_stock_research = self._is_stock_research_request(
            text, explicit_entity=explicit_entity, inherited_symbol=None
        )

        # “分析茅台，并告诉我股票要怎么看”这类股票研究 + 通用知识，或
        # “研究茅台，同时看看 A 股市场”这类不同对象，均交给模型拆解。
        independent_goal_count = sum((has_knowledge, has_market, has_portfolio, has_stock_research))
        return independent_goal_count >= 2

    def classify_primary_rule(self, query: str, *, inherited_symbol: str | None = None) -> str | None:
        """仅命中高确定性一级意图；模糊表达交由主意图 LLM 兜底。"""
        text = " ".join(query.split())
        if not text:
            return "clarification"
        # 资产覆盖与多标的是后端硬边界，不属于自然语言意图竞争。
        if self.is_non_a_share_request(text):
            return "unsupported"
        if self._has_multiple_stock_candidates(text):
            return "unsupported"

        explicit_entity = self.resolver.resolve(text)
        candidates: set[str] = set()
        if self._is_portfolio_request(text):
            candidates.add("portfolio_management")
        if self._is_unsupported(text) or self._is_non_investment_request(text):
            candidates.add("unsupported")
        # 通用知识与具体股票目标即使没有“并/同时”等连接词，也可能由中文
        # 逗号、分号或句号并列。此时规则不能擅自把整句压成个股研究，交给
        # 主意图规划器判断是否拆成两个一级任务。
        has_knowledge_goal = bool(re.search(r"(是什么|什么意思|怎么理解|解释|定义|区别|计算|投资方法|价值投资|指标|概念)", text))
        has_separator = bool(re.search(r"[,，;；。！？!?]", text))
        if has_knowledge_goal and has_separator and (
            self._is_stock_research_request(text, explicit_entity=explicit_entity, inherited_symbol=inherited_symbol)
            or explicit_entity is not None
        ):
            return None
        if self._is_knowledge_question(text) or (
            any(token in text for token in self._TASK_CONNECTORS)
            and bool(re.search(r"(是什么|什么意思|怎么看|怎么理解|投资方法|价值投资|指标)", text))
        ):
            candidates.add("investment_knowledge")
        has_market = self._is_market_sentiment_question(text) and (
            explicit_entity is None or any(word in text for word in ("A 股", "A股", "大盘", "整体市场"))
        )
        if has_market:
            candidates.add("market_analysis")
        has_stock = self._is_stock_research_request(
            text, explicit_entity=explicit_entity, inherited_symbol=inherited_symbol
        )
        explicit_stock_goal = bool(re.search(r"(研究|分析|公司|个股|这只股票|这个股票|基本面|经营|财报|公告|能买吗)", text))
        # 股票名称本身只是实体，不代表在“我的持仓”“A 股大盘”等明确语境中
        # 还额外存在一项投前研究任务。出现研究动作，或当前没有其他候选时，
        # 才把它视为 investment_research 候选。
        if has_stock and (not candidates or explicit_stock_goal or (has_market and explicit_entity is not None)):
            candidates.add("investment_research")
        return next(iter(candidates)) if len(candidates) == 1 else None

    def classify_primary(self, query: str, *, inherited_symbol: str | None = None) -> str:
        """兼容规则降级路径：无法确定时维持原有的不支持结果。"""
        return self.classify_primary_rule(query, inherited_symbol=inherited_symbol) or "unsupported"

    def route(self, query: str, *, inherited_symbol: str | None = None) -> RouteResult:
        text = " ".join(query.split())
        lowered = text.lower()
        if not text:
            return RouteResult("clarification", "unknown", "unknown", "请告诉我你想研究哪只股票，或输入一个投资相关问题。", missing_information=["用户问题"])

        primary_intent = self.classify_primary(text, inherited_symbol=inherited_symbol)
        if primary_intent == "portfolio_management":
            return RouteResult(
                "redirect", "portfolio_management", "portfolio_review",
                "这属于持仓复盘。请进入“持仓分析”添加具体标的、成本和仓位后再创建持续跟踪任务。",
                missing_information=["具体持仓标的", "买入成本", "仓位或数量"],
                reason="当前产品将持仓管理作为独立模块，避免在对话中基于不完整持仓信息给出结论。",
            )

        if self.is_non_a_share_request(text):
            return RouteResult(
                "unsupported", "unsupported", "unsupported_asset",
                self._NON_A_SHARE_MESSAGE,
                reason="当前行情与研究数据源只接入沪深 A 股，不能为其他资产创建研究任务。",
            )

        if primary_intent == "unsupported":
            return RouteResult(
                "unsupported", "unsupported", "unsupported_request",
                self._UNSUPPORTED_REQUEST_MESSAGE,
                reason="该请求需要股票池、比较口径或行业数据能力，当前尚未完成可信 Workflow。",
            )

        if primary_intent == "investment_knowledge":
            return RouteResult(
                "answer", "investment_knowledge", "basic_explanation",
                self._knowledge_answer(text),
                reason="当前使用基础知识解释；接入官方资料知识库后再提供带来源引用的回答。",
            )

        # “A股/大盘/市场情绪”是市场级问题，不应因为上一轮谈过某只股票
        # 就被 inherited_symbol 强行改成个股情绪。只有当前问题显式提到
        # 只有当前问题显式提到股票名称或代码时，才进入个股资金面分析。
        explicit_entity = self.resolver.resolve(text)
        if primary_intent == "market_analysis":
            workflow = CapabilityRegistry.MARKET_ENVIRONMENT
            return RouteResult(
                "task_created", "market_analysis", "market_environment",
                "已识别为“A 股市场环境分析”，将分析市场整体情绪，不需要股票代码。",
                entity=self.market_entity(),
                workflow=workflow,
                reason="市场级问题直接进入 A 股市场环境 Workflow，不执行个股实体校验。",
                sub_intents=[],
                requested_capabilities=CapabilityRegistry.capabilities(workflow),
            )

        entity = explicit_entity or self.resolver.resolve(text, inherited_symbol=inherited_symbol)
        if entity is None:
            return RouteResult(
                "clarification", "investment_research", "security_resolution",
                "我需要先确认具体股票。请提供 A 股代码，或输入当前支持股票的完整名称，例如“贵州茅台”或“600519”。",
                missing_information=["具体股票名称或代码"],
                reason="未能唯一解析可调用的股票标的。",
            )

        if self._is_stock_sentiment_question(text):
            workflow = CapabilityRegistry.STOCK_SENTIMENT
            sub_intent = "trading_sentiment"
        elif self._is_technical_timing_question(lowered):
            workflow = CapabilityRegistry.ENTRY_TIMING
            sub_intent = "entry_assessment"
        elif self._is_event_question(lowered):
            workflow = CapabilityRegistry.EVENT_IMPACT
            sub_intent = "event_impact"
        elif self._is_fundamental_question(lowered):
            workflow = CapabilityRegistry.FUNDAMENTAL
            sub_intent = "company_quality"
        else:
            workflow = CapabilityRegistry.FULL_RESEARCH
            sub_intent = "comprehensive_research"

        return RouteResult(
            "task_created", "investment_research", sub_intent,
            f"已识别为“{workflow.label}”，将以 {entity.name}（{entity.symbol}）发起研究任务。",
            entity=entity,
            workflow=workflow,
            reason="根据用户问题重点选择受控 Workflow；具体 Skill 由后端白名单调度。",
            sub_intents=[sub_intent],
            requested_capabilities=CapabilityRegistry.capabilities(workflow),
        )

    @staticmethod
    def _is_portfolio_request(text: str) -> bool:
        return any(word in text for word in ("我持有", "持有", "我买了", "买了", "持仓", "成本", "仓位", "套牢", "继续持有", "要不要卖"))

    @staticmethod
    def _is_unsupported(text: str) -> bool:
        return any(word in text for word in (
            "荐股", "选股", "选几只", "推荐几只", "推荐股票", "低价又有潜力", "哪个更好", "哪个好",
            "行业还有机会", "行业研究", "股票比较", "多股比较",
        ))

    def _has_multiple_stock_candidates(self, text: str) -> bool:
        codes = set(SecurityEntityResolver._CODE_PATTERN.findall(text))
        if len(codes) > 1:
            return True
        names = {entity.symbol for alias, entity in self.resolver._ALIASES.items() if alias in text}
        return len(names) > 1

    def _has_mixed_primary_goals(self, text: str, *, inherited_symbol: str | None = None) -> bool:
        if not any(token in text for token in self._TASK_CONNECTORS):
            return False
        has_knowledge = bool(re.search(r"(是什么|什么意思|怎么看|怎么理解|投资方法|价值投资|指标)", text))
        has_market = self._is_market_sentiment_question(text)
        has_portfolio = self._is_portfolio_request(text)
        explicit_entity = self.resolver.resolve(text)
        has_stock = self._is_stock_research_request(
            text, explicit_entity=explicit_entity, inherited_symbol=inherited_symbol
        )
        return sum((has_knowledge, has_market, has_portfolio, has_stock)) >= 2

    @staticmethod
    def _is_non_investment_request(text: str) -> bool:
        return any(word in text for word in ("天气", "热搜", "订机票", "写代码", "写作文", "讲笑话"))

    @classmethod
    def is_non_a_share_request(cls, text: str) -> bool:
        """识别 P0 数据源无法可靠覆盖的资产，供 LLM 与规则路由共用。"""
        lowered = text.lower()
        if any(word in lowered for word in cls._NON_A_SHARE_ASSET_KEYWORDS):
            return True
        if any(name in text for name in cls._TYPICAL_NON_A_SHARE_NAMES):
            return True
        # “黄金”单独出现时通常指商品价格；“山东黄金”“黄金股”等 A 股语境不拦截。
        if re.fullmatch(r"黄金(?:现在|最近|价格|走势)*(?:怎么样|如何|如何了)?[？?！!。]*", "".join(text.split())):
            return True
        codes = SecurityEntityResolver._CODE_PATTERN.findall(text)
        return bool(codes) and any(not SecurityEntityResolver.is_supported_a_share_code(code) for code in codes)

    @staticmethod
    def _is_knowledge_question(text: str) -> bool:
        basic_term_question = bool(re.search(r"(什么是市净率|如何理解毛利率|什么叫估值)", text))
        return (basic_term_question or bool(re.search(r"(是什么|什么意思|怎么看|怎么理解|解释一下|投资方法|价值投资)", text))) and not bool(re.search(r"(这只|这个股|茅台|能买吗|研究|分析|公告|新闻|事件|公司)", text))

    @staticmethod
    def _is_market_sentiment_question(text: str) -> bool:
        compact = "".join(text.split())
        return (
            any(word in compact for word in ("市场情绪", "市场热度", "大盘行情", "a股行情", "A股行情"))
            or bool(re.search(r"^(最近|当前|现在)?行情(?:怎么样|如何|如何了)?[？?！!。]*$", compact))
            or bool(re.search(r"市场.{0,3}情绪", compact))
        )

    @staticmethod
    def _is_stock_sentiment_question(text: str) -> bool:
        return any(word in text for word in ("交易情绪", "市场情绪", "市场热度", "资金情绪", "资金面", "资金流", "换手"))

    @staticmethod
    def market_entity() -> SecurityEntity:
        """市场级任务的主题标识，仅用于任务持久化和 Trace，不是股票代码。"""
        return SecurityEntity(
            mention="A 股市场", symbol="CN_A_SHARE_MARKET", name="A 股市场",
            exchange="CN", canonical_id="CN.A_SHARE.MARKET", asset_type="market",
        )

    @staticmethod
    def _is_technical_timing_question(text: str) -> bool:
        return any(word in text for word in ("技术上", "买入时机", "介入时机", "适合介入", "什么价位", "关键价位", "关注位置", "关注的位置", "跌到", "值得关注", "趋势怎么样", "能买吗"))

    @staticmethod
    def _is_fundamental_question(text: str) -> bool:
        return any(word in text for word in ("基本面", "经营", "生意质量", "财务健康", "业绩", "财报", "盈利", "现金流", "公司怎么样", "PE", "pe", "市盈率"))

    @staticmethod
    def _is_event_question(text: str) -> bool:
        return any(word in text for word in ("公告", "新闻", "事件", "处罚", "减持", "解禁", "影响"))

    @staticmethod
    def _is_stock_research_request(
        text: str,
        *,
        explicit_entity: SecurityEntity | None,
        inherited_symbol: str | None,
    ) -> bool:
        if explicit_entity is not None:
            return True
        if inherited_symbol and bool(re.search(r"(它|这只|这个股|公司|基本面|技术|趋势|价位|公告|新闻|情绪|经营|能买吗)", text)):
            return True
        return bool(re.search(
            r"(公司.{0,6}(怎么样|如何)|股票.{0,6}(怎么样|能买吗|值得)|"
            r"(研究|分析).{0,10}(公司|股票|个股)|这只股票|这个股票)",
            text,
        ))

    @staticmethod
    def _knowledge_answer(text: str) -> str:
        if "pe" in text.lower() or "市盈率" in text:
            return "PE（市盈率）可以粗略理解为市场愿意为公司每 1 元盈利支付多少价格。它不能单独判断贵或便宜，还要结合盈利增长、行业和历史区间。"
        if "roe" in text.lower():
            return "ROE 是净资产收益率，反映公司使用股东投入资本创造利润的效率。判断时更应看连续趋势和盈利来源，而不是只看单个季度。"
        if "macd" in text.lower():
            return "MACD 是观察价格动能变化的技术指标，适合辅助判断趋势是否改善，不能单独作为买入或卖出依据。"
        if "投资方法" in text or "价值投资" in text:
            return "常见方法包括关注公司经营质量的长期研究、围绕价格趋势的技术分析，以及分散配置与风险控制。当前系统可帮助你学习这些基础方法，或针对一只具体股票发起投前研究。"
        return "当前可以解释基础投资概念和系统研究方法；涉及个股结论时，请直接说“帮我研究某只股票”。"


class LLMStockResearchClassifier:
    """只识别单股投前研究的子意图与原始标的，不判断主意图。"""

    _RESEARCH_MODES = {"comprehensive", "targeted"}
    _SUB_INTENTS = {
        "comprehensive_research", "company_quality", "entry_assessment",
        "event_impact", "trading_sentiment",
    }

    _SCHEMA: dict[str, Any] = {
        "name": "stock_research_subintent_route",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "research_mode": {"type": "string", "enum": sorted(_RESEARCH_MODES)},
                "sub_intents": {
                    "type": "array", "items": {"type": "string", "enum": sorted(_SUB_INTENTS)},
                    "minItems": 1,
                },
                "entity_mentions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "raw_name": {"type": "string"},
                            "entity_type": {"type": "string", "enum": ["company_or_stock", "code", "unknown"]},
                        },
                        "required": ["raw_name", "entity_type"],
                        "additionalProperties": False,
                    },
                },
                "clarification_question": {"type": ["string", "null"]},
            },
            "required": [
                "research_mode", "sub_intents", "entity_mentions", "clarification_question",
            ],
            "additionalProperties": False,
        },
    }

    def __init__(self, *, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient()

    def classify(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        recent_confirmed_security: str | None,
        session_report: dict[str, Any] | None = None,
        selected_model: str | None,
    ) -> RouterDecision:
        messages, params = prompts.render(
            "investment.stock_research_router",
            user_query=query,
            conversation_history=conversation_history[-8:],
            recent_confirmed_security=recent_confirmed_security or "无",
            session_report=_report_context_text(session_report),
        )
        body = self.client.call_structured_json(
            messages,
            json_schema=self._SCHEMA,
            model=selected_model or None,
            temperature=float(params.get("temperature", 0)),
            max_tokens=int(params.get("max_tokens", 500)),
        )
        return self._normalise(body)

    @classmethod
    def _normalise(cls, body: dict[str, Any]) -> RouterDecision:
        research_mode = cls._required_enum(body.get("research_mode"), cls._RESEARCH_MODES, "research_mode")
        sub_intents = cls._unique_allowed(body.get("sub_intents"), cls._SUB_INTENTS, "sub_intents")
        if not sub_intents:
            raise ValueError("sub_intents 至少包含一个单股研究子意图")
        mentions = cls._entity_mentions(body.get("entity_mentions"))
        clarification_question = body.get("clarification_question")
        if clarification_question is not None and not isinstance(clarification_question, str):
            raise ValueError("clarification_question 必须是字符串或 null")
        if "comprehensive_research" in sub_intents:
            sub_intents = ("comprehensive_research",)
            research_mode = "comprehensive"
        elif len(sub_intents) > 1:
            research_mode = "targeted"
        return RouterDecision(research_mode, sub_intents, mentions, clarification_question)

    @staticmethod
    def _required_enum(value: Any, allowed: set[str], field_name: str) -> str:
        if not isinstance(value, str) or value not in allowed:
            raise ValueError(f"{field_name} 不在允许范围内")
        return value

    @staticmethod
    def _unique_allowed(value: Any, allowed: set[str], field_name: str) -> tuple[str, ...]:
        if not isinstance(value, list):
            raise ValueError(f"{field_name} 必须是数组")
        result: list[str] = []
        for item in value:
            if not isinstance(item, str) or item not in allowed:
                raise ValueError(f"{field_name} 包含不允许的值")
            if item not in result:
                result.append(item)
        return tuple(result)

    @staticmethod
    def _entity_mentions(value: Any) -> tuple[str, ...]:
        if not isinstance(value, list):
            raise ValueError("entity_mentions 必须是数组")
        result: list[str] = []
        for item in value:
            if not isinstance(item, dict):
                raise ValueError("entity_mentions 必须包含对象")
            raw_name = item.get("raw_name")
            if not isinstance(raw_name, str) or not raw_name.strip():
                raise ValueError("entity_mentions.raw_name 必须是非空字符串")
            if raw_name.strip() not in result:
                result.append(raw_name.strip())
        return tuple(result)


class LLMPrimaryIntentClassifier:
    """规则不能确认时的一级意图 LLM 兜底。

    该模型同时判断单任务/多任务并拆解任务，但只判断一级意图。单股研究的
    ``sub_intents`` 始终留给后续子意图模型，避免丢失多轮语义上下文。
    """

    _INTENTS = {
        "portfolio_management", "unsupported", "market_analysis",
        "investment_knowledge", "investment_research", "report_follow_up", "clarification",
    }
    _SCHEMA: dict[str, Any] = {
        "name": "investment_primary_intent_route",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "is_multi_task": {"type": "boolean"},
                "tasks": {
                    "type": "array", "minItems": 1, "maxItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "intent": {"type": "string", "enum": sorted(_INTENTS)},
                            "task_query": {"type": "string", "minLength": 1, "maxLength": 500},
                            "entity_mentions": {
                                "type": "array", "items": {
                                    "type": "object",
                                    "properties": {
                                        "raw_name": {"type": "string", "minLength": 1},
                                        "entity_type": {"type": "string", "enum": ["company_or_stock", "code", "unknown"]},
                                    },
                                    "required": ["raw_name", "entity_type"],
                                    "additionalProperties": False,
                                },
                            },
                            "clarification_question": {"type": ["string", "null"]},
                        },
                        "required": ["intent", "task_query", "entity_mentions", "clarification_question"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["is_multi_task", "tasks"],
            "additionalProperties": False,
        },
    }

    def __init__(self, *, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient()

    def classify(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        recent_confirmed_security: str | None,
        session_report: dict[str, Any] | None = None,
        selected_model: str | None,
    ) -> PrimaryIntentDecision:
        messages, params = prompts.render(
            "investment.primary_intent_router",
            user_query=query,
            conversation_history=conversation_history[-8:],
            recent_confirmed_security=recent_confirmed_security or "无",
            session_report=_report_context_text(session_report),
        )
        body = self.client.call_structured_json(
            messages,
            json_schema=self._SCHEMA,
            model=selected_model or None,
            temperature=float(params.get("temperature", 0)),
            max_tokens=int(params.get("max_tokens", 120)),
        )
        return self._normalise(body)

    @classmethod
    def _normalise(cls, body: dict[str, Any]) -> PrimaryIntentDecision:
        # 兼容旧版离线 stub/缓存输出，线上 Schema 已经只接受 tasks。
        if "tasks" not in body and "intent" in body:
            intent = body.get("intent")
            if not isinstance(intent, str) or intent not in cls._INTENTS:
                raise ValueError("intent 不在允许范围内")
            question = body.get("clarification_question")
            if question is not None and (not isinstance(question, str) or not question.strip()):
                raise ValueError("clarification_question 必须是非空字符串或 null")
            if intent == "clarification" and question is None:
                question = "你想了解投资知识、A 股整体市场，还是研究一只具体股票？"
            return PrimaryIntentDecision(intent, question.strip() if isinstance(question, str) else None)

        if not isinstance(body.get("is_multi_task"), bool):
            raise ValueError("is_multi_task 必须是布尔值")
        raw_tasks = body.get("tasks")
        if not isinstance(raw_tasks, list) or not 1 <= len(raw_tasks) <= 3:
            raise ValueError("tasks 必须是 1 至 3 项的数组")
        tasks: list[PrimaryIntentTask] = []
        signatures: set[tuple[str, str, tuple[str, ...]]] = set()
        for raw in raw_tasks:
            if not isinstance(raw, dict):
                raise ValueError("tasks 必须包含对象")
            if "sub_intents" in raw:
                raise ValueError("主意图任务不得携带 sub_intents；请交由单股子意图模型判断")
            intent = raw.get("intent")
            task_query = raw.get("task_query")
            if not isinstance(intent, str) or intent not in cls._INTENTS:
                raise ValueError("task intent 不在允许范围内")
            if not isinstance(task_query, str) or not task_query.strip() or len(task_query.strip()) > 500:
                raise ValueError("task_query 必须是 1 至 500 字符的字符串")
            mentions = LLMStockResearchClassifier._entity_mentions(raw.get("entity_mentions"))
            question = raw.get("clarification_question")
            if question is not None and (not isinstance(question, str) or not question.strip()):
                raise ValueError("clarification_question 必须是非空字符串或 null")
            signature = (intent, task_query.strip(), mentions)
            if signature in signatures:
                continue
            signatures.add(signature)
            tasks.append(PrimaryIntentTask(
                intent=intent,
                task_query=task_query.strip(),
                entity_mentions=mentions,
                clarification_question=question.strip() if isinstance(question, str) else None,
            ))
        if not tasks:
            raise ValueError("tasks 不能全部重复")
        if len(tasks) == 1 and tasks[0].intent == "clarification" and tasks[0].clarification_question is None:
            tasks[0] = replace(tasks[0], clarification_question="你想了解投资知识、A 股整体市场，还是研究一只具体股票？")
        return PrimaryIntentDecision(
            tasks[0].intent if len(tasks) == 1 else None,
            tasks[0].clarification_question if len(tasks) == 1 else None,
            is_multi_task=len(tasks) > 1,
            tasks=tuple(tasks),
        )


class LLMConversationTaskDecomposer:
    """旧版会话拆解器，仅用于兼容注入该接口的调用方。

    新的线上路径使用 ``LLMPrimaryIntentClassifier`` 拆解一级任务，并让单股
    任务独立调用 ``LLMStockResearchClassifier``。此实现不再由 API 默认配置。
    """

    _INTENTS = {*LLMPrimaryIntentClassifier._INTENTS, "report_follow_up"}
    _STOCK_SUB_INTENTS = LLMStockResearchClassifier._SUB_INTENTS
    _SCHEMA: dict[str, Any] = {
        "name": "investment_conversation_task_decomposition",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "is_multi_task": {"type": "boolean"},
                "tasks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "intent": {"type": "string", "enum": sorted(_INTENTS)},
                            "task_query": {"type": "string"},
                            "sub_intents": {
                                "type": "array",
                                "items": {"type": "string", "enum": sorted(_STOCK_SUB_INTENTS)},
                            },
                            "entity_mentions": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "raw_name": {"type": "string"},
                                        "entity_type": {"type": "string", "enum": ["company_or_stock", "code", "unknown"]},
                                    },
                                    "required": ["raw_name", "entity_type"],
                                    "additionalProperties": False,
                                },
                            },
                            "clarification_question": {"type": ["string", "null"]},
                        },
                        "required": [
                            "intent", "task_query", "sub_intents", "entity_mentions", "clarification_question",
                        ],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["is_multi_task", "tasks"],
            "additionalProperties": False,
        },
    }

    def __init__(self, *, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient()

    def classify(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        recent_confirmed_security: str | None,
        session_report: dict[str, Any] | None = None,
        selected_model: str | None = None,
    ) -> ConversationTaskDecision:
        messages, params = prompts.render(
            "investment.conversation_task_router",
            user_query=query,
            conversation_history=conversation_history[-8:],
            recent_confirmed_security=recent_confirmed_security or "无",
            session_report=_report_context_text(session_report),
        )
        body = self.client.call_structured_json(
            messages,
            json_schema=self._SCHEMA,
            model=selected_model or None,
            temperature=float(params.get("temperature", 0)),
            max_tokens=int(params.get("max_tokens", 500)),
        )
        return self._normalise(body)

    @classmethod
    def _normalise(cls, body: dict[str, Any]) -> ConversationTaskDecision:
        raw_tasks = body.get("tasks")
        if not isinstance(raw_tasks, list) or not 1 <= len(raw_tasks) <= 3:
            raise ValueError("tasks 必须是 1 至 3 项的数组")
        if not isinstance(body.get("is_multi_task"), bool):
            raise ValueError("is_multi_task 必须是布尔值")

        tasks: list[ConversationTask] = []
        signatures: set[tuple[str, str, tuple[str, ...], tuple[str, ...]]] = set()
        for raw in raw_tasks:
            if not isinstance(raw, dict):
                raise ValueError("tasks 必须包含对象")
            intent = raw.get("intent")
            if not isinstance(intent, str) or intent not in cls._INTENTS:
                raise ValueError("task intent 不在允许范围内")
            task_query = raw.get("task_query")
            if not isinstance(task_query, str) or not task_query.strip() or len(task_query.strip()) > 500:
                raise ValueError("task_query 必须是 1 至 500 字符的字符串")
            sub_intents = LLMStockResearchClassifier._unique_allowed(
                raw.get("sub_intents"), cls._STOCK_SUB_INTENTS, "sub_intents"
            )
            mentions = LLMStockResearchClassifier._entity_mentions(raw.get("entity_mentions"))
            question = raw.get("clarification_question")
            if question is not None and (not isinstance(question, str) or not question.strip()):
                raise ValueError("clarification_question 必须是非空字符串或 null")

            if intent == "investment_research":
                if not sub_intents:
                    raise ValueError("单股投前研究必须至少包含一个子意图")
                if "comprehensive_research" in sub_intents:
                    sub_intents = ("comprehensive_research",)
            elif sub_intents:
                raise ValueError("非单股投前研究不能携带单股子意图")

            signature = (intent, task_query.strip(), sub_intents, mentions)
            if signature in signatures:
                continue
            signatures.add(signature)
            tasks.append(ConversationTask(
                intent=intent,
                task_query=task_query.strip(),
                sub_intents=sub_intents,
                entity_mentions=mentions,
                clarification_question=question.strip() if isinstance(question, str) else None,
            ))
        if not tasks:
            raise ValueError("tasks 不能全部重复")
        # 后端按真实任务数量决定是否多任务，避免模型字段与数组内容不一致。
        return ConversationTaskDecision(is_multi_task=len(tasks) > 1, tasks=tuple(tasks))


# 兼容外部引用：一级分类器仍只做主意图理解，不产生 Workflow。
LLMIntentClassifier = LLMPrimaryIntentClassifier


class IntentRouter:
    """规则可唯一判断时直达，否则由主意图模型拆解，再受控路由。"""

    def __init__(
        self,
        *,
        resolver: SecurityEntityResolver | None = None,
        classifier: RouterClassifier | None = None,
        primary_classifier: PrimaryIntentClassifier | None = None,
        task_decomposer: ConversationTaskDecomposer | None = None,
        knowledge_answerer: KnowledgeAnswerer | None = None,
        report_follow_up_answerer: ReportFollowUpAnswerer | None = None,
    ) -> None:
        self.resolver = resolver or SecurityEntityResolver()
        self.classifier = classifier
        self.primary_classifier = primary_classifier
        self.task_decomposer = task_decomposer
        self.knowledge_answerer = knowledge_answerer
        self.report_follow_up_answerer = report_follow_up_answerer
        self.fallback = RuleBasedIntentRouter(resolver=self.resolver)

    def route_many(
        self,
        query: str,
        *,
        inherited_symbol: str | None = None,
        conversation_history: list[dict[str, str]] | None = None,
        session_report: dict[str, Any] | None = None,
        selected_model: str | None = None,
    ) -> list[RouteResult]:
        """返回一次会话中所有可独立执行的受控任务。

        规则能唯一确认主意图时沿用 ``route`` 路径。规则无法判断时，主意图
        模型统一决定单/多任务并输出一级任务；其中每个单股研究任务随后独立
        调用子意图模型，且子意图模型始终获得最近会话上下文。
        """
        text = " ".join(query.split())
        if not text:
            return [self.route(text, inherited_symbol=inherited_symbol, conversation_history=conversation_history, selected_model=selected_model)]

        # 资产范围和多标的拒绝属于后端硬边界，不能交给模型自行放宽。
        if self.fallback.is_non_a_share_request(text) or self.fallback._has_multiple_stock_candidates(text):
            return [self.fallback.route(text, inherited_symbol=inherited_symbol)]

        # 有当前会话报告时，主意图必须结合报告语义判断“追问还是新研究”。
        # 后端只提供报告是否存在的上下文，不根据用户关键词预先做语义裁决。
        # 规则只在能唯一确认单一主意图时直达。其余情况（包括疑似多任务和
        # 当前报告语境下的追问）统一交给主意图模型；模型负责判断单/多任务，
        # 但不负责任何单股子意图。
        # 统一主意图规划器负责判断 single/multi 以及一级意图。规则能唯一确认
        # 的高确定性单任务仍直接路由；规则无法确认时才交给规划器，避免把
        # “PE是什么，茅台股票怎么样”这类并列目标误判成单股研究。
        rule_intent = self.fallback.classify_primary_rule(text, inherited_symbol=inherited_symbol)
        # 非投资请求、资产范围越界和明确不支持的功能都是后端硬规则，
        # 即使会话里有历史报告，也不能为了“结合上下文”再调用主意图 LLM。
        # 否则像“查天气”会无谓等待一次模型请求。
        hard_rule_intents = {"unsupported", "market_analysis", "portfolio_management", "investment_knowledge"}
        should_decompose = rule_intent is None or (bool(session_report) and rule_intent not in hard_rule_intents)
        if not should_decompose:
            return [self.route(text, inherited_symbol=inherited_symbol, conversation_history=conversation_history, selected_model=selected_model)]

        # 新路径：主意图模型同时做单/多任务判断和一级意图匹配。
        if self.primary_classifier is not None:
            try:
                primary_decision = self.primary_classifier.classify(
                    text,
                    conversation_history=conversation_history or [],
                    recent_confirmed_security=inherited_symbol,
                    session_report=session_report,
                    selected_model=selected_model,
                )
                if primary_decision.tasks:
                    return [self._route_primary_task(
                        item,
                        inherited_symbol=inherited_symbol,
                        conversation_history=conversation_history or [],
                        session_report=session_report,
                        selected_model=selected_model,
                        router_mode="primary_llm_decomposition",
                    ) for item in primary_decision.tasks]
                if primary_decision.intent:
                    # 兼容旧版 PrimaryIntentClassifier，仅返回一个 intent。
                    if primary_decision.intent == "investment_research":
                        return [self._route_stock_query(
                            text,
                            inherited_symbol=inherited_symbol,
                            conversation_history=conversation_history or [],
                            session_report=session_report,
                            selected_model=selected_model,
                            router_mode="primary_llm_fallback+llm_subintent",
                        )]
                    return [self._route_primary_intent(
                        primary_decision.intent,
                        query=text,
                        inherited_symbol=inherited_symbol,
                        conversation_history=conversation_history or [],
                        selected_model=selected_model,
                        router_mode="primary_llm_fallback",
                    )]
            except (LLMCallError, ValueError, KeyError, json.JSONDecodeError) as exc:
                logger.warning("主意图模型失败，准备使用兼容拆解器或请求澄清：%s", str(exc)[:300])

        # 兼容旧版 task_decomposer；新线上配置不再依赖它。
        if self.task_decomposer is None:
            return [self._clarification_result(
                "我还不能确定你的目标。请说明是想了解投资知识、A 股整体市场，还是研究一只具体股票。",
                router_mode="primary_llm_clarification",
                reason="规则未能唯一判断主意图，且主意图模型不可用或未配置。",
            )]

        try:
            decision = self.task_decomposer.classify(
                text,
                conversation_history=conversation_history or [],
                recent_confirmed_security=inherited_symbol,
                session_report=session_report,
                selected_model=selected_model,
            )
        except (LLMCallError, ValueError, KeyError, json.JSONDecodeError) as exc:
            logger.warning("会话任务拆解失败，已请求用户澄清：%s", str(exc)[:300])
            return [self._clarification_result(
                "这句话可能包含多个目标。请分别说明你想研究的股票问题和想了解的投资知识。",
                router_mode="conversation_decomposition_clarification",
                reason="疑似多任务或主意图模糊，但任务拆解模型不可用或输出不合法。",
            )]

        results = [self._route_conversation_task(
            item,
            inherited_symbol=inherited_symbol,
            conversation_history=conversation_history or [],
            session_report=session_report,
            selected_model=selected_model,
            router_mode="conversation_llm_decomposition",
        ) for item in decision.tasks]
        return results

    def _route_primary_task(
        self,
        task: PrimaryIntentTask,
        *,
        inherited_symbol: str | None,
        conversation_history: list[dict[str, str]],
        session_report: dict[str, Any] | None,
        selected_model: str | None,
        router_mode: str,
    ) -> RouteResult:
        """落地主意图模型产出的一级任务；个股研究随后调用子意图模型。"""
        if task.intent == "clarification":
            return self._clarification_result(
                task.clarification_question or "请补充你希望完成的投资研究目标。",
                router_mode=router_mode,
                reason="主意图模型判断仍缺少可执行目标。",
            )
        if task.intent == "investment_research":
            return self._route_stock_query(
                task.task_query,
                inherited_symbol=inherited_symbol,
                conversation_history=conversation_history,
                session_report=session_report,
                selected_model=selected_model,
                primary_mentions=task.entity_mentions,
                router_mode=f"{router_mode}+subintent_llm",
            )
        if task.intent == "report_follow_up":
            if not session_report:
                return self._clarification_result(
                    "当前会话还没有可供追问的已完成研究报告。请先发起一项股票研究，或说明你想重新研究哪只股票。",
                    router_mode=router_mode,
                    reason="模型识别为报告追问，但当前会话未找到已完成报告。",
                )
            return self._report_follow_up_result(
                task.task_query,
                session_report=session_report,
                conversation_history=conversation_history,
                selected_model=selected_model,
                router_mode=router_mode,
            )
        return self._route_primary_intent(
            task.intent,
            query=task.task_query,
            inherited_symbol=inherited_symbol,
            conversation_history=conversation_history,
            selected_model=selected_model,
            router_mode=router_mode,
        )

    def _route_stock_query(
        self,
        query: str,
        *,
        inherited_symbol: str | None,
        conversation_history: list[dict[str, str]],
        session_report: dict[str, Any] | None = None,
        selected_model: str | None,
        primary_mentions: tuple[str, ...] = (),
        router_mode: str,
    ) -> RouteResult:
        if self.classifier is None:
            result = self.fallback.route(query, inherited_symbol=inherited_symbol)
            result.router_mode = self._subintent_fallback_mode(router_mode, failed=False)
            return result
        try:
            decision = self.classifier.classify(
                query,
                conversation_history=conversation_history,
                recent_confirmed_security=inherited_symbol,
                session_report=session_report,
                selected_model=selected_model,
            )
            if primary_mentions and not decision.entity_mentions:
                decision = replace(decision, entity_mentions=primary_mentions)
            return self._to_stock_route_result(
                decision,
                query=query,
                inherited_symbol=inherited_symbol,
                router_mode=router_mode,
            )
        except (LLMCallError, ValueError, KeyError, json.JSONDecodeError) as exc:
            logger.warning("单股子意图模型失败，已降级为规则识别：%s", str(exc)[:300])
            result = self.fallback.route(query, inherited_symbol=inherited_symbol)
            result.reason = f"主意图已确认；子意图模型不可用或输出不合法，已使用规则降级。原始依据：{result.reason}"
            result.router_mode = self._subintent_fallback_mode(router_mode, failed=True)
            return result

    @staticmethod
    def _subintent_fallback_mode(router_mode: str, *, failed: bool) -> str:
        suffix = "subintent_rule_fallback" if failed else "subintent_rule"
        for llm_suffix in ("+llm_subintent", "+subintent_llm"):
            if router_mode.endswith(llm_suffix):
                return f"{router_mode[:-len(llm_suffix)]}+{suffix}"
        return f"{router_mode}+{suffix}"

    def route(
        self,
        query: str,
        *,
        inherited_symbol: str | None = None,
        conversation_history: list[dict[str, str]] | None = None,
        session_report: dict[str, Any] | None = None,
        selected_model: str | None = None,
    ) -> RouteResult:
        text = " ".join(query.split())
        if not text:
            return self.fallback.route(text, inherited_symbol=inherited_symbol)

        # 第一层先使用高确定性规则；规则无法确认时仅调用一级意图 LLM。
        # 无论哪条路径，只有单股投前研究才进入第二层子意图模型。
        primary_intent = self.fallback.classify_primary_rule(text, inherited_symbol=inherited_symbol)
        primary_mode = "primary_rule"
        clarification_question: str | None = None
        if primary_intent is None:
            if self.primary_classifier is None:
                if re.search(r"(值得研究|有没有.*研究|研究一下)", text):
                    return RouteResult(
                        "clarification", "investment_research", "security_resolution",
                        "请提供具体的沪深 A 股名称或 6 位代码，我再为你创建研究任务。",
                        missing_information=["具体股票名称或代码"],
                        reason="已识别为个股研究目标，但当前缺少可唯一解析的标的。",
                        router_mode="primary_rule_clarification",
                    )
                return self._clarification_result(
                    "我还不能确定你的目标。请说明是想了解投资知识、A 股整体市场，还是研究一只具体股票。",
                    router_mode="primary_rule_clarification",
                )
            try:
                primary_decision = self.primary_classifier.classify(
                    text,
                    conversation_history=conversation_history or [],
                    recent_confirmed_security=inherited_symbol,
                    session_report=session_report,
                    selected_model=selected_model,
                )
                # 新版主意图模型始终返回 tasks[]。route() 是单结果兼容入口，
                # 因此单任务时按完整任务对象落地；多任务请求应由 route_many()
                # 承接，不能把 intent=None 继续传给旧的单意图分支。
                if primary_decision.tasks:
                    if len(primary_decision.tasks) > 1:
                        return self._clarification_result(
                            "当前问题包含多个独立目标，请使用支持多任务的研究入口，或一次说明你希望优先处理的目标。",
                            router_mode="primary_llm_multi_task_requires_route_many",
                            reason="单结果 route() 收到多任务主意图规划，避免静默丢弃后续任务。",
                        )
                    return self._route_primary_task(
                        primary_decision.tasks[0],
                        inherited_symbol=inherited_symbol,
                        conversation_history=conversation_history or [],
                        session_report=session_report,
                        selected_model=selected_model,
                        router_mode="primary_llm_decomposition+subintent_llm",
                    )
                primary_intent = primary_decision.intent
                clarification_question = primary_decision.clarification_question
                primary_mode = "primary_llm_fallback"
            except (LLMCallError, ValueError, KeyError, json.JSONDecodeError) as exc:
                logger.warning("主意图模型失败，已请求用户澄清：%s", str(exc)[:300])
                return self._clarification_result(
                    "我还不能确定你的目标。请说明是想了解投资知识、A 股整体市场，还是研究一只具体股票。",
                    router_mode="primary_llm_clarification",
                    reason="高确定性规则未命中，且主意图模型不可用或输出不合法。",
                )

        if primary_intent == "clarification":
            return self._clarification_result(
                clarification_question or "你想了解投资知识、A 股整体市场，还是研究一只具体股票？",
                router_mode=primary_mode,
                reason="规则与主意图模型均无法唯一确定用户目标。",
            )
        if primary_intent != "investment_research":
            return self._route_primary_intent(
                primary_intent,
                query=text,
                inherited_symbol=inherited_symbol,
                conversation_history=conversation_history or [],
                selected_model=selected_model,
                router_mode=primary_mode,
            )
        return self._route_stock_query(
            text,
            inherited_symbol=inherited_symbol,
            conversation_history=conversation_history or [],
            session_report=session_report,
            selected_model=selected_model,
            router_mode=f"{primary_mode}+llm_subintent",
        )

    def _route_conversation_task(
        self,
        task: ConversationTask,
        *,
        inherited_symbol: str | None,
        conversation_history: list[dict[str, str]],
        session_report: dict[str, Any] | None,
        selected_model: str | None,
        router_mode: str,
    ) -> RouteResult:
        """将任务拆解结果转换成已有的单任务 RouteResult。

        这里故意复用已有的 `_to_stock_route_result` 与 `_route_primary_intent`，
        因此多任务不会绕过股票实体校验、资产范围保护或能力白名单。
        """
        if task.intent == "clarification":
            return self._clarification_result(
                task.clarification_question or "请补充你希望完成的投资研究目标。",
                router_mode=router_mode,
                reason="会话任务拆解后仍缺少可执行的用户目标。",
            )
        if task.intent == "investment_research":
            decision = RouterDecision(
                research_mode="comprehensive" if "comprehensive_research" in task.sub_intents else "targeted",
                sub_intents=task.sub_intents,
                entity_mentions=task.entity_mentions,
                clarification_question=task.clarification_question,
            )
            return self._to_stock_route_result(
                decision,
                query=task.task_query,
                inherited_symbol=inherited_symbol,
                router_mode=router_mode,
            )
        if task.intent == "report_follow_up":
            if not session_report:
                return self._clarification_result(
                    "当前会话还没有可供追问的已完成研究报告。请先发起一项股票研究，或说明你想重新研究哪只股票。",
                    router_mode=router_mode,
                    reason="模型识别为报告追问，但当前会话未找到已完成报告。",
                )
            return self._report_follow_up_result(
                task.task_query,
                session_report=session_report,
                conversation_history=conversation_history,
                selected_model=selected_model,
                router_mode=router_mode,
            )
        return self._route_primary_intent(
            task.intent,
            query=task.task_query,
            inherited_symbol=inherited_symbol,
            conversation_history=conversation_history,
            selected_model=selected_model,
            router_mode=router_mode,
        )

    def _report_follow_up_result(
        self,
        query: str,
        *,
        session_report: dict[str, Any],
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
        router_mode: str,
    ) -> RouteResult:
        if self.report_follow_up_answerer is None:
            return RouteResult(
                "answer", "report_follow_up", "report_follow_up",
                str((session_report.get("summary") or {}).get("conclusion") or "已找到当前会话的研究报告。"),
                reason="已识别为当前会话报告追问；报告问答模型未配置，返回报告摘要。",
                router_mode=f"{router_mode}+report_context",
            )
        try:
            answer = self.report_follow_up_answerer.answer(
                query,
                session_report=session_report,
                conversation_history=conversation_history,
                selected_model=selected_model,
            )
            return RouteResult(
                "answer", "report_follow_up", "report_follow_up", answer,
                reason="已识别为当前会话报告追问，回答仅依据最近完成报告及其证据。",
                router_mode=f"{router_mode}+report_follow_up_llm",
            )
        except (LLMCallError, ValueError, KeyError) as exc:
            logger.warning("报告追问回答失败，已返回报告摘要：%s", str(exc)[:300])
            return RouteResult(
                "answer", "report_follow_up", "report_follow_up",
                str((session_report.get("summary") or {}).get("conclusion") or "当前报告未提供足以回答该问题的结论。"),
                reason="已识别为报告追问，但报告问答模型不可用，已返回报告摘要。",
                router_mode=f"{router_mode}+report_follow_up_fallback",
            )

    def _route_primary_intent(
        self,
        primary_intent: str,
        *,
        query: str,
        inherited_symbol: str | None,
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
        router_mode: str,
    ) -> RouteResult:
        result = self._primary_result(primary_intent, query=query)
        result.router_mode = router_mode
        if primary_intent != "investment_knowledge":
            return result

        # 知识类的主意图仍由规则决定；LLM 只负责回答，不参与路由。
        if self.knowledge_answerer is not None:
            try:
                result.message = self.knowledge_answerer.answer(
                    query,
                    sub_intents=[],
                    conversation_history=conversation_history,
                    selected_model=selected_model,
                )
                result.reason = "主意图规则识别为投资知识问答，已交由受控 Knowledge QA Workflow 回答。"
                result.router_mode = f"{router_mode}+knowledge_llm"
            except (LLMCallError, ValueError, KeyError) as exc:
                logger.warning("Knowledge QA Workflow 调用失败，已使用受控基础解释：%s", str(exc)[:300])
        return result

    @staticmethod
    def _clarification_result(
        message: str,
        *,
        router_mode: str,
        reason: str = "需要补充用户目标后才能路由。",
    ) -> RouteResult:
        return RouteResult(
            "clarification", "clarification", "clarification", message,
            missing_information=["研究目标"], reason=reason, router_mode=router_mode,
        )

    @staticmethod
    def _primary_result(primary_intent: str, *, query: str) -> RouteResult:
        if primary_intent == "portfolio_management":
            return RouteResult(
                "redirect", "portfolio_management", "portfolio_review",
                "这属于持仓复盘。请进入“持仓分析”添加具体标的、成本和仓位后再创建持续跟踪任务。",
                missing_information=["具体持仓标的", "买入成本", "仓位或数量"],
                reason="当前产品将持仓管理作为独立模块，避免在对话中基于不完整持仓信息给出结论。",
            )
        if primary_intent == "market_analysis":
            workflow = CapabilityRegistry.MARKET_ENVIRONMENT
            return RouteResult(
                "task_created", "market_analysis", "market_environment",
                "已识别为“A 股市场环境分析”，将分析市场整体情绪，不需要股票代码。",
                entity=RuleBasedIntentRouter.market_entity(), workflow=workflow,
                reason="市场级问题进入 A 股市场环境 Workflow，不执行个股实体校验。",
                requested_capabilities=CapabilityRegistry.capabilities(workflow),
            )
        if primary_intent == "investment_knowledge":
            return RouteResult(
                "answer", "investment_knowledge", "basic_explanation",
                RuleBasedIntentRouter._knowledge_answer(query),
                reason="主意图已识别为投资知识问答。",
            )
        if RuleBasedIntentRouter.is_non_a_share_request(query):
            return RouteResult(
                "unsupported", "unsupported", "unsupported_asset",
                RuleBasedIntentRouter._NON_A_SHARE_MESSAGE,
                reason="当前行情与研究数据源只接入沪深 A 股，不能为其他资产创建研究任务。",
            )
        return RouteResult(
            "unsupported", "unsupported", "unsupported_request",
            RuleBasedIntentRouter._UNSUPPORTED_REQUEST_MESSAGE,
            reason="该请求不在当前已完成的可信 Workflow 覆盖范围内。",
        )

    def _to_stock_route_result(
        self,
        decision: RouterDecision,
        *,
        query: str,
        inherited_symbol: str | None,
        router_mode: str,
    ) -> RouteResult:
        # 模型从不创建任务，也不选择 Skill；它只提交单股子意图和原始标的，
        # 后端再做证券主数据校验与 Capability 映射。
        unique_mentions = list(dict.fromkeys(decision.entity_mentions))
        # 用户补充 6 位代码时，LLM 往往会同时保留原公司名称与代码。代码是本产品
        # 的唯一可执行证券标识，应优先用于实体校验，而不是误判为“多标的”。
        explicit_codes = list(dict.fromkeys(
            code
            for mention in unique_mentions
            for code in SecurityEntityResolver._CODE_PATTERN.findall(mention)
            if SecurityEntityResolver.is_supported_a_share_code(code)
        ))
        if len(explicit_codes) > 1:
            return RouteResult(
                "unsupported", "unsupported", "multi_security_request",
                "当前投前研究一次只支持一只股票。请先指定你希望优先研究的标的。",
                reason="单股子意图模型提取到多个股票标的，P0 不创建多标的研究任务。",
                sub_intents=list(decision.sub_intents),
                router_mode=router_mode,
            )
        if explicit_codes:
            entity_query = explicit_codes[0]
        elif len(unique_mentions) > 1:
            return RouteResult(
                "unsupported", "unsupported", "multi_security_request",
                "当前投前研究一次只支持一只股票。请先指定你希望优先研究的标的。",
                reason="单股子意图模型提取到多个股票标的，P0 不创建多标的研究任务。",
                sub_intents=list(decision.sub_intents),
                router_mode=router_mode,
            )
        else:
            entity_query = unique_mentions[0] if unique_mentions else query
        entity = self.resolver.resolve(entity_query, inherited_symbol=inherited_symbol)
        if entity is None:
            question = decision.clarification_question or (
                "我需要先确认具体股票。请提供 A 股代码，或输入当前支持股票的完整名称，例如“贵州茅台”或“600519”。"
            )
            return RouteResult(
                "clarification", "investment_research", "security_resolution",
                question,
                missing_information=["具体股票名称或代码"],
                reason="主意图规则已识别为投前研究，但后端未能唯一校验股票实体。",
                sub_intents=list(decision.sub_intents),
                router_mode=router_mode,
            )
        workflow = CapabilityRegistry.resolve_research_capability(decision.sub_intents, query=query)
        selected_sub_intent = (
            "comprehensive_research"
            if len(decision.sub_intents) > 1 or "comprehensive_research" in decision.sub_intents
            else decision.sub_intents[0]
        )
        return RouteResult(
            "task_created", "investment_research", selected_sub_intent,
            f"已识别为“{workflow.label}”，将以 {entity.name}（{entity.symbol}）发起研究任务。",
            entity=entity,
            workflow=workflow,
            reason="主意图由规则确认；LLM 只输出单股子意图与原始实体，后端完成实体校验和 Capability 白名单映射。",
            sub_intents=list(decision.sub_intents),
            requested_capabilities=CapabilityRegistry.capabilities(workflow),
            router_mode=router_mode,
        )
