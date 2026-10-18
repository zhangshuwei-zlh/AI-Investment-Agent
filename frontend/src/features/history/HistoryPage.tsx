import { useState } from "react";

import { historyApi, type AnalysisRecord, type RecordSummary } from "../../shared/api/client";
import { DataTable, Empty, PageLead, Panel } from "../../shared/ui";
import { AnalysisReport } from "../analysis/AnalysisPage";

export default function HistoryPage({ records }: { records: RecordSummary[] }) {
  const [selected, setSelected] = useState<AnalysisRecord>(); const [loading, setLoading] = useState(false);
  const openRecord = async (id: number) => { setLoading(true); try { setSelected(await historyApi.get(id)); } catch (reason) { window.alert(reason instanceof Error ? reason.message : "分析报告读取失败"); } finally { setLoading(false); } };
  return <><PageLead eyebrow="RESEARCH ARCHIVE" title="分析历史" text="查看单股多智能体分析的留存记录，并持续对比研究结论。" /><Panel title="历史研究记录" action={<span className="subtle">共 {records.length} 条</span>}>{records.length ? <DataTable rows={records as unknown as Array<Record<string, unknown>>} columns={["symbol", "stock_name", "analysis_date", "period", "rating"]} action={(row) => <button className="text-button" onClick={() => openRecord(Number(row.id))}>{loading ? "读取中…" : "查看报告"}</button>} /> : <Empty text="暂无历史分析记录。" />}</Panel>{selected && <AnalysisReport record={selected} />}</>;
}
