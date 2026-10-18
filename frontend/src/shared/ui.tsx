import type { ReactNode } from "react";

import type { AnalysisTask } from "./api/client";

export function formatValue(value: unknown) { return value === null || value === undefined || value === "" ? "—" : String(value); }
export function PageLead({ eyebrow, title, text, children }: { eyebrow: string; title: string; text: string; children?: ReactNode }) { return <section className="page-lead"><div><p className="eyebrow">{eyebrow}</p><h2>{title}</h2><p>{text}</p></div>{children}</section>; }
export function Panel({ title, action, children, className = "" }: { title?: string; action?: ReactNode; children: ReactNode; className?: string }) { return <section className={`panel ${className}`}>{title && <div className="panel-head"><h3>{title}</h3>{action}</div>}{children}</section>; }
export function Metric({ label, value, note, tone = "blue" }: { label: string; value: string | number; note: string; tone?: string }) { return <div className="metric"><div className={`metric-icon ${tone}`}>◈</div><div><p>{label}</p><strong>{value}</strong><span>{note}</span></div></div>; }
export function PrimaryButton({ children, busy, onClick, disabled = false }: { children: ReactNode; busy?: boolean; onClick?: () => void; disabled?: boolean }) { return <button className="primary-button" disabled={busy || disabled} onClick={onClick}>{busy ? "正在处理…" : children}</button>; }
export function TaskPreview({ task }: { task?: AnalysisTask }) {
  if (!task) return <div className="empty-mini">尚未创建分析任务<br /><small>提交后可在此跟踪进度</small></div>;
  const status = ({ queued: "排队等待", running: "正在分析", completed: "已完成", failed: "分析失败", cancelled: "已合并" } as Record<string, string>)[task.status] || task.status;
  const phase = task.status === "running" && task.progress >= 96 ? "最终报告生成" : task.status === "running" && task.progress >= 88 ? "跨维度综合" : task.status === "running" && task.progress >= 58 ? "独立分析" : "数据准备";
  const subject = task.symbol === "CN_A_SHARE_MARKET" ? "A 股市场" : task.symbol;
  return <div className="task-preview"><div><span className={`task-state ${task.status}`} /> <strong>{subject}</strong><small>{task.stage}</small></div><progress value={task.progress} max="100" /><p>{task.progress}% · {status}{task.status === "running" ? ` · ${phase}` : ""}{task.error ? ` · ${task.error}` : ""}</p></div>;
}
export function DataTable({ rows, columns, action }: { rows: Array<Record<string, unknown>>; columns: string[]; action?: (row: Record<string, unknown>) => ReactNode }) { return <div className="table-wrap"><table><thead><tr>{columns.map((column) => <th key={column}>{column.replaceAll("_", " ")}</th>)}{action && <th>操作</th>}</tr></thead><tbody>{rows.map((row, index) => <tr key={String(row.id ?? row.code ?? index)}>{columns.map((column) => <td key={column}>{formatValue(row[column])}</td>)}{action && <td className="table-actions">{action(row)}</td>}</tr>)}</tbody></table></div>; }
export function JsonResult({ value }: { value: Record<string, unknown> }) { const summary = value.summary || value.error || value.message || "已返回结构化分析结果"; return <div className="json-result"><div className="result-summary"><span>✦</span><p>{String(summary).slice(0, 600)}</p></div><details><summary>查看完整结构化结果</summary><pre>{JSON.stringify(value, null, 2)}</pre></details></div>; }
export function Empty({ text }: { text: string }) { return <div className="empty"><span>◌</span><p>{text}</p></div>; }
