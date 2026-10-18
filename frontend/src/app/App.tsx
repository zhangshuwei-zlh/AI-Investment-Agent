import { useCallback, useEffect, useState } from "react";

import AnalysisPage from "../features/analysis/AnalysisPage";
import ResearchConsolePage from "../features/analysis/ResearchConsolePage";
import HistoryPage from "../features/history/HistoryPage";
import MonitorPage from "../features/monitoring/MonitorPage";
import SmartMonitorPage from "../features/monitoring/SmartMonitorPage";
import PortfolioPage from "../features/portfolio/PortfolioPage";
import SelectionPage from "../features/selection/SelectionPage";
import SettingsPage from "../features/settings/SettingsPage";
import StrategyPage from "../features/strategy/StrategyPage";
import MainForcePage from "../features/strategy/MainForcePage";
import { navGroups, selectionFallback, strategyFallback, type NavItem } from "./navigation";
import { useDashboard } from "./useDashboard";
import { researchAssistantApi, type ConversationSession } from "../shared/api/client";
import "../styles.css";

export default function App() {
  const { state: s, actions: a } = useDashboard();
  const [conversationKey, setConversationKey] = useState(0);
  const [sessions, setSessions] = useState<ConversationSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | undefined>(() => localStorage.getItem("aiagents-stock.research-session-id") || undefined);

  const loadSessions = useCallback(() => researchAssistantApi.listSessions().then(setSessions).catch(() => undefined), []);
  useEffect(() => { loadSessions(); }, []);

  const handleSessionReady = useCallback((session: ConversationSession) => {
    setActiveSessionId(session.id);
    setSessions((current) => current.some((item) => item.id === session.id) ? current : [session, ...current]);
  }, []);

  const selectSession = (sessionId: string) => {
    localStorage.setItem("aiagents-stock.research-session-id", sessionId);
    setActiveSessionId(sessionId);
    setConversationKey((current) => current + 1);
    a.setPage("analysis");
  };
  const createConversation = async () => {
    try {
      const session = await researchAssistantApi.createSession("新对话");
      setSessions((current) => [session, ...current]);
      selectSession(session.id);
    } catch {
      a.setError("新对话创建失败，请稍后重试。");
    }
  };
  const deleteConversation = async (sessionId: string) => {
    if (!window.confirm("删除后将无法恢复该会话及其消息，确定删除吗？")) return;
    try {
      await researchAssistantApi.deleteSession(sessionId);
      setSessions((current) => current.filter((session) => session.id !== sessionId));
      if (activeSessionId === sessionId) {
        localStorage.removeItem("aiagents-stock.research-session-id");
        setActiveSessionId(undefined);
        a.setPage("analysis");
      }
    } catch {
      a.setError("会话删除失败，请稍后重试。");
    }
  };
  const handleNavigation = (item: NavItem) => {
    if (item.page === "analysis") { void createConversation(); return; }
    a.go(item);
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">AI</div>
          <div><strong>智投AI</strong><span>多智能体分析平台</span></div>
        </div>
        <nav>
          {navGroups.map((group) => (
            <div className="nav-group" key={group.title}>
              <p>{group.title}</p>
              {group.items.map((item) => (
                <button
                  key={`${item.page}-${item.target || item.label}`}
                  className={`nav-item ${s.page === item.page && ((!item.target) || item.target === s.selectionId || item.target === s.strategyId) ? "active" : ""}`}
                  onClick={() => handleNavigation(item)}
                >
                  <i>{item.icon}</i>{item.label}
                </button>
              ))}
            </div>
          ))}
        </nav>
        <section className="chat-history" aria-label="聊天记录">
          <p>聊天记录</p>
          <div className="chat-history-list">
            {sessions.length ? sessions.map((session) => <div className="chat-history-item" key={session.id}><button type="button" className={`chat-history-session ${s.page === "analysis" && session.id === activeSessionId ? "active" : ""}`} onClick={() => selectSession(session.id)}><span>{session.title || "新对话"}</span></button><button type="button" className="chat-delete" aria-label={`删除会话：${session.title || "新对话"}`} title="删除会话" onClick={() => void deleteConversation(session.id)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M9 7l1-2h4l1 2m-9 0 1 13h10l1-13" /></svg></button></div>) : <small className="chat-history-empty">还没有历史会话</small>}
          </div>
        </section>
        <div className="sidebar-bottom">
          <div className="status-dot" />
          <span>{s.runtime?.monitoring_active ? "监控服务运行中" : "本地开发环境"}</span>
        </div>
      </aside>

      <main className="content">
        {s.error && (
          <div className="notice error-notice">
            <span>!</span>
            <div><strong>请求未完成</strong><p>{s.error}</p></div>
            <button onClick={() => a.setError("")}>关闭</button>
          </div>
        )}
        {s.page === "analysis" && (activeSessionId ? <AnalysisPage conversationKey={conversationKey} sessionId={activeSessionId} onSessionReady={handleSessionReady} onConversationActivity={loadSessions} symbol={s.symbol} setSymbol={a.setSymbol} model={s.model} setModel={a.setModel} task={s.task} record={s.analysisRecord} route={s.researchRoute} busy={s.busy === "analysis"} onRun={a.runAnalysis} onRouteQuery={a.runResearchQuery} onSaveRecord={a.saveAnalysisRecord} /> : <section className="conversation-empty"><div><span>✦</span><h1>开始一段新对话</h1><p>新建会话后，即可进行独立的投资研究。</p><button type="button" className="primary-button" onClick={() => void createConversation()}>新对话</button></div></section>)}
        {s.page === "research-console" && <ResearchConsolePage />}
        {s.page === "selection" && <SelectionPage selection={s.selections.find((item) => item.id === s.selectionId) || selectionFallback[0]} result={s.selectionResult} busy={s.busy === "selection"} onRun={a.runSelection} />}
        {s.page === "strategy" && s.strategyId === "main-force" && <MainForcePage model={s.model} setModel={a.setModel} result={s.strategyResult} busy={s.busy === "strategy"} onRun={a.runStrategy} />}
        {s.page === "strategy" && s.strategyId !== "main-force" && <StrategyPage strategy={s.strategies.find((item) => item.id === s.strategyId) || strategyFallback[0]} model={s.model} setModel={a.setModel} result={s.strategyResult} busy={s.busy === "strategy"} onRun={a.runStrategy} />}
        {s.page === "portfolio" && <PortfolioPage stocks={s.portfolio} task={s.portfolioTask} busy={s.busy} onSubmit={a.submitPortfolio} onRun={a.submitPortfolioTask} onRemove={a.removePortfolio} onRefresh={a.load} />}
        {s.page === "monitor" && <MonitorPage monitors={s.monitors} notifications={s.notifications} runtime={s.runtime} busy={s.busy} onSubmit={a.submitMonitor} onControl={a.monitorControl} onRefresh={a.refreshMonitor} onRemove={a.removeMonitor} />}
        {s.page === "smart-monitor" && <SmartMonitorPage runtime={s.runtime} onGoMonitor={() => a.setPage("monitor")} />}
        {s.page === "history" && <HistoryPage records={s.records} />}
        {s.page === "settings" && <SettingsPage />}
      </main>
    </div>
  );
}
