import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { analysisApi, historyApi, researchAssistantApi, type AnalysisRecord, type AnalysisTask, type ConversationSession, type ResearchConversationTurn, type ResearchFeedbackInput, type ResearchFeedbackTag, type ResearchQueryResult, type ResearchReport, type ResearchRouteResult } from "../../shared/api/client";
import { Empty, formatValue, Panel, PrimaryButton, TaskPreview } from "../../shared/ui";
import StockChart from "./StockChart";
import "./analysis-workspace.css";
import "./decision-dashboard.css";
import "./conclusion-plan.css";
import "./report-actions.css";

type Props = { conversationKey: number; sessionId?: string; onSessionReady?: (session: ConversationSession) => void; onConversationActivity?: () => void; symbol: string; setSymbol: (value: string) => void; model: string; setModel: (value: string) => void; task?: AnalysisTask; record?: AnalysisRecord; route?: ResearchQueryResult; busy: boolean; onRun: () => void; onRouteQuery: (query: string, conversationHistory?: ResearchConversationTurn[], contextSymbol?: string, sessionId?: string) => Promise<ResearchQueryResult>; onSaveRecord?: () => void };
const conversationSessionKey = "aiagents-stock.research-session-id";

export default function AnalysisPage(props: Props) {
  return <section className="analysis-page chat-only-layout"><TaskWorkspace {...props} /></section>;
}

type ChatMessage = {
  id: string;
  role: "assistant" | "user";
  content: string;
  route?: ResearchQueryResult;
  taskIds?: number[];
  report?: ResearchReport;
};

function taskIdsFromSnapshot(snapshot: Record<string, unknown>): number[] {
  const raw = snapshot.task_ids;
  return Array.isArray(raw)
    ? [...new Set(raw.map(Number).filter((id) => Number.isInteger(id) && id > 0))]
    : [];
}

function reportFromSnapshot(snapshot: Record<string, unknown>): ResearchReport | undefined {
  const report = snapshot.report;
  if (!report || typeof report !== "object") return undefined;
  const value = report as Partial<ResearchReport>;
  return value.kind === "research_report" && Array.isArray(value.dimensions) ? value as ResearchReport : undefined;
}

function TaskWorkspace({ conversationKey, sessionId: requestedSessionId, onSessionReady, onConversationActivity, symbol, task, busy, onRouteQuery }: Props) {
  const [query, setQuery] = useState("");
  const chatThreadRef = useRef<HTMLDivElement>(null);
  const [sessionId, setSessionId] = useState<string>();
  const [sessionReady, setSessionReady] = useState(false);
  const [conversationSymbol, setConversationSymbol] = useState<string>();
  const [pendingResearchQuery, setPendingResearchQuery] = useState<string>();
  const [taskStates, setTaskStates] = useState<Record<number, AnalysisTask>>({});
  const [messages, setMessages] = useState<ChatMessage[]>([{
    id: "welcome",
    role: "assistant",
    content: "你好，我是你的 AI 投资研究助手。你可以让我研究一只股票、看看公司的经营情况，或询问技术上什么位置值得关注。",
  }]);
  useEffect(() => {
    let cancelled = false;
    const restore = async () => {
      const savedId = requestedSessionId || (conversationKey === 0 ? localStorage.getItem(conversationSessionKey) : undefined);
      setSessionReady(false);
      setSessionId(undefined);
      setConversationSymbol(undefined);
      setPendingResearchQuery(undefined);
      setTaskStates({});
      setQuery("");
      setMessages([{ id: `welcome-${conversationKey}`, role: "assistant", content: "你好，我是你的 AI 投资研究助手。你可以让我研究一只股票、看看公司的经营情况，或询问技术上什么位置值得关注。" }]);
      try {
        const session = savedId ? await researchAssistantApi.getSession(savedId) : await researchAssistantApi.createSession();
        if (cancelled) return;
        localStorage.setItem(conversationSessionKey, session.id);
        setSessionId(session.id);
        onSessionReady?.(session);
        setConversationSymbol(session.recent_confirmed_security || undefined);
        if (session.messages?.length) {
          setMessages(session.messages.map((message) => ({
            id: `session-${message.id}`,
            role: message.role,
            content: message.content,
            taskIds: taskIdsFromSnapshot(message.route_snapshot),
            report: reportFromSnapshot(message.route_snapshot),
          })));
        }
      } catch {
        // 保留旧会话 ID，避免后端重启期间的短暂失败被误判为会话删除。
      } finally {
        if (!cancelled) setSessionReady(true);
      }
    };
    void restore();
    return () => { cancelled = true; };
  }, [conversationKey, requestedSessionId, onSessionReady]);

  const trackedTaskIds = useMemo(
    () => [...new Set(messages.flatMap((message) => message.taskIds || []))],
    [messages],
  );
  const trackedTaskKey = trackedTaskIds.join(",");
  useEffect(() => {
    if (!trackedTaskIds.length) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = async () => {
      const results = await Promise.all(trackedTaskIds.map((taskId) => analysisApi.get(taskId).catch(() => undefined)));
      if (cancelled) return;
      const next = results.filter((item): item is AnalysisTask => Boolean(item));
      if (next.length) {
        setTaskStates((current) => ({ ...current, ...Object.fromEntries(next.map((item) => [item.id, item])) }));
      }
      if (next.some((item) => ["queued", "running"].includes(item.status))) timer = setTimeout(() => void refresh(), 1200);
    };
    void refresh();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, [trackedTaskKey]);

  const sameTaskActive = task?.symbol === symbol.trim().toUpperCase() && task?.research_mode === "standard" && ["queued", "running"].includes(task.status);
  useEffect(() => {
    // 后端交付是唯一事实来源：任务完成后只将摘要写回其发起的 Session 一次。
    // 这里重新读取该 Session，以便用户停留在聊天页时也能看到异步完成结果；
    // 绝不能依据当前 record 自动拼接完整 Agent 报告。
    if (!sessionId || !Object.values(taskStates).some((item) => item.delivery_status === "delivered")) return;
    let cancelled = false;
    void researchAssistantApi.getSession(sessionId).then((session) => {
      if (cancelled || !session.messages?.length) return;
      setMessages(session.messages.map((message) => ({
        id: `session-${message.id}`,
        role: message.role, content: message.content, taskIds: taskIdsFromSnapshot(message.route_snapshot), report: reportFromSnapshot(message.route_snapshot),
      })));
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [sessionId, taskStates]);
  useEffect(() => {
    const thread = chatThreadRef.current;
    if (thread) thread.scrollTo({ top: thread.scrollHeight, behavior: "smooth" });
  }, [messages, busy]);
  const submit = async (preset?: string, originalResearchQuery?: string) => {
    const text = (preset || query).trim();
    if (!text || busy) return;
    setMessages((current) => [...current, { id: `user-${Date.now()}`, role: "user", content: text }]);
    setQuery("");
    try {
      const conversationHistory = messages.slice(-6).map(({ role, content }) => ({ role, content }));
      // 补充代码时保留原始研究诉求，不能把“600519”误当作一个新的、无上下文的问题。
      const requestQuery = originalResearchQuery
        ? `原始研究需求：${originalResearchQuery}\n用户补充的沪深 A 股代码：${text}`
        : text;
      const routed = await onRouteQuery(requestQuery, conversationHistory, conversationSymbol, sessionId);
      if (routed.session_id) {
        setSessionId(routed.session_id);
        localStorage.setItem(conversationSessionKey, routed.session_id);
      }
      const routedItems = routed.routes && routed.routes.length > 0 ? routed.routes : [routed];
      const createdTasks = [...new Map(
        [...(routed.tasks || []), ...routedItems.map((item) => item.task).filter((item): item is AnalysisTask => Boolean(item))]
          .map((item) => [item.id, item]),
      ).values()];
      if (createdTasks.length) {
        setTaskStates((current) => ({ ...current, ...Object.fromEntries(createdTasks.map((item) => [item.id, item])) }));
      }
      const stockRoute = routedItems.find((item) => item.entity?.asset_type === "cn_stock");
      if (stockRoute?.entity?.symbol) setConversationSymbol(stockRoute.entity.symbol);
      if (routedItems.some((item) => item.status === "clarification" && item.missing_information.includes("具体股票名称或代码"))) {
        setPendingResearchQuery(originalResearchQuery || text);
      } else {
        setPendingResearchQuery(undefined);
      }
      const profileNotice = routed.profile_memory_updated ? "\n\n已记录你明确表达的投资偏好，后续研究会据此调整风险提示和观察周期。" : "";
      setMessages((current) => [...current, { id: `assistant-${Date.now()}`, role: "assistant", content: `${routed.message}${profileNotice}`, route: routed, taskIds: createdTasks.map((item) => item.id) }]);
      onConversationActivity?.();
    } catch (error) {
      const detail = error instanceof Error ? error.message : "未知错误";
      setMessages((current) => [...current, { id: `assistant-error-${Date.now()}`, role: "assistant", content: `这次请求没有成功提交。\n\n${detail}\n\n请确认后端 API 已启动（默认 http://127.0.0.1:8000），然后重试。` }]);
    }
  };
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void submit(); }
  };
  return <div className="analysis-grid analysis-task-layout"><Panel className="analysis-form chat-workspace"><div className="chat-thread" ref={chatThreadRef} aria-live="polite">{messages.map((message) => <article className={`chat-message ${message.role}`} key={message.id}><div className="chat-avatar">{message.role === "assistant" ? "AI" : "你"}</div><div className="chat-message-body"><p>{message.content}</p>{message.route && message.route.status !== "answer" && <RoutePlan route={message.route} onSubmitCode={(code) => void submit(code, pendingResearchQuery)} />}{message.report && <ResearchReportCard report={message.report} />}{message.taskIds?.map((taskId) => <div className="chat-task-progress" key={taskId}>{taskStates[taskId] ? <TaskPreview task={taskStates[taskId]} /> : <span>任务 #{taskId} 状态同步中…</span>}</div>)}</div></article>)}{busy && <article className="chat-message assistant"><div className="chat-avatar">AI</div><div className="chat-message-body chat-thinking"><span /><span /><span />正在理解你的问题…</div></article>}</div>{messages.length === 1 && <div className="chat-suggestions"><span>你可以这样问：</span><button type="button" onClick={() => void submit("帮我研究一下贵州茅台")}>帮我研究一下贵州茅台</button><button type="button" onClick={() => void submit("贵州茅台的经营和现金流怎么样？")}>看看公司的经营情况</button><button type="button" onClick={() => void submit("技术上贵州茅台什么位置值得关注？")}>什么位置值得关注？</button></div>}<div className="chat-composer"><textarea value={query} rows={2} onChange={(event) => setQuery(event.target.value)} onKeyDown={handleKeyDown} placeholder="输入投资研究问题；仅支持沪深 A 股，如“研究 600519”" /><PrimaryButton busy={busy} disabled={!query.trim() || busy || !sessionReady} onClick={() => void submit()}>{busy ? "处理中" : sessionReady ? "发送 ↗" : "恢复会话中…"}</PrimaryButton></div><small className="chat-disclaimer">当前仅支持沪深 A 股研究。建议输入 6 位代码（如 600519）；已收录名称（如“贵州茅台”）也可直接使用。暂不支持港股、美股、基金及商品。</small>{sameTaskActive && <p className="subtle">相同标的的研究任务正在执行，新的相同任务会自动复用。</p>}</Panel><div className="right-stack"><Panel title="当前任务"><TaskPreview task={task} /></Panel><Panel title="研究能力"><div className="agent-list">{["公司经营与财务质量", "技术趋势与介入条件", "事件、资金与市场环境", "专用风险核验"].map((item, index) => <span key={item}><b>{String(index + 1).padStart(2, "0")}</b>{item}</span>)}</div></Panel></div></div>;
}

function ResearchReportCard({ report }: { report: ResearchReport }) {
  const risks = report.risk_and_gaps?.risks || [];
  const gaps = report.risk_and_gaps?.gaps || [];
  const guidance = report.guidance;
  return <section className="research-report-card">
    <header className="research-report-header"><div><span>研究报告</span><strong>{report.title}</strong><small>{report.summary.scope}{report.generated_at ? ` · 数据获取于 ${formatReportTime(report.generated_at)}` : ""}</small></div>{report.summary.rating && <b>{report.summary.rating}</b>}</header>
    <div className="research-report-summary"><strong>整体结论</strong><p>{report.summary.conclusion}</p></div>
    {guidance && <section className="research-report-guidance"><div><strong>当前倾向</strong><b>{guidance.stance}</b><p>{guidance.summary}</p></div><div><strong>未持有时</strong><p>{guidance.if_unheld}</p></div><div><strong>已持有时</strong><p>{guidance.if_held}</p></div>{guidance.watch_signals.length > 0 && <div className="research-report-signals"><strong>接下来关注</strong><ul>{guidance.watch_signals.map((signal) => <li key={signal}>{signal}</li>)}</ul></div>}</section>}
    <div className="research-report-dimensions">{report.dimensions.map((dimension) => <details key={dimension.key} open><summary><span>{reportDimensionTitle(dimension.key, dimension.title)}</span><small>{dimension.subtitle}</small><i className={reportStatusClass(dimension.status)}>{reportStatusLabel(dimension.status)}</i></summary><div className="research-report-dimension-content"><p>{dimension.conclusion}</p><p className="research-report-meta">分析来源：{dimension.analyst}{dimension.position ? ` · 判断倾向：${dimension.position}` : ""}</p><StructuredAgentResult agentKey={dimension.analyst_type || dimension.key} value={dimension.result || dimension.structured_result} /><ReportSources sources={dimension.sources} /></div></details>)}</div>
    {(risks.length > 0 || gaps.length > 0) && <section className="research-report-quality"><strong>风险核验与证据缺口</strong>{risks.length > 0 && <div><b>已识别风险</b><ul>{risks.map((risk) => <li key={risk}>{risk}</li>)}</ul></div>}{gaps.length > 0 && <div><b>数据不足或限制</b><ul>{gaps.map((gap) => <li key={gap}>{gap}</li>)}</ul></div>}</section>}
  </section>;
}

type ResultValue = Record<string, any>;

function StructuredAgentResult({ agentKey, value }: { agentKey: string; value?: Record<string, unknown> }) {
  if (!value || Object.keys(value).filter((key) => key !== "schema_version").length === 0) return null;
  switch (agentKey) {
    case "technical": return <TechnicalAnalysisSection value={value as ResultValue} />;
    case "fundamental": return <FundamentalAnalysisSection value={value as ResultValue} />;
    case "fund_flow": return <FundFlowAnalysisSection value={value as ResultValue} />;
    case "market_sentiment": return <MarketSentimentAnalysisSection value={value as ResultValue} />;
    case "news": return <NewsAnalysisSection value={value as ResultValue} />;
    default: return null;
  }
}

function ResultPanel({ title, children }: { title: string; children: ReactNode }) {
  return <section><strong>{title}</strong>{children}</section>;
}

function ResultList({ title, values }: { title: string; values?: unknown }) {
  const items = Array.isArray(values) ? values.map((item) => String(item ?? "").trim()).filter(Boolean) : [];
  return items.length ? <ResultPanel title={title}><ul>{items.map((item, index) => <li key={`${title}-${index}`}>{item}</li>)}</ul></ResultPanel> : null;
}

function ResultSummary({ title, value }: { title: string; value?: ResultValue }) {
  if (!value || (!value.status && !value.summary)) return null;
  return <ResultPanel title={title}><ul><li>{[value.status ? `状态：${value.status}` : "", value.summary || ""].filter(Boolean).join("；")}</li></ul></ResultPanel>;
}

function TechnicalAnalysisSection({ value }: { value: ResultValue }) {
  const entry = value.entry_assessment || {};
  const levels = Array.isArray(value.key_levels) ? value.key_levels : [];
  return <div className="structured-agent-result">
    <ResultSummary title="技术状态" value={value.technical_assessment} /><ResultSummary title="当前趋势" value={value.current_trend} />
    <ResultPanel title="介入判断"><ul>{[entry.status && `状态：${entry.status}`, entry.setup_type && entry.setup_type !== "none" && `形态：${entry.setup_type}`, entry.conclusion, entry.watch_zone && `观察带：${typeof entry.watch_zone === "string" ? entry.watch_zone : JSON.stringify(entry.watch_zone)}`, entry.confirmation && `确认条件：${entry.confirmation}`, entry.invalidation && `失效条件：${entry.invalidation}`].filter(Boolean).map((item, index) => <li key={index}>{item}</li>)}</ul></ResultPanel>
    <ResultList title="已满足规则" values={entry.rules_met} /><ResultList title="尚未满足规则" values={entry.rules_unmet} />
    {levels.length > 0 && <ResultPanel title="关键价位"><ul>{levels.map((item: ResultValue, index: number) => <li key={index}>{[item.type, item.price !== undefined && `价格：${item.price}`, item.reason].filter(Boolean).join("；")}</li>)}</ul></ResultPanel>}
    <ResultList title="接下来观察" values={value.watch_next} /><ResultList title="判断失效条件" values={value.invalidation_conditions} /><ResultList title="信号矛盾" values={value.contradictions} /><ResultList title="数据限制" values={value.data_limitations} />
  </div>;
}

function FundamentalAnalysisSection({ value }: { value: ResultValue }) {
  const labels: Record<string, string> = { profitability_quality: "盈利质量", earnings_momentum: "业绩动能", cashflow_quality: "现金流质量", financial_health: "财务健康" };
  const judgements = value.dimension_judgements || {};
  return <div className="structured-agent-result"><ResultSummary title="基本面结论" value={value.fundamental_conclusion} /><ResultPanel title="分项判断"><ul>{Object.keys(labels).map((key) => judgements[key] && <li key={key}>{labels[key]}：{[judgements[key].status && `状态：${judgements[key].status}`, judgements[key].summary].filter(Boolean).join("；")}</li>)}</ul></ResultPanel><ResultList title="正向信号" values={value.positive_signals} /><ResultList title="风险信号" values={value.risk_signals} /><ResultList title="持续观察" values={value.watch_conditions} /><ResultList title="正负矛盾" values={value.contradictions} /><ResultList title="数据限制" values={value.data_limitations} /></div>;
}

function FundFlowAnalysisSection({ value }: { value: ResultValue }) {
  const scope = value.data_scope || {}; const flow = value.flow_assessment || {};
  return <div className="structured-agent-result"><ResultPanel title="数据范围"><ul>{[scope.granularity && `数据粒度：${scope.granularity}`, scope.as_of && `截至：${scope.as_of}`, scope.coverage && `覆盖：${scope.coverage}`].filter(Boolean).map((item, index) => <li key={index}>{item}</li>)}</ul></ResultPanel><ResultSummary title="资金状态" value={flow} /><ResultSummary title="量价确认" value={value.price_volume_confirmation} /><ResultSummary title="对短期交易条件的影响" value={value.trading_implication} /><ResultList title="接下来观察" values={value.watch_next} /><ResultList title="信号矛盾" values={value.contradictions} /><ResultList title="数据限制" values={[...(scope.limitations || []), ...(value.data_limitations || [])]} /></div>;
}

function MarketSentimentAnalysisSection({ value }: { value: ResultValue }) {
  const scope = value.data_scope || {};
  return <div className="structured-agent-result"><ResultPanel title="数据范围"><ul>{[scope.as_of && `截至：${scope.as_of}`, ...(scope.available_dimensions || []).map((item: unknown) => `已取得：${item}`), ...(scope.missing_dimensions || []).map((item: unknown) => `缺失：${item}`)].filter(Boolean).map((item, index) => <li key={index}>{item}</li>)}</ul></ResultPanel><ResultSummary title="市场环境" value={value.market_environment} /><ResultSummary title="市场广度" value={value.breadth} /><ResultSummary title="风险偏好" value={value.risk_appetite} /><ResultSummary title="流动性与活跃度" value={value.liquidity_activity} /><ResultSummary title="对个股的影响" value={value.impact_on_stock} /><ResultList title="接下来观察" values={value.watch_next} /><ResultList title="信号矛盾" values={value.contradictions} /><ResultList title="数据限制" values={value.data_limitations} /></div>;
}

function NewsAnalysisSection({ value }: { value: ResultValue }) {
  const events = Array.isArray(value.event_summary) ? value.event_summary : []; const impact = value.impact_assessment || {}; const expectation = value.market_expectation || {};
  return <div className="structured-agent-result">{events.length > 0 && <ResultPanel title="重要事件"><ul>{events.map((item: ResultValue, index: number) => <li key={index}>{[item.title, item.published_at && `时间：${item.published_at}`, item.source && `来源：${item.source}`, item.nature && `性质：${item.nature}`, item.credibility && `可信度：${item.credibility}`, item.importance && `重要性：${item.importance}`, item.fact].filter(Boolean).join("；")}</li>)}</ul></ResultPanel>}<ResultPanel title="事件影响"><ul>{[impact.status && `状态：${impact.status}`, impact.summary, impact.short_term && `短期：${impact.short_term}`, impact.medium_term && `中期：${impact.medium_term}`, impact.industry && `行业：${impact.industry}`].filter(Boolean).map((item, index) => <li key={index}>{item}</li>)}</ul></ResultPanel><ResultPanel title="市场预期"><ul>{[expectation.surprise && `预期差：${expectation.surprise}`, expectation.market_reaction, expectation.prepriced_risk && `计价风险：${expectation.prepriced_risk}`].filter(Boolean).map((item, index) => <li key={index}>{item}</li>)}</ul></ResultPanel><ResultList title="待确认事件" values={value.follow_up_events} /><ResultList title="风险信号" values={value.risk_signals} /><ResultList title="接下来观察" values={value.watch_next} /><ResultList title="信号矛盾" values={value.contradictions} /><ResultList title="数据限制" values={value.data_limitations} /></div>;
}

function ReportSources({ sources }: { sources: ResearchReport["dimensions"][number]["sources"] }) {
  if (!sources.length) return <p className="research-report-no-sources">本维度使用了运行时数据，但当前数据源未提供可公开访问的原始链接。</p>;
  return <div className="research-report-sources"><strong>本维度数据来源</strong>{sources.map((source) => <div key={source.id} className="research-report-source">{source.reference ? <a href={source.reference} target="_blank" rel="noreferrer">{source.description || source.source}</a> : <span>{source.description || source.source}</span>}<small>{source.source}{source.data_period ? ` · 数据截至 ${source.data_period}` : ""}{source.fetched_at ? ` · 获取于 ${formatReportTime(source.fetched_at)}` : ""}{source.quality ? ` · ${source.quality}` : ""}{!source.reference ? " · 暂无原文链接" : ""}</small></div>)}</div>;
}

function formatReportTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

function reportStatusLabel(status: string) {
  return ({ completed: "已完成", available: "数据可用", partial: "部分数据", insufficient_data: "数据不足", failed: "未完成" } as Record<string, string>)[status] || "待核验";
}

function reportStatusClass(status: string) {
  return ["completed", "available"].includes(status) ? "available" : ["partial", "insufficient_data"].includes(status) ? "limited" : "unavailable";
}

function reportDimensionTitle(key: string, fallback: string) {
  return ({
    fundamental: "1. 公司经营", technical: "2. 股价趋势", fund_flow: "3. 资金流向",
    news: "4. 新闻事件", market_sentiment: "5. 大盘环境",
  } as Record<string, string>)[key] || fallback;
}

function RoutePlan({ route, onSubmitCode }: { route: ResearchQueryResult; onSubmitCode: (code: string) => void }) {
  const routes = route.routes && route.routes.length > 0 ? route.routes : [route];
  return <div className={routes.length > 1 ? "route-plan-group" : undefined}>{routes.map((item, index) => <SingleRoutePlan key={`${item.intent}-${item.sub_intent}-${index}`} route={item} onSubmitCode={onSubmitCode} />)}</div>;
}

function SingleRoutePlan({ route, onSubmitCode }: { route: ResearchRouteResult; onSubmitCode: (code: string) => void }) {
  const workflow = route.workflow;
  const needsSecurityCode = route.status === "clarification" && route.missing_information.includes("具体股票名称或代码");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const submitCode = () => {
    const value = code.trim();
    if (!/^(?:00|30|60|68)\d{4}$/.test(value)) {
      setError("请输入 00、30、60 或 68 开头的 6 位沪深 A 股代码。");
      return;
    }
    setError("");
    onSubmitCode(value);
  };
  return <section className={`route-plan ${route.status}`}><strong>{route.status === "task_created" ? "已建立研究任务" : "我理解到的需求"}</strong>{route.sub_intents.length > 0 && <small>问题类型：{route.sub_intents.map(intentLabel).join("、")}</small>}{route.entity && <small>研究标的：{route.entity.name}（{route.entity.symbol}）</small>}{workflow && <><small>研究方式：{workflow.label}</small><small>将调用：{workflow.required_skills.map(skillLabel).join("、")}</small>{workflow.optional_skills.length > 0 && <small>视数据情况补充：{workflow.optional_skills.map(skillLabel).join("、")}</small>}</>}{route.missing_information.length > 0 && <small>还需要你补充：{route.missing_information.join("、")}</small>}{needsSecurityCode && <div className="security-code-supplement"><label>补充 A 股代码<input value={code} inputMode="numeric" maxLength={6} placeholder="如 600519" onChange={(event) => { setCode(event.target.value.replace(/\D/g, "")); setError(""); }} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); submitCode(); } }} /></label><button type="button" onClick={submitCode}>确认并开始研究</button>{error && <small className="security-code-error">{error}</small>}</div>}</section>;
}

function intentLabel(intent: string) {
  const labels: Record<string, string> = {
    comprehensive_research: "单股整体研究",
    company_quality: "公司经营分析",
    entry_assessment: "技术趋势与关注位置",
    event_impact: "新闻事件影响分析",
    trading_sentiment: "资金面分析",
    market_environment: "A 股市场环境分析",
  };
  return labels[intent] || intent;
}

function skillLabel(skill: string) {
  const labels: Record<string, string> = {
    FundamentalQualitySkill: "公司经营与财务质量",
    TechnicalTimingSkill: "技术趋势与介入条件",
    FundFlowConfirmationSkill: "资金面分析",
    MarketContextSkill: "市场环境",
    EventImpactSkill: "事件影响",
    RiskVerificationSkill: "风险核验",
  };
  return labels[skill] || skill;
}

function taskWorkflowKey(task?: AnalysisTask) {
  const routing = task?.research_context?.routing;
  if (!routing || typeof routing !== "object") return "";
  const workflow = (routing as Record<string, unknown>).workflow;
  return workflow && typeof workflow === "object" ? String((workflow as Record<string, unknown>).key || "") : "";
}

type DashboardSection = "market" | "value" | "flow" | "events_risk";
const dashboardSections: Array<{ id: DashboardSection; label: string; detail: string }> = [
  { id: "market", label: "行情与趋势", detail: "价格位置、量能与技术走势" },
  { id: "value", label: "价值与经营", detail: "估值、财务质量与经营表现" },
  { id: "flow", label: "资金与情绪", detail: "资金行为与市场热度" },
  { id: "events_risk", label: "事件与风险", detail: "关键事件与风险控制" },
];

function DataWorkspace({ record, task }: Pick<Props, "record" | "task">) {
  const [section, setSection] = useState<DashboardSection>("market");
  if (!record) return <WorkspaceEmpty task={task} title="数据看板等待分析结果" text="任务完成后，这里会展示本次研究实际使用的数据快照。" />;
  const snapshot = record.data_snapshot || {};
  const sections = snapshot.sections || {};
  if (!Object.keys(sections).length) return <section className="workspace-empty"><Panel title="本报告没有可追溯的数据快照"><Empty text="这是旧版报告，未保存分析运行时的数据。为避免把后续行情误认为本次分析依据，数据看板不会重新拉取并展示。请重新发起一次研究以生成完整数据看板。" /></Panel></section>;
  const market = sections.market || {};
  const value = sections.value || {};
  const flow = sections.flow || {};
  const eventsRisk = sections.events_risk || {};
  const time = asObject(snapshot.research_context);
  return <section className="decision-dashboard"><div className="dashboard-context"><div><p className="eyebrow">RESEARCH DATA SNAPSHOT</p><h3>本次研究的数据依据</h3><p>展示任务运行时实际获取的数据，不随之后的行情变化而改写。</p></div><div className="snapshot-meta"><strong>{record.symbol} · {String(time.mode_label || "历史研究")}</strong><span>研究截止：{formatSnapshotTime(time.as_of || snapshot.captured_at)}</span><small>逻辑：{String(time.thesis_horizon || "未记录")} · 执行观察：{String(time.execution_horizon || "未记录")}</small></div></div><nav className="dashboard-tabs" aria-label="投资数据模块">{dashboardSections.map((item) => <button type="button" key={item.id} className={section === item.id ? "active" : ""} onClick={() => setSection(item.id)}><strong>{item.label}</strong><small>{item.detail}</small></button>)}</nav>{section === "market" && <MarketDashboard record={record} market={market} />}{section === "value" && <ValueDashboard value={value} />}{section === "flow" && <FlowDashboard flow={flow} />}{section === "events_risk" && <EventsRiskDashboard eventsRisk={eventsRisk} riskWarning={record.final_decision?.risk_warning} />}<CoveragePanel coverage={snapshot.coverage || {}} /></section>;
}

function MarketDashboard({ record, market }: { record: AnalysisRecord; market: Record<string, any> }) {
  const overview = asObject(market.overview); const indicators = asObject(market.indicators);
  return <div className="workspace-grid dashboard-content"><Panel title="行情与趋势" action={<span className="subtle">本次行情快照</span>} className="workspace-chart"><StockChart symbol={record.symbol} period={record.period} chart={market.chart} /></Panel><Panel title="关键行情与技术数据"><MetricTiles items={[metric("最新价", overview.current_price), metric("涨跌幅", overview.change_percent, "%"), metric("MA5", indicators.ma5), metric("MA20", indicators.ma20), metric("RSI", indicators.rsi), metric("量比", indicators.volume_ratio)]} /><RawDetails value={{ ...overview, ...indicators }} /></Panel></div>;
}

function ValueDashboard({ value }: { value: Record<string, any> }) {
  const overview = asObject(value.overview); const financial = asObject(value.financial); const quarterly = asObject(value.quarterly);
  const ratios = asObject(financial.financial_ratios); const indicators = asObject(asObject(quarterly.financial_indicators).data?.[0]);
  const income = asObject(asObject(quarterly.income_statement).data?.[0]); const cashflow = asObject(asObject(quarterly.cash_flow).data?.[0]);
  const ratioCards = [metric("市盈率 PE", overview.pe_ratio), metric("市净率 PB", overview.pb_ratio), metric("ROE", ratios["净资产收益率(ROE)"] ?? indicators["净资产收益率(ROE)"], "%"), metric("销售净利率", ratios["销售净利率"] ?? indicators["销售净利率"], "%"), metric("资产负债率", ratios["资产负债率"], "%"), metric("流动比率", ratios["流动比率"])];
  const reportRows = asList(asObject(quarterly.financial_indicators).data).slice(0, 4).map((item) => { const row = asObject(item); return { period: row["报告期"], eps: row["基本每股收益"], roe: row["净资产收益率(ROE)"], cash: row["每股现金流"] }; });
  return <section className="dashboard-stack"><Panel title="估值与财务质量" action={<span className="subtle">{String(overview.industry || "行业待补充")}</span>}><MetricTiles items={ratioCards} /><div className="insight-callout"><strong>经营快照</strong><span>报告期 {String(ratios["报告期"] || indicators["报告期"] || "未知")}</span><p>营业收入 {amount(income["营业总收入"])} · 归母净利润 {amount(income["归属于母公司所有者的净利润"])} · 经营现金流 {amount(cashflow["经营活动产生的现金流量净额"])}</p></div><RawDetails value={{ overview, ratios, latest_income: income, latest_cashflow: cashflow }} /></Panel><Panel title="关键财务指标趋势" action={<span className="subtle">最近 {reportRows.length} 期</span>}><CompactTable rows={reportRows} columns={["period", "eps", "roe", "cash"]} labels={{ period: "报告期", eps: "每股收益", roe: "ROE", cash: "每股现金流" }} /><RawDetails value={quarterly} /></Panel></section>;
}

function FlowDashboard({ flow }: { flow: Record<string, any> }) {
  const fund = asObject(flow.fund_flow); const fundDetail = asObject(fund.fund_flow_data); const latest = asObject(asList(fundDetail.data)[0]);
  const sentiment = asObject(flow.sentiment); const arbr = asObject(sentiment.arbr_data); const limit = asObject(sentiment.limit_up_down); const fearGreed = asObject(sentiment.fear_greed_index);
  const flowRows = asList(fundDetail.data).slice(0, 5).map((item) => { const row = asObject(item); return { date: row["日期"], price: row["收盘价"], change: row["涨跌幅"], main: row["主力净流入-净额"] }; });
  const proxy = fundDetail.data_granularity === "volume_price_proxy";
  const snapshot = fundDetail.data_granularity === "market_snapshot";
  const proxyRows = asList(fundDetail.data).slice(0, 5).map((item) => { const row = asObject(item); return { date: row["日期"], price: row["收盘价"], change: row["涨跌幅"], volume: row["成交量"], ratio: row["量比（相对前5日）"] }; });
  const failedAttempts = asList(fund.attempts).filter((item) => asObject(item).status !== "success").slice(0, 3).map((item) => { const attempt = asObject(item); return `${String(attempt.source || "数据源")}：${String(attempt.detail || attempt.status || "失败")}`; });
  const missingSentiment = asList(sentiment.missing_dimensions).map(String);
  const fundContent = proxy ? <><DataStatusNotice tone="degraded" title="主力资金明细暂不可用，已降级展示量价活跃度" text={String(fund.warning || fundDetail.limitation || "该数据不能用于判断主力资金净流入。")} /><MetricTiles items={[metric("最新成交量", latest["成交量"], "", "amount"), metric("量比", latest["量比（相对前5日）"]), metric("最新涨跌幅", latest["涨跌幅"], "%"), metric("数据质量", fund.data_quality || "degraded"), metric("覆盖交易日", fundDetail.days || "—", " 日"), metric("主力资金", "未取得")]} /><CompactTable rows={proxyRows} columns={["date", "price", "change", "volume", "ratio"]} labels={{ date: "日期", price: "收盘价", change: "涨跌幅", volume: "成交量", ratio: "量比" }} amountColumns={["volume"]} /></> : snapshot ? <><DataStatusNotice tone="degraded" title="免费同花顺资金流快照（后台缓存）" text={String(fund.warning || fundDetail.limitation || "这是时点快照，不能替代逐日主力资金趋势。")} /><MetricTiles items={[metric("资金净额", latest["净额"], "", "amount"), metric("流入资金", latest["流入资金"], "", "amount"), metric("流出资金", latest["流出资金"], "", "amount"), metric("成交额", latest["成交额"], "", "amount"), metric("换手率", latest["换手率"], "%"), metric("数据时间", fundDetail.query_time || "—")]} /></> : <><MetricTiles items={[metric("主力净流入", latest["主力净流入-净额"], "", "amount"), metric("主力净占比", latest["主力净流入-净占比"], "%"), metric("超大单净流入", latest["超大单净流入-净额"], "", "amount"), metric("大单净流入", latest["大单净流入-净额"], "", "amount"), metric("数据质量", fund.data_quality || "—"), metric("覆盖交易日", fundDetail.days || "—", " 日")]}/>{fund.data_success === false && <DataStatusNotice tone="failed" title="主力资金数据获取失败" text={String(fund.error || "本次未取得连续资金流数据。")} details={failedAttempts} />}<CompactTable rows={flowRows} columns={["date", "price", "change", "main"]} labels={{ date: "日期", price: "收盘价", change: "涨跌幅", main: "主力净流入" }} amountColumns={["main"]} /></>;
  return <section className="dashboard-stack"><Panel title={proxy ? "成交活跃度（资金流降级）" : snapshot ? "资金流快照" : "资金流向"} action={<span className="subtle">{String(fundDetail.source || fund.source || "数据源未知")}</span>}>{fundContent}<RawDetails value={fund} /></Panel><Panel title="市场热度与情绪" action={<span className="subtle">{String(sentiment.data_quality || "未知")}</span>}>{sentiment.data_quality === "partial" && <DataStatusNotice tone="partial" title="情绪数据为部分覆盖" text="以下已展示可用的 AR/BR、涨跌停和恐惧贪婪指标；缺失维度不会被当作正常数据。" details={missingSentiment.map((item) => `待补充：${item}`)} />}<MetricTiles items={[metric("AR", arbr.latest_ar), metric("BR", arbr.latest_br), metric("恐惧贪婪", fearGreed.score), metric("情绪水平", fearGreed.level), metric("涨停 / 跌停", `${String(limit.limit_up_count ?? "—")} / ${String(limit.limit_down_count ?? "—")}`), metric("涨跌停比", limit.limit_ratio)]} /><SignalList items={[...asList(arbr.interpretation), limit.interpretation, fearGreed.interpretation].filter(Boolean).map(String)} /><RawDetails value={sentiment} /></Panel></section>;
}

function EventsRiskDashboard({ eventsRisk, riskWarning }: { eventsRisk: Record<string, any>; riskWarning: unknown }) {
  const news = asObject(eventsRisk.news); const newsData = asObject(news.news_data); const risk = asObject(eventsRisk.risk);
  const dimensions = [
    ["限售解禁", asObject(risk.lifting_ban)], ["股东减持", asObject(risk.shareholder_reduction)], ["重要事件", asObject(risk.important_events)],
  ] as Array<[string, Record<string, any>]>;
  return <section className="dashboard-stack"><Panel title="近期新闻与公告" action={<span className="subtle">{String(newsData.count || 0)} 条</span>}><NewsList items={asList(newsData.items).slice(0, 6)} /><RawDetails value={news} /></Panel><div className="dashboard-split"><Panel title="风险事件扫描" action={<span className="subtle">{String(risk.data_quality || "未知")}</span>}><div className="risk-event-list">{dimensions.map(([label, item]) => <article key={label} className={item.has_data ? "risk-event active" : "risk-event"}><header><strong>{label}</strong><span>{item.has_data ? "已检索到数据" : "未检索到数据"}</span></header><p>{String(item.summary || item.error || "本次未返回相关记录")}</p></article>)}</div><RawDetails value={risk} /></Panel><Panel title="本次结论的风控提醒"><p className="risk-copy">{reportValue(riskWarning)}</p></Panel></div></section>;
}

function MetricTiles({ items }: { items: Array<{ label: string; value: string }> }) { return <div className="metric-tiles">{items.map((item) => <div className="metric-tile" key={item.label}><span>{item.label}</span><strong>{item.value}</strong></div>)}</div>; }
function DataStatusNotice({ tone, title, text, details = [] }: { tone: "failed" | "partial" | "degraded"; title: string; text: string; details?: string[] }) { return <section className={`data-status-notice ${tone}`}><strong>{title}</strong><p>{text}</p>{details.length > 0 && <ul>{details.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>}</section>; }
function metric(label: string, value: unknown, suffix = "", kind?: "amount") { const raw = kind === "amount" ? amount(value) : displayNumber(value); return { label, value: raw === "—" || !suffix ? raw : `${raw}${suffix}` }; }
function CompactTable({ rows, columns, labels, amountColumns = [] }: { rows: Array<Record<string, unknown>>; columns: string[]; labels: Record<string, string>; amountColumns?: string[] }) { if (!rows.length) return <Empty text="本次未获取到可对比的历史记录。" />; return <div className="compact-table"><table><thead><tr>{columns.map((column) => <th key={column}>{labels[column] || column}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={`${String(row[columns[0]])}-${index}`}>{columns.map((column) => <td key={column}>{amountColumns.includes(column) ? amount(row[column]) : isDateColumn(column) ? formatDateValue(row[column]) : displayNumber(row[column])}</td>)}</tr>)}</tbody></table></div>; }
function SignalList({ items }: { items: string[] }) { return items.length ? <ul className="signal-list">{items.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul> : <Empty text="本次未形成可展示的情绪信号。" />; }
function NewsList({ items }: { items: unknown[] }) { if (!items.length) return <Empty text="本次未获取到可展示的新闻或公告。" />; return <div className="news-list">{items.map((item, index) => { const row = asObject(item); const title = String(row.title || row.title_content || row["标题"] || "未命名事件"); const url = recordUrl(row); return <article className="news-card" key={String(row.url || row.id || index)}><div><span>{String(row.source || row.media || "资讯")}</span><time>{String(row.publish_time || row["日期"] || "时间未知")}</time></div>{url ? <a href={url} target="_blank" rel="noreferrer">{title} ↗</a> : <strong>{title}</strong>}<p>{String(row.content || row.summary_content || row["概要"] || "").slice(0, 140)}</p></article>; })}</div>; }
function RawDetails({ value }: { value: unknown }) { return <details className="raw-details"><summary>查看本次研究的原始数据明细</summary><DataFacts value={value} /></details>; }
function asObject(value: unknown): Record<string, any> { return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, any> : {}; }
function asList(value: unknown): unknown[] { return Array.isArray(value) ? value : []; }
function displayNumber(value: unknown) { if (value === null || value === undefined || value === "" || value === false || value === "N/A") return "—"; const number = typeof value === "number" ? value : Number(value); return Number.isFinite(number) ? number.toLocaleString("zh-CN", { maximumFractionDigits: 2 }) : String(value); }
function isDateColumn(column: string) { return /^(date|period)$/i.test(column); }
function formatDateValue(value: unknown) { const text = String(value ?? ""); return /^\d{8}$/.test(text) ? `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}` : text; }
function amount(value: unknown) { const number = typeof value === "number" ? value : Number(value); if (!Number.isFinite(number)) return displayNumber(value); const abs = Math.abs(number); if (abs >= 100000000) return `${(number / 100000000).toFixed(2)} 亿`; if (abs >= 10000) return `${(number / 10000).toFixed(2)} 万`; return number.toLocaleString("zh-CN", { maximumFractionDigits: 2 }); }

/**
 * 研究快照中的第三方数据结构并不一致。这里直接展开原始字段和记录，
 * 绝不再以“查看详情”这种没有行为的占位文案代替真实数据。
 */
function DataFacts({ value, depth = 0 }: { value: unknown; depth?: number }) {
  if (value === null || value === undefined || value === "") return <Empty text="本次未获取到可展示的数据。" />;
  if (Array.isArray(value)) return <RecordList records={value} depth={depth} />;
  if (typeof value !== "object") return <div className="data-summary"><div><span>数据</span><strong><FactValue value={value} /></strong></div></div>;
  const entries = Object.entries(value as Record<string, unknown>).filter(([, item]) => item !== null && item !== undefined && item !== "");
  if (!entries.length) return <Empty text="本次未获取到可展示的数据。" />;
  return <dl className={`data-facts depth-${depth}`}>{entries.map(([label, item]) => <div className="data-fact" key={label}><dt>{factLabel(label)}</dt><dd>{isNested(item) ? <DataFacts value={item} depth={depth + 1} /> : <FactValue value={item} />}</dd></div>)}</dl>;
}

function RecordList({ records, depth }: { records: unknown[]; depth: number }) {
  if (!records.length) return <Empty text="本次未获取到可展示的数据。" />;
  const visible = records.slice(0, 20);
  const remaining = records.slice(20);
  return <div className="data-record-list">{visible.map((item, index) => <DataRecord value={item} key={recordKey(item, index)} depth={depth} />)}{remaining.length > 0 && <details className="data-more"><summary>展开其余 {remaining.length} 条记录</summary>{remaining.map((item, index) => <DataRecord value={item} key={recordKey(item, index + 20)} depth={depth} />)}</details>}</div>;
}

function DataRecord({ value, depth }: { value: unknown; depth: number }) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return <article className="data-record"><FactValue value={value} /></article>;
  const row = value as Record<string, unknown>;
  const url = recordUrl(row);
  const title = recordTitle(row);
  const entries = Object.entries(row).filter(([key, item]) => !isUrlField(key) && item !== null && item !== undefined && item !== "");
  return <article className="data-record">{(title || url) && <header>{url ? <a href={url} target="_blank" rel="noreferrer">{title?.value || "打开原始来源"} ↗</a> : <strong>{title?.value}</strong>}</header>}<dl className="data-facts compact">{entries.filter(([key]) => key !== title?.key).map(([label, item]) => <div className="data-fact" key={label}><dt>{factLabel(label)}</dt><dd>{isNested(item) ? <DataFacts value={item} depth={depth + 1} /> : <FactValue value={item} />}</dd></div>)}</dl></article>;
}

function FactValue({ value }: { value: unknown }) { const text = formatValue(value); return isUrl(text) ? <a className="source-link" href={text} target="_blank" rel="noreferrer">打开原始来源 ↗</a> : <>{text}</>; }
function isNested(value: unknown) { return Array.isArray(value) || (typeof value === "object" && value !== null); }
function isUrl(value: string) { return /^https?:\/\//i.test(value); }
function isUrlField(key: string) { return /^(url|link|href|链接|网址|原文链接)$/i.test(key); }
function recordUrl(row: Record<string, unknown>) { const item = Object.entries(row).find(([key, value]) => isUrlField(key) && typeof value === "string" && isUrl(value)); return item?.[1] as string | undefined; }
function recordTitle(row: Record<string, unknown>): { key: string; value: string } | undefined { const item = Object.entries(row).find(([key, value]) => /^(title|标题|新闻标题|公告标题|name|名称)$/i.test(key) && typeof value === "string" && value); return item ? { key: item[0], value: item[1] as string } : undefined; }
function recordKey(value: unknown, index: number) { if (value && typeof value === "object" && !Array.isArray(value)) { const row = value as Record<string, unknown>; return String(row.id || row.url || row.title || row["标题"] || index); } return String(index); }
function factLabel(key: string) { const labels: Record<string, string> = { data: "明细", items: "记录", attempts: "获取记录", source: "数据来源", sources: "数据来源", query_time: "获取时间", data_success: "获取状态", data_quality: "数据质量", data_granularity: "数据粒度", count: "记录数量", periods: "报告期数", columns: "字段", error: "错误说明", warning: "提示", missing_dimensions: "缺失维度", available: "可用性" }; return labels[key] || key.replace(/_/g, " "); }
function formatSnapshotTime(value: unknown) { if (!value) return "未知"; return String(value).replace("T", " ").slice(0, 19); }
function CoveragePanel({ coverage }: { coverage: Record<string, any> }) { const sources = Object.values(coverage) as Array<Record<string, any>>; return <section className="coverage-panel"><div><h3>数据说明</h3><p>数据来源和获取时间用于核验本次研究，不代表实时行情。</p></div><div className="coverage-list">{sources.map((item, index) => { const status = String(item.status || (item.available ? item.quality || "available" : "failed")); const label = { available: "可用", partial: "部分可用", degraded: "降级可用", unverified: "未完成核验", failed: "获取失败" }[status] || status; return <span key={`${String(item.source)}-${index}`} className={status}><b>{status === "available" ? "●" : status === "failed" ? "○" : "◐"}</b>{String(item.label || item.source)}<small>{label} · {formatSnapshotTime(item.fetched_at)}</small>{item.error && <small className="failure-text">{String(item.error)}</small>}</span>; })}</div></section>; }

function ProcessWorkspace({ record, task }: Pick<Props, "record" | "task">) {
  if (!record) return <WorkspaceEmpty task={task} title="分析过程等待任务完成" text="五项独立研究、跨维度综合和风险审查会在这里集中展示。" />;
  const agents = Object.entries(record.agents_results || {});
  const discussion = (record.discussion_result && typeof record.discussion_result === "object") ? record.discussion_result as Record<string, any> : {};
  const decision = record.final_decision || {}; const gate = asObject(decision.risk_gate); const coverage = asObject(decision.research_coverage);
  const decisionState = asObject(discussion.decision_state || decision.decision_state);
  const thesisState = asObject(decisionState.thesis);
  const executionState = asObject(decisionState.execution);
  return <section className="workspace-report">
    <div className="report-section-title"><div><p className="eyebrow">RESEARCH REASONING</p><h3>五项研究过程</h3></div><span>{agents.length} 项研究观点</span></div>
    <div className="agent-report-list">{agents.map(([key, value]) => { const failed = Boolean(value?.error || value?.failed); return <details key={key} open={!failed}><summary><span className={`report-agent-dot ${failed ? "failed" : ""}`} />{String(value?.display_name || value?.agent_name || key)}<em>{failed ? "未完成" : value?.revised ? "已复核" : "已完成"}</em></summary><div className="agent-report-body"><p>{reportValue(value?.analysis || value)}</p><StructuredAgentResult agentKey={key} value={value?.structured_result} />{value?.position && <p className="subtle">研究立场：{String(value.position)}</p>}{value?.error && <small className="failure-text">{String(value.error)}</small>}</div></details>; })}</div>
    <div className="process-discussion">
      <div className="report-section-title"><h3>跨维度综合</h3><span>长期逻辑 · 短期执行 · 风险权限</span></div>
      <div className="conflict-list">
        <article className="conflict-card resolved"><header><strong>长期投资逻辑</strong><span>{decisionAxisLabel(String(thesisState.status || "uncertain"))}</span></header><p>{String(thesisState.reason || "长期逻辑仍需确认。")}</p></article>
        <article className="conflict-card resolved"><header><strong>短期执行条件</strong><span>{decisionAxisLabel(String(executionState.status || "uncertain"))}</span></header><p>{String(executionState.reason || "短期执行条件仍需确认。")}</p></article>
      </div>
      {discussion.consensus && <div className="discussion consensus-summary"><p><strong>综合状态：</strong>{reportValue(discussion.consensus.explanation)}</p></div>}
      <div className="discussion consensus-summary"><p><strong>独立风险审查：</strong>{String(gate.level || "unknown").toUpperCase()} · {gate.action_allowed ? "允许形成行动建议" : "不允许形成主动行动建议"}</p><p><strong>研究完整度：</strong>{coverageLabel(String(coverage.status || "limited"))}（{Math.round(Number(coverage.completeness || 0) * 100)}%）</p>{Array.isArray(gate.reasons) && gate.reasons.length > 0 && <p>{gate.reasons.map(reportValue).join("；")}</p>}</div>
    </div>
  </section>;
}

function decisionAxisLabel(value: string) { return ({ supported: "逻辑成立", weakened: "仍需验证", invalid: "逻辑受损", confirmed: "已确认", partial: "部分确认", not_confirmed: "未确认", uncertain: "信息不足" } as Record<string, string>)[value] || value; }

function ConclusionWorkspace({ record, task, onSaveRecord }: Pick<Props, "record" | "task" | "onSaveRecord">) {
  if (!record) return <WorkspaceEmpty task={task} title="最终结论等待分析结果" text="完成分析后会自动切换到这里，展示投资评级、价格区间、仓位和风险控制。" />;
  const decision = record.final_decision || {}; const actionPlan = Array.isArray(decision.action_plan) ? decision.action_plan : []; const coverage = asObject(decision.research_coverage);
  return <section className="workspace-report conclusion-workspace"><div className="report-heading"><div><p className="eyebrow">FINAL INVESTMENT CONCLUSION · #{record.id}</p><h2>{record.stock_name} <span>{record.symbol}</span></h2><p>{record.analysis_date} · {record.period} · 五项研究与独立风险审查已完成</p></div><div className="report-heading-actions"><strong className="report-rating">{formatValue(record.rating)}</strong>{record.is_saved ? <span className="saved-badge">已保存到研究档案</span> : <button className="secondary-button" onClick={onSaveRecord}>保存研究报告</button>}</div></div><section className="conclusion-summary"><div><span>研究状态</span><strong>{coverageLabel(String(coverage.status || "limited"))}</strong></div><p>{reportValue(decision.operation_advice)}</p><small>{reportValue(decision.rationale)}</small></section><div className="decision-grid">{decisionFields(decision).map(([label, value]) => <div className="decision-item" key={label}><span>{label}</span><strong>{reportValue(value)}</strong></div>)}</div>{actionPlan.length > 0 && <section className="action-plan"><div className="report-section-title"><h3>执行计划</h3><span>{decision.research_status === "action_eligible" ? "满足条件后再行动" : "当前不形成行动建议"}</span></div><ol>{actionPlan.map((item, index) => <li key={index}>{reportValue(item)}</li>)}</ol></section>}<div className="risk-section"><div className="report-section-title"><h3>风险审查</h3><span>执行前必须核对</span></div><p className="risk-copy">{reportValue(decision.risk_warning)}</p></div><FeedbackPanel recordId={record.id} /></section>;
}

const feedbackTags: Array<{ id: ResearchFeedbackTag; label: string }> = [
  { id: "incomplete_data", label: "数据不完整" },
  { id: "factual_error", label: "存在事实错误" },
  { id: "unclear_explanation", label: "解释不清晰" },
  { id: "low_actionability", label: "不够可执行" },
  { id: "other", label: "其他问题" },
];
const blankFeedback: ResearchFeedbackInput = { usefulness: 0, clarity: 0, trust: 0, issue_tags: [], comment: "" };

function FeedbackPanel({ recordId }: { recordId: number }) {
  const [feedback, setFeedback] = useState<ResearchFeedbackInput>(blankFeedback);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let active = true;
    setLoading(true); setMessage(""); setFeedback(blankFeedback);
    historyApi.feedback(recordId).then((saved) => {
      if (active) setFeedback({ usefulness: saved.usefulness, clarity: saved.clarity, trust: saved.trust, issue_tags: saved.issue_tags, comment: saved.comment });
    }).catch(() => undefined).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [recordId]);
  const setScore = (field: "usefulness" | "clarity" | "trust", value: number) => setFeedback((current) => ({ ...current, [field]: value }));
  const toggleTag = (tag: ResearchFeedbackTag) => setFeedback((current) => ({ ...current, issue_tags: current.issue_tags.includes(tag) ? current.issue_tags.filter((item) => item !== tag) : [...current.issue_tags, tag] }));
  const save = async () => {
    if (!feedback.usefulness || !feedback.clarity || !feedback.trust) { setMessage("请完成三项评分后再提交。"); return; }
    setSaving(true); setMessage("");
    try { await historyApi.saveFeedback(recordId, feedback); setMessage("已记录，将用于下一轮研究体验优化。"); }
    catch (reason) { setMessage(reason instanceof Error ? reason.message : "反馈提交失败，请稍后重试。"); }
    finally { setSaving(false); }
  };
  return <section className="feedback-panel" aria-label="研究体验反馈"><div><p className="eyebrow">RESEARCH QUALITY LOOP</p><h3>这份研究对你有帮助吗？</h3><p>评价报告的可用性、清晰度和证据可信度，不将主观反馈视作投资涨跌结果。</p></div>{loading ? <span className="subtle">读取已提交反馈…</span> : <div className="feedback-form">{(["usefulness", "clarity", "trust"] as const).map((field) => <div className="feedback-score" key={field}><span>{{ usefulness: "有用性", clarity: "清晰度", trust: "可信度" }[field]}</span><div>{[1, 2, 3, 4, 5].map((value) => <button type="button" key={value} className={feedback[field] >= value ? "selected" : ""} aria-label={`${field} ${value} 分`} aria-pressed={feedback[field] === value} onClick={() => setScore(field, value)}>★</button>)}</div></div>)}<div className="feedback-tags">{feedbackTags.map((tag) => <button type="button" key={tag.id} className={feedback.issue_tags.includes(tag.id) ? "selected" : ""} aria-pressed={feedback.issue_tags.includes(tag.id)} onClick={() => toggleTag(tag.id)}>{tag.label}</button>)}</div><label className="feedback-comment">补充建议（可选）<textarea value={feedback.comment} maxLength={500} placeholder="例如：希望明确某个结论的证据来源或触发条件" onChange={(event) => setFeedback((current) => ({ ...current, comment: event.target.value }))} /></label><div className="feedback-actions"><button type="button" className="secondary-button" disabled={saving} onClick={save}>{saving ? "提交中…" : "提交研究反馈"}</button>{message && <span role="status">{message}</span>}</div></div>}</section>;
}

function WorkspaceEmpty({ task, title, text }: { task?: AnalysisTask; title: string; text: string }) {
  const expired = task?.status === "completed" && !task.analysis_record_id && task.stage.includes("下一次研究开始时清理");
  return <section className="workspace-empty"><Panel title={expired ? "本次分析结果已被新研究替换" : title}><TaskPreview task={task} /><Empty text={expired ? "本次一次性分析已完成，但临时报告已在下一次研究开始时清理。请重新发起分析；如需长期保留，请在结果页点击“保存研究报告”。" : text} /></Panel></section>;
}

function reportValue(value: unknown) { return value === null || value === undefined || value === "" ? "—" : typeof value === "string" ? value : JSON.stringify(value, null, 2); }
function coverageLabel(status: string) { return ({ complete: "完整研究", limited: "受限研究", blocked: "风险阻断" } as Record<string, string>)[status] || "研究状态待确认"; }
function decisionFields(decision: Record<string, unknown>): Array<[string, unknown]> { return [["关注目标", decision.target_price], ["触发 / 建仓条件", decision.entry_range], ["上行处理", decision.take_profit], ["风险退出", decision.stop_loss], ["观察周期", decision.holding_period], ["建议仓位", decision.position_size], ["研究完整度", decision.research_coverage && `${Math.round(Number((decision.research_coverage as Record<string, unknown>).completeness || 0) * 100)}%`], ["研究置信度", decision.research_confidence ?? decision.confidence_level]]; }

export function AnalysisReport({ record }: { record: AnalysisRecord }) {
  const decision = record.final_decision || {}; const agents = Object.entries(record.agents_results || {});
  return <section className="analysis-report"><div className="report-heading"><div><p className="eyebrow">RESEARCH REPORT · #{record.id}</p><h2>{record.stock_name} <span>{record.symbol}</span></h2><p>{record.analysis_date} · {record.period} · 已完成多智能体协同分析</p></div><strong className="report-rating">{formatValue(record.rating)}</strong></div><div className="decision-grid">{decisionFields(decision).map(([label, value]) => <div className="decision-item" key={label}><span>{label}</span><strong>{reportValue(value)}</strong></div>)}</div><div className="report-section"><div className="report-section-title"><h3>行情与技术趋势</h3><span>按需获取最新历史行情</span></div><StockChart symbol={record.symbol} period={record.period} /></div><div className="report-section"><div className="report-section-title"><h3>分析师结论</h3><span>{agents.length} 个分析维度</span></div><div className="agent-report-list">{agents.map(([key, value]) => { const failed = Boolean(value?.error || value?.failed); return <details key={key} open={!failed}><summary><span className={`report-agent-dot ${failed ? "failed" : ""}`} />{String(value?.agent_name || key)}<em>{failed ? "未完成" : "已完成"}</em></summary><div className="agent-report-body"><p>{reportValue(value?.analysis || value)}</p>{value?.error && <small className="failure-text">{String(value.error)}</small>}</div></details>; })}</div></div><div className="report-section"><div className="report-section-title"><h3>团队讨论</h3><span>综合研判过程</span></div><details className="discussion" open><summary>查看团队讨论全文</summary><p>{reportValue(record.discussion_result)}</p></details></div><div className="report-section"><div className="report-section-title"><h3>风险提示</h3><span>最终决策中的风控说明</span></div><p className="risk-copy">{reportValue(decision.risk_warning)}</p></div></section>;
}
