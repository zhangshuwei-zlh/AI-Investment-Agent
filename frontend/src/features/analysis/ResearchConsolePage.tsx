import { useEffect, useMemo, useState } from "react";

import { analysisApi, type AnalysisTask, type AnalysisTraceEvent } from "../../shared/api/client";
import { Empty, Panel } from "../../shared/ui";
import "./research-console.css";

type NodeId = "intent_router" | "technical" | "fundamental" | "fund_flow" | "market_sentiment" | "news" | "synthesis" | "final_report";
type DetailTab = "prompt" | "rules" | "output";
type ResearchNode = { id: NodeId; title: string; subtitle: string; events: AnalysisTraceEvent[]; status: string; modelBacked: boolean };

const ANALYSTS: Array<{ id: Exclude<NodeId, "intent_router" | "synthesis" | "final_report">; title: string; subtitle: string }> = [
  { id: "fundamental", title: "基本面分析师", subtitle: "财务质量、经营趋势与现金流" },
  { id: "technical", title: "技术分析师", subtitle: "价格结构、趋势与量价确认" },
  { id: "fund_flow", title: "资金面分析师", subtitle: "资金流、流动性与量价确认" },
  { id: "market_sentiment", title: "市场情绪分析师", subtitle: "A 股市场情绪与拥挤度" },
  { id: "news", title: "新闻事件分析师", subtitle: "公告、新闻与预期影响" },
];

export default function ResearchConsolePage() {
  const [tasks, setTasks] = useState<AnalysisTask[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<number>();
  const [events, setEvents] = useState<AnalysisTraceEvent[]>([]);
  const [selectedNodeId, setSelectedNodeId] = useState<NodeId>();
  const [detailTab, setDetailTab] = useState<DetailTab>("prompt");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadTasks = () => analysisApi.list(false, 30).then((next) => {
    setTasks(next);
    setSelectedTaskId((current) => current && next.some((item) => item.id === current) ? current : (next.find((item) => Number(item.trace_event_count || 0) > 0) || next[0])?.id);
  }).catch((reason) => setError(reason instanceof Error ? reason.message : "任务列表读取失败"));
  useEffect(() => { loadTasks(); }, []);
  useEffect(() => {
    if (!selectedTaskId) { setEvents([]); setLoading(false); return; }
    setLoading(true); setError("");
    analysisApi.trace(selectedTaskId).then(setEvents).catch((reason) => setError(reason instanceof Error ? reason.message : "研究 Trace 读取失败")).finally(() => setLoading(false));
  }, [selectedTaskId]);
  const selectedTask = tasks.find((item) => item.id === selectedTaskId);
  useEffect(() => {
    if (!selectedTask || !["queued", "running"].includes(selectedTask.status)) return;
    const timer = window.setInterval(() => { loadTasks(); selectedTaskId && analysisApi.trace(selectedTaskId).then(setEvents).catch(() => undefined); }, 2000);
    return () => window.clearInterval(timer);
  }, [selectedTask?.status, selectedTaskId]);

  const nodes = useMemo(() => buildNodes(events), [events]);
  useEffect(() => {
    setSelectedNodeId((current) => current && nodes.some((node) => node.id === current) ? current : nodes[0]?.id);
    setDetailTab("prompt");
  }, [nodes]);
  const selectedNode = nodes.find((node) => node.id === selectedNodeId);

  return <section className="research-console">
    <div className="console-layout">
      <Panel title="研究任务" className="trace-task-list">{tasks.length ? <div className="trace-runs">{tasks.map((task) => <button type="button" key={task.id} className={task.id === selectedTaskId ? "active" : ""} onClick={() => setSelectedTaskId(task.id)}><span className={`trace-status ${task.status}`} /><div><strong>{task.symbol === "CN_A_SHARE_MARKET" ? "A 股市场" : task.symbol}</strong><small>任务 #{task.id} · {task.status === "completed" ? "已完成" : task.status === "failed" ? "失败" : task.stage}</small></div><em>{task.progress}%</em></button>)}</div> : <Empty text="尚无研究任务。" />}</Panel>
      <section className="trace-workspace">
        <Panel title={selectedTask ? `${selectedTask.symbol} · 研究节点` : "研究节点"} action={<button type="button" className="text-button" onClick={() => { loadTasks(); selectedTaskId && analysisApi.trace(selectedTaskId).then(setEvents).catch(() => undefined); }}>刷新</button>}>
          {loading ? <div className="trace-loading">正在读取节点回放…</div> : error ? <div className="trace-error">{error}</div> : nodes.length ? <div className="research-node-list">{nodes.map((node) => <button type="button" className={`research-node ${node.id === selectedNode?.id ? "active" : ""}`} key={node.id} onClick={() => setSelectedNodeId(node.id)}><span className={`node-status ${node.status}`} /><div><strong>{node.title}</strong><small>{node.subtitle}</small></div><em>{node.modelBacked ? "LLM" : "规则"}</em></button>)}</div> : <Empty text="该任务没有可回放的模型节点。请重新发起研究。" />}
        </Panel>
        <Panel title={selectedNode?.title || "节点详情"} className="trace-detail">
          {selectedNode ? <NodeDetail node={selectedNode} tab={detailTab} onTabChange={setDetailTab} /> : <Empty text="选择一个研究节点，查看 Prompt、后端规则和模型输出。" />}
        </Panel>
      </section>
    </div>
  </section>;
}

function buildNodes(events: AnalysisTraceEvent[]): ResearchNode[] {
  const nodes: ResearchNode[] = [];
  const intentEvents = events.filter((event) => event.actor === "intent_router" || event.phase === "任务路由");
  if (intentEvents.length) nodes.push(makeNode("intent_router", "意图识别", "主意图规则与单股研究路由", intentEvents, false));
  for (const analyst of ANALYSTS) {
    const analystEvents = events.filter((event) => event.actor === analyst.id);
    if (analystEvents.length) nodes.push(makeNode(analyst.id, analyst.title, analyst.subtitle, analystEvents, true));
  }
  const synthesisEvents = events.filter((event) => event.actor === "decision_state_builder" || event.phase === "综合状态" || event.actor === "risk_gate");
  if (synthesisEvents.length) nodes.push(makeNode("synthesis", "跨维度综合", "代码规则组合长期逻辑、短期执行和风险权限", synthesisEvents, false));
  const finalReportEvents = events.filter((event) => ["final_report_analyst", "final_report_composer"].includes(event.actor || ""));
  if (finalReportEvents.length) nodes.push(makeNode("final_report", "最终报告分析师", "在后端状态和风险边界内生成解释性报告", finalReportEvents, true));
  return nodes;
}

function makeNode(id: NodeId, title: string, subtitle: string, events: AnalysisTraceEvent[], modelBacked: boolean): ResearchNode {
  return { id, title, subtitle, events, modelBacked, status: events.some((event) => event.status === "failed") ? "failed" : "completed" };
}

function NodeDetail({ node, tab, onTabChange }: { node: ResearchNode; tab: DetailTab; onTabChange: (tab: DetailTab) => void }) {
  const views = nodeViews(node);
  const labels: Array<{ id: DetailTab; label: string }> = [{ id: "prompt", label: "Prompt" }, { id: "rules", label: "后端规则" }, { id: "output", label: "模型输出" }];
  return <><p className="node-description">{node.subtitle}</p><nav className="node-tabs">{labels.map((item) => <button type="button" key={item.id} className={tab === item.id ? "active" : ""} onClick={() => onTabChange(item.id)}>{item.label}</button>)}</nav><div className="node-panel"><p className="node-panel-hint">{views[tab].hint}</p><pre className={`node-text ${tab === "output" ? "output" : ""}`}>{views[tab].text}</pre></div></>;
}

function nodeViews(node: ResearchNode): Record<DetailTab, { hint: string; text: string }> {
  const promptEvents = node.events.filter((event) => event.event_type === "model_prompt");
  const responseEvents = node.events.filter((event) => event.event_type === "model_response");
  const contexts = node.events.filter((event) => event.event_type === "agent_context");
  const ruleHits = node.events.filter((event) => event.event_type === "rule_hit");
  const reports = node.events.filter((event) => event.event_type === "agent_report" || event.event_type === "workflow_selected" || event.event_type === "debate_plan" || event.event_type === "debate_round");
  const latestPrompt = promptEvents.at(-1);
  const promptText = latestPrompt ? promptForDisplay(latestPrompt.payload) : node.id === "intent_router"
    ? "本次主意图由后端规则确定，未调用大模型。\n\n单股投前研究进入子意图识别后，才会按需调用结构化输出模型。"
    : "本节点本次没有实际模型调用。";
  const runtimeRules = latestPrompt ? runtimeRulesForDisplay(latestPrompt.payload) : [];
  const ruleText = [
    ...runtimeRules,
    contexts.length ? `【工具与数据契约】\n${JSON.stringify(contexts.map((event) => event.payload), null, 2)}` : "",
    ruleHits.length ? `【本次命中规则】\n${JSON.stringify(ruleHits.map((event) => ({ title: event.title, payload: event.payload })), null, 2)}` : "",
    node.id === "intent_router" ? `【本次路由结果】\n${JSON.stringify(reports.map((event) => event.payload), null, 2)}` : "",
  ].filter(Boolean).join("\n\n");
  const outputText = node.id === "intent_router"
    ? JSON.stringify(reports.map((event) => event.payload), null, 2)
    : [
      ...responseEvents.map((event) => String(event.payload.response || "")),
      reports.length ? `【后端校验后的结构化结果】\n${JSON.stringify(reports.map((event) => event.payload), null, 2)}` : "",
    ].filter(Boolean).join("\n\n---\n\n");
  return {
    prompt: { hint: node.id === "intent_router" ? "本次未向大模型发送意图识别 Prompt。" : "实际发送给模型的完整业务 Prompt（system 与 user 模板渲染结果）；不包含后端运行时约束。", text: promptText },
    rules: { hint: "后端在调用前施加的工具权限、数据质量约束、结构化输出契约及命中规则。", text: ruleText || "本节点没有额外的运行时规则记录。" },
    output: { hint: node.id === "intent_router" ? "路由器输出的结构化任务描述。" : "模型原始返回，以及后端校验后的结构化结果。", text: outputText || "本节点没有可展示的模型输出。" },
  };
}

function promptForDisplay(payload: Record<string, unknown>) {
  const messages = Array.isArray(payload.messages) ? payload.messages : [];
  const businessMessages = messages.filter((message) => !isRuntimeSystemMessage(message));
  const name = typeof payload.prompt_name === "string" ? payload.prompt_name : "未记录";
  const rendered = businessMessages.map((message) => {
    if (!message || typeof message !== "object") return "";
    const item = message as Record<string, unknown>;
    const role = item.role === "system" ? "System Prompt" : "User Prompt（模板渲染后）";
    const content = typeof item.content === "string" ? item.content.trim() : "";
    return content ? `【${role}】\n${content}` : "";
  }).filter(Boolean).join("\n\n---\n\n");
  return `模板：${name}\n\n${rendered || "未记录业务 Prompt 正文。"}`;
}

function runtimeRulesForDisplay(payload: Record<string, unknown>) {
  const messages = Array.isArray(payload.messages) ? payload.messages : [];
  return messages.filter(isRuntimeSystemMessage).map((message) => typeof message === "object" && message ? (message as Record<string, unknown>).content : message);
}

function isRuntimeSystemMessage(message: unknown) {
  if (!message || typeof message !== "object") return false;
  const item = message as Record<string, unknown>;
  return item.role === "system" && typeof item.content === "string" && (item.content.includes("运行时") || item.content.includes("受控的定向质询"));
}
