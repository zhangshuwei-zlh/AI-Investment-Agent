import { useState } from "react";

import type { Selection, SelectionResult } from "../../shared/api/client";
import { DataTable, Empty, PageLead, Panel, PrimaryButton } from "../../shared/ui";

export default function SelectionPage({ selection, result, busy, onRun }: { selection: Selection; result?: SelectionResult; busy: boolean; onRun: (topN: number) => void }) {
  const [topN, setTopN] = useState(10); const columns = result?.items.length ? Object.keys(result.items[0]).slice(0, 8) : [];
  return <><PageLead eyebrow="STOCK SCREENING" title={`${selection.icon} ${selection.label}`} text={selection.description}><div className="lead-actions"><label>输出数量<select value={topN} onChange={(event) => setTopN(Number(event.target.value))}>{[5, 10, 20, 30].map((value) => <option value={value} key={value}>{value} 只</option>)}</select></label><PrimaryButton busy={busy} onClick={() => onRun(topN)}>运行选股</PrimaryButton></div></PageLead><div className="strategy-hero"><div><span className="hero-icon">{selection.icon}</span><h3>策略筛选条件</h3><p>结果直接来自配置的数据源。若数据源未登录或网络不可用，系统会返回明确的失败原因。</p></div><div className="tag-list">{selection.highlights.map((item) => <span key={item}>{item}</span>)}</div></div>{result ? <Panel title={result.success ? "选股结果" : "本次选股未完成"} action={<span className={result.success ? "success-text" : "failure-text"}>{result.message}</span>}>{result.items.length ? <DataTable rows={result.items} columns={columns} /> : <Empty text={result.message} />}</Panel> : <Empty text="设置输出数量后运行策略，结果会在这里以可筛选表格展示。" />}</>;
}
