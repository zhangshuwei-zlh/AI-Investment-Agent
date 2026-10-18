import { type FormEvent, useEffect, useMemo, useState } from "react";

import { analysisApi, api, historyApi, monitorApi, portfolioApi, researchAssistantApi, selectionApi, strategyApi, submitAnalysis, type AnalysisRecord, type AnalysisTask, type Monitor, type MonitorNotification, type MonitoringRuntime, type PortfolioStock, type PortfolioTask, type RecordSummary, type ResearchConversationTurn, type ResearchQueryResult, type Selection, type SelectionResult, type Strategy } from "../shared/api/client";
import { type NavItem, type Page, selectionFallback, strategyFallback } from "./navigation";

const taskKey = "aiagents-stock.active-task";
const messageOf = (error: unknown, fallback: string) => error instanceof Error ? error.message : fallback;
function restoreTask(): AnalysisTask | undefined { try { const saved = localStorage.getItem(taskKey); return saved ? JSON.parse(saved) as AnalysisTask : undefined; } catch { localStorage.removeItem(taskKey); return undefined; } }
const mergedTargetId = (task?: AnalysisTask) => {
  const match = task?.error?.match(/任务 #(\d+)/);
  return match ? Number(match[1]) : undefined;
};
const hasTemporaryResult = (task: AnalysisTask) => task.status === "completed" && Boolean(task.analysis_record_id);
const isClearedTemporaryResult = (task: AnalysisTask) => task.status === "completed" && !task.analysis_record_id && task.stage.includes("下一次研究开始时清理");

export function useDashboard() {
  const [page, setPage] = useState<Page>("analysis"); const [selectionId, setSelectionId] = useState("low-price-bull"); const [strategyId, setStrategyId] = useState("main-force"); const [symbol, setSymbol] = useState("600519"); const [model, setModel] = useState("");
  const [task, setTask] = useState<AnalysisTask | undefined>(restoreTask); const [analysisRecord, setAnalysisRecord] = useState<AnalysisRecord>(); const [researchRoute, setResearchRoute] = useState<ResearchQueryResult>(); const [portfolio, setPortfolio] = useState<PortfolioStock[]>([]); const [monitors, setMonitors] = useState<Monitor[]>([]); const [records, setRecords] = useState<RecordSummary[]>([]); const [notifications, setNotifications] = useState<MonitorNotification[]>([]); const [runtime, setRuntime] = useState<MonitoringRuntime>(); const [selections, setSelections] = useState<Selection[]>(selectionFallback); const [strategies, setStrategies] = useState<Strategy[]>(strategyFallback); const [selectionResult, setSelectionResult] = useState<SelectionResult>(); const [strategyResult, setStrategyResult] = useState<Record<string, unknown>>(); const [portfolioTask, setPortfolioTask] = useState<PortfolioTask>(); const [error, setError] = useState(""); const [busy, setBusy] = useState("");
  const load = () => { portfolioApi.list().then(setPortfolio).catch((reason) => setError(messageOf(reason, "持仓加载失败"))); monitorApi.list().then(setMonitors).catch((reason) => setError(messageOf(reason, "监控加载失败"))); monitorApi.notifications().then(setNotifications).catch(() => undefined); monitorApi.runtime().then(setRuntime).catch(() => undefined); historyApi.list().then(setRecords).catch((reason) => setError(messageOf(reason, "历史加载失败"))); selectionApi.list().then(setSelections).catch(() => undefined); strategyApi.list().then(setStrategies).catch(() => undefined); };
  useEffect(load, []);
  useEffect(() => {
    // 页面刷新后既要恢复进行中任务，也要恢复当前尚未被下一次研究替换的报告。
    // 被合并的重复任务则必须跳转到它指向的真实任务。
    // 只保留进行中任务或仍带结果的完成任务。
    // 已在下一次研究开始时被清理的报告若仍盲目沿用 localStorage，
    // 页面会持续请求一个不存在的记录，无法恢复当前可用的研究结果。
    if (task && (["queued", "running"].includes(task.status) || hasTemporaryResult(task) || isClearedTemporaryResult(task))) return;
    const targetId = mergedTargetId(task);
    const restore = (next?: AnalysisTask) => {
      if (!next) { setTask(undefined); setAnalysisRecord(undefined); localStorage.removeItem(taskKey); return; }
      setTask(next);
      localStorage.setItem(taskKey, JSON.stringify(next));
    };
    if (targetId) {
      api<AnalysisTask>(`/api/v1/analysis/tasks/${targetId}`).then(restore).catch(() => undefined);
      return;
    }
    analysisApi.list(false, 20).then((tasks) => {
      restore(tasks.find((item) => ["queued", "running"].includes(item.status)) || tasks.find(hasTemporaryResult) || tasks.find(isClearedTemporaryResult));
    }).catch(() => undefined);
  }, [task?.status]);
  useEffect(() => { if (!task || !["queued", "running"].includes(task.status)) return; localStorage.setItem(taskKey, JSON.stringify(task)); const timer = window.setInterval(() => api<AnalysisTask>(`/api/v1/analysis/tasks/${task.id}`).then(setTask).catch((reason) => setError(messageOf(reason, "任务状态读取失败"))), 2000); return () => window.clearInterval(timer); }, [task]);
  useEffect(() => {
    if (!task?.analysis_record_id) { setAnalysisRecord(undefined); return; }
    historyApi.get(task.analysis_record_id).then(setAnalysisRecord).catch((reason) => {
      const message = messageOf(reason, "分析报告读取失败");
      if (message.includes("不存在") || message.includes("404")) {
        const expired = { ...task, analysis_record_id: undefined, stage: "分析完成（已在下一次研究开始时清理）" };
        setTask(expired); setAnalysisRecord(undefined); localStorage.setItem(taskKey, JSON.stringify(expired));
        return;
      }
      setError(message);
    });
  }, [task?.analysis_record_id]);
  const go = (item: NavItem) => { setPage(item.page); if (item.page === "selection" && item.target) setSelectionId(item.target); if (item.page === "strategy" && item.target) setStrategyId(item.target); };
  const runAnalysis = async () => { setBusy("analysis"); setAnalysisRecord(undefined); try { const next = await submitAnalysis(symbol.trim(), model.trim()); setTask(next); localStorage.setItem(taskKey, JSON.stringify(next)); setPage("analysis"); } catch (reason) { setError(messageOf(reason, "提交分析失败")); } finally { setBusy(""); } };
  const runResearchQuery = async (query: string, conversationHistory: ResearchConversationTurn[] = [], contextSymbol?: string, sessionId?: string) => {
    setBusy("analysis"); setAnalysisRecord(undefined);
    try {
      const routed = await researchAssistantApi.query(query, model.trim(), contextSymbol, conversationHistory, sessionId);
      setResearchRoute(routed);
      if (routed.entity?.symbol) setSymbol(routed.entity.symbol);
      if (routed.task) { setTask(routed.task); localStorage.setItem(taskKey, JSON.stringify(routed.task)); }
      setPage("analysis");
      return routed;
    } catch (reason) { setError(messageOf(reason, "研究请求理解失败")); throw reason; }
    finally { setBusy(""); }
  };
  const runSelection = async (topN: number) => { setBusy("selection"); setSelectionResult(undefined); try { setSelectionResult(await selectionApi.run(selectionId, topN)); } catch (reason) { setError(messageOf(reason, "选股运行失败")); } finally { setBusy(""); } };
  const runStrategy = async (options: Record<string, unknown> = {}) => { setBusy("strategy"); setStrategyResult(undefined); try { setStrategyResult(await strategyApi.run(strategyId, { ...(model.trim() ? { model: model.trim() } : {}), options })); } catch (reason) { setError(messageOf(reason, "策略运行失败")); } finally { setBusy(""); } };
  const submitPortfolio = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    // React 的 currentTarget 只在同步事件回调期间可靠。跨过 await 后再次读取
    // event.currentTarget 可能得到 null，因此必须先保存真实的表单元素。
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setBusy("portfolio");
    setError("");
    try {
      const created = await portfolioApi.create({
        code: String(form.get("code")),
        name: String(form.get("name")),
        opened_at: String(form.get("opened_at") || "") || undefined,
        cost_price: Number(form.get("cost")) || undefined,
        quantity: Number(form.get("quantity")) || undefined,
        note: String(form.get("note") || ""),
        auto_monitor: form.get("auto_monitor") === "on",
      });
      // 先将服务端返回结果写入页面，再清空表单和刷新其他关联数据。这样即使
      // 后续的非关键 UI 操作失败，也不会把已经成功的创建显示成失败。
      setPortfolio((current) => [created, ...current.filter((item) => item.id !== created.id)]);
      formElement.reset();
      load();
    } catch (reason) {
      // 创建请求有可能已经在服务端完成，而客户端只在后续步骤失败；同时，
      // 重复股票会由服务端拒绝。两种情况下都重新拉取列表，保证页面和后端一致。
      load();
      setError(messageOf(reason, "新增持仓失败"));
    } finally {
      setBusy("");
    }
  };
  const submitMonitor = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setBusy("monitor");
    setError("");
    try {
      const created = await monitorApi.create({
        symbol: String(form.get("symbol")),
        name: String(form.get("name")),
        rating: "买入",
        entry_range: { min: Number(form.get("min")), max: Number(form.get("max")) },
        take_profit: Number(form.get("tp")) || undefined,
        stop_loss: Number(form.get("sl")) || undefined,
        check_interval: 30,
        notification_enabled: true,
        quant_enabled: false,
      });
      setMonitors((current) => [created, ...current.filter((item) => item.id !== created.id)]);
      formElement.reset();
      load();
    } catch (reason) {
      setError(messageOf(reason, "添加监控失败"));
    } finally {
      setBusy("");
    }
  };
  const submitPortfolioTask = async () => { setBusy("portfolio-task"); try { setPortfolioTask(await portfolioApi.submitTask()); } catch (reason) { setError(messageOf(reason, "提交持仓分析失败")); } finally { setBusy(""); } };
  const monitorControl = async (action: "start" | "stop") => { setBusy(`monitor-${action}`); try { setRuntime(await monitorApi[action]()); } catch (reason) { setError(messageOf(reason, "监控服务操作失败")); } finally { setBusy(""); } };
  const activeTitle = useMemo(() => page === "selection" ? selections.find((item) => item.id === selectionId)?.label || "选股策略" : page === "strategy" ? strategies.find((item) => item.id === strategyId)?.label || "策略分析" : ({ analysis: "股票分析", "research-console": "研究运行后台", portfolio: "持仓分析", monitor: "实时监测", "smart-monitor": "AI 盯盘", history: "历史记录", settings: "环境配置" } as Record<string, string>)[page], [page, selectionId, strategyId, selections, strategies]);
  const removePortfolio = async (id: number) => { try { await portfolioApi.remove(id); load(); } catch (reason) { setError(messageOf(reason, "删除持仓失败")); } };
  const saveAnalysisRecord = async () => { if (!analysisRecord) return; try { setAnalysisRecord(await historyApi.save(analysisRecord.id)); load(); } catch (reason) { setError(messageOf(reason, "保存研究报告失败")); } };
  const refreshMonitor = async (id: number) => { try { await monitorApi.refresh(id); load(); } catch (reason) { setError(messageOf(reason, "刷新行情失败")); } };
  const removeMonitor = async (id: number) => { try { await monitorApi.remove(id); load(); } catch (reason) { setError(messageOf(reason, "删除监控失败")); } };
  return { state: { page, selectionId, strategyId, symbol, period: "1y", model, task, analysisRecord, researchRoute, portfolio, monitors, records, notifications, runtime, selections, strategies, selectionResult, strategyResult, portfolioTask, error, busy, activeTitle }, actions: { setPage, setSymbol, setModel, setError, load, go, runAnalysis, runResearchQuery, runSelection, runStrategy, submitPortfolio, submitMonitor, submitPortfolioTask, monitorControl, removePortfolio, refreshMonitor, removeMonitor, saveAnalysisRecord } };
}
