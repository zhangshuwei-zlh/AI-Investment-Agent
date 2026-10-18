export type ResearchMode = "quick_scan" | "standard" | "long_term";
export type AnalysisTask = {
  id: number; symbol: string; period: string; research_mode?: ResearchMode; research_context?: Record<string, unknown>; status: string; stage: string; progress: number;
  error?: string; analysis_record_id?: number; delivery_status?: string; delivered_at?: string;
  trace_event_count?: number; created_at?: string; updated_at?: string;
};
export type ResearchRouteStatus = "task_created" | "clarification" | "redirect" | "unsupported" | "answer";
export type ResearchEntity = { mention: string; symbol: string; name: string; exchange: string; canonical_id: string; asset_type: string };
export type ResearchWorkflow = { key: string; label: string; description: string; enabled_analysts: Record<string, boolean>; required_skills: string[]; optional_skills: string[] };
export type ResearchRouteResult = {
  status: ResearchRouteStatus; intent: string; sub_intent: string; message: string; entity?: ResearchEntity;
  workflow?: ResearchWorkflow; missing_information: string[]; reason: string; sub_intents: string[];
  requested_dimensions: string[]; requested_capabilities: string[]; router_mode: string; task?: AnalysisTask;
};
export type ResearchQueryResult = ResearchRouteResult & {
  // 单任务时也会返回一项；保留根字段是为了兼容已有调用方。
  routes?: ResearchRouteResult[];
  tasks?: AnalysisTask[];
  profile_memory_updated?: boolean;
  session_id?: string;
};
export type ResearchConversationTurn = { role: "user" | "assistant"; content: string };
export type ResearchSource = { id: string; source: string; description: string; reference: string; fetched_at: string; data_period?: string; quality: string };
export type ResearchReportDimension = {
  key: string; title: string; subtitle: string; analyst: string; status: string; position: string; data_quality: string;
  conclusion: string; analyst_type?: string; result?: Record<string, unknown>; structured_result?: Record<string, unknown>; sources: ResearchSource[];
};
export type ResearchReport = {
  kind: "research_report"; task_id: number; analysis_record_id?: number | null; title: string; generated_at: string;
  summary: { conclusion: string; rating: string; scope: string };
  guidance?: { stance: string; summary: string; if_unheld: string; if_held: string; watch_signals: string[] };
  dimensions: ResearchReportDimension[];
  risk_and_gaps: { risks: string[]; gaps: string[] };
};
export type ConversationMessage = {
  id: number; session_id: string; role: "user" | "assistant"; content: string;
  route_snapshot: Record<string, unknown>; created_at: string;
};
export type ConversationSession = {
  id: string; title: string; recent_confirmed_security?: string | null;
  pending_clarification?: string | null; last_intent?: string | null;
  summary: string; status: string; created_at: string; updated_at: string;
  messages?: ConversationMessage[];
};
export type AnalysisTraceEvent = {
  id: number; task_id: number; phase: string; event_type: string; actor?: string; status: string; title: string; payload: Record<string, unknown>; created_at: string;
};
export type PortfolioStock = {
  id: number; code: string; name: string; cost_price?: number; quantity?: number; note?: string; auto_monitor: boolean; opened_at?: string;
};
export type HoldingReview = {
  id: number; portfolio_stock_id: number; review_date: string; trigger_type: string; status: "stable" | "watch" | "caution";
  current_price?: number; pnl_percent?: number; summary: string; if_held: string; watch_signals: string[];
  analysis_record_id?: number; data_quality: string; created_at: string;
  report?: { price_trend?: Record<string, unknown>; dimension_findings?: Array<{ dimension?: string; finding?: string }>; holding_recommendation?: string; holding_observation?: string; };
};
export type HoldingReviewTask = { id: number; portfolio_stock_id: number; trigger_type: string; status: string; stage: string; progress: number; review_id?: number; error?: string };
export type HoldingAlert = { id: number; portfolio_stock_id: number; review_id?: number; level: string; title: string; message: string; is_read: number; created_at: string };
export type Monitor = {
  id: number; symbol: string; name: string; rating: string; current_price?: number; entry_range: { min: number; max: number };
  take_profit?: number; stop_loss?: number; notification_enabled: boolean; check_interval: number; last_checked?: string;
};
export type RecordSummary = { id: number; symbol: string; stock_name: string; analysis_date: string; period: string; rating: string; created_at?: string; is_saved: boolean };
export type AnalysisRecord = RecordSummary & {
  stock_info: Record<string, unknown>;
  agents_results: Record<string, Record<string, any>>;
  discussion_result: unknown;
  final_decision: Record<string, unknown>;
  data_snapshot: Record<string, any>;
};
export type ResearchFeedbackTag = "incomplete_data" | "factual_error" | "unclear_explanation" | "low_actionability" | "other";
export type ResearchFeedback = {
  analysis_record_id: number; usefulness: number; clarity: number; trust: number; issue_tags: ResearchFeedbackTag[]; comment: string; created_at: string; updated_at: string;
};
export type ResearchFeedbackInput = Pick<ResearchFeedback, "usefulness" | "clarity" | "trust" | "issue_tags" | "comment">;
export type StockChartPoint = { date: string; open?: number; high?: number; low?: number; close: number; volume?: number; ma5?: number; ma20?: number };
export type StockChart = { symbol: string; period: string; points: StockChartPoint[] };
export type Strategy = { id: string; label: string; description: string };
export type Selection = { id: string; label: string; icon: string; description: string; highlights: string[] };
export type SelectionResult = { success: boolean; message: string; selection_id: string; items: Array<Record<string, unknown>> };
export type MonitorNotification = { id: number; symbol: string; name: string; type: string; message: string; triggered_at: string; sent: boolean };
export type MonitoringRuntime = { monitored_stock_count: number; pending_notification_count: number; monitoring_active: boolean };
export type PortfolioTask = { id: number; status: string; stage: string; progress: number; total: number; completed: number; succeeded: number; failed: number; error?: string };

const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
const headers = () => ({ "Content-Type": "application/json", ...(import.meta.env.VITE_API_KEY ? { "X-API-Key": import.meta.env.VITE_API_KEY } : {}) });

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const url = `${base}${path}`;
  let response: Response;
  try {
    response = await fetch(url, { ...init, headers: { ...headers(), ...init.headers } });
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    throw new Error(`无法连接后端接口 ${url}：${reason}`);
  }
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new Error(detail || `接口请求失败：${response.status} ${response.statusText}`);
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export const submitAnalysis = (symbol: string, selectedModel?: string) => api<AnalysisTask>("/api/v1/analysis/tasks", {
  // 单股前端统一发起投前研究；research_mode 保留在 API 中仅用于旧客户端兼容。
  method: "POST", body: JSON.stringify({ symbol, research_mode: "standard", selected_model: selectedModel || undefined, enabled_analysts: { technical: true, fundamental: true, fund_flow: true, risk: true, sentiment: true, news: true } }),
});
export const analysisApi = {
  list: (activeOnly = false, limit = 20) => api<AnalysisTask[]>("/api/v1/analysis/tasks?active_only=" + activeOnly + "&limit=" + limit),
  get: (taskId: number) => api<AnalysisTask>(`/api/v1/analysis/tasks/${taskId}`),
  trace: (taskId: number) => api<AnalysisTraceEvent[]>(`/api/v1/analysis/tasks/${taskId}/trace`),
  chart: (symbol: string, period: string) => api<StockChart>(`/api/v1/analysis/charts/${encodeURIComponent(symbol)}?period=${encodeURIComponent(period)}`),
};
export const researchAssistantApi = {
  createSession: (title = "投资研究会话") => api<ConversationSession>("/api/v1/research/sessions", { method: "POST", body: JSON.stringify({ title }) }),
  listSessions: (limit = 40) => api<ConversationSession[]>(`/api/v1/research/sessions?limit=${limit}`),
  deleteSession: (sessionId: string) => api<void>(`/api/v1/research/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" }),
  getSession: (sessionId: string) => api<ConversationSession>(`/api/v1/research/sessions/${encodeURIComponent(sessionId)}`),
  query: (query: string, selectedModel?: string, contextSymbol?: string, conversationHistory: ResearchConversationTurn[] = [], sessionId?: string) => api<ResearchQueryResult>("/api/v1/research/query", {
    method: "POST",
    body: JSON.stringify({ query, selected_model: selectedModel || undefined, context_symbol: contextSymbol || undefined, conversation_history: conversationHistory, session_id: sessionId || undefined }),
  }),
};

export const portfolioApi = {
  list: () => api<PortfolioStock[]>("/api/v1/portfolio/stocks"),
  create: (body: Partial<PortfolioStock>) => api<PortfolioStock>("/api/v1/portfolio/stocks", { method: "POST", body: JSON.stringify(body) }),
  update: (id: number, body: Partial<PortfolioStock>) => api<PortfolioStock>(`/api/v1/portfolio/stocks/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  remove: (id: number) => api<void>(`/api/v1/portfolio/stocks/${id}`, { method: "DELETE" }),
  submitTask: () => api<PortfolioTask>("/api/v1/portfolio/analysis-tasks", { method: "POST", body: JSON.stringify({ mode: "parallel", period: "1y", max_workers: 3, sync_monitor: true }) }),
  reviews: (stockId: number) => api<HoldingReview[]>(`/api/v1/portfolio/stocks/${stockId}/holding-reviews`),
  alerts: () => api<HoldingAlert[]>("/api/v1/portfolio/holding-alerts"),
  submitHoldingReview: (stockId: number) => api<HoldingReviewTask>(`/api/v1/portfolio/stocks/${stockId}/holding-reviews`, { method: "POST" }),
  getHoldingReviewTask: (taskId: number) => api<HoldingReviewTask>(`/api/v1/portfolio/holding-review-tasks/${taskId}`),
};

type MonitorCreate = { symbol: string; name: string; rating: string; entry_range: { min: number; max: number }; take_profit?: number; stop_loss?: number; check_interval: number; notification_enabled: boolean; quant_enabled: boolean };
export const monitorApi = {
  list: () => api<Monitor[]>("/api/v1/monitors"),
  create: (body: MonitorCreate) => api<Monitor>("/api/v1/monitors", { method: "POST", body: JSON.stringify(body) }),
  remove: (id: number) => api<void>(`/api/v1/monitors/${id}`, { method: "DELETE" }),
  refresh: (id: number) => api<Monitor>(`/api/v1/monitors/${id}/refresh`, { method: "POST" }),
  runtime: () => api<MonitoringRuntime>("/api/v1/monitoring/runtime"),
  notifications: () => api<MonitorNotification[]>("/api/v1/monitoring/notifications?limit=8"),
  start: () => api<MonitoringRuntime>("/api/v1/monitoring/start", { method: "POST" }),
  stop: () => api<MonitoringRuntime>("/api/v1/monitoring/stop", { method: "POST" }),
  quantStatus: () => api<Record<string, unknown>>("/api/v1/monitoring/quant/status"),
};

export const historyApi = {
  list: () => api<RecordSummary[]>("/api/v1/analysis/records"),
  get: (id: number) => api<AnalysisRecord>(`/api/v1/analysis/records/${id}`),
  save: (id: number) => api<AnalysisRecord>(`/api/v1/analysis/records/${id}/save`, { method: "POST" }),
  feedback: (id: number) => api<ResearchFeedback>(`/api/v1/analysis/records/${id}/feedback`),
  saveFeedback: (id: number, body: ResearchFeedbackInput) => api<ResearchFeedback>(`/api/v1/analysis/records/${id}/feedback`, { method: "PUT", body: JSON.stringify(body) }),
};
export const strategyApi = {
  list: () => api<Strategy[]>("/api/v1/strategies"),
  run: (id: string, body: { model?: string; options?: Record<string, unknown> } = {}) => api<Record<string, unknown>>(`/api/v1/strategies/${id}/run`, { method: "POST", body: JSON.stringify(body) }),
};
export const selectionApi = {
  list: () => api<Selection[]>("/api/v1/selections"),
  run: (id: string, top_n: number) => api<SelectionResult>(`/api/v1/selections/${id}/run`, { method: "POST", body: JSON.stringify({ top_n }) }),
};
