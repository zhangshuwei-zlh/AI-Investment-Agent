import { useState } from "react";

import { DataTable, Empty, Metric, PageLead, Panel, PrimaryButton } from "../../shared/ui";
import "./main-force-workspace.css";

type MainForceResult = {
  success?: boolean;
  total_stocks?: number;
  filtered_stocks?: number;
  final_recommendations?: Array<Record<string, unknown>>;
  candidates?: Array<Record<string, unknown>>;
  analyst_reports?: Record<string, unknown>;
  params?: Record<string, unknown>;
  error?: string;
};

type Props = {
  model: string;
  setModel: (value: string) => void;
  result?: Record<string, unknown>;
  busy: boolean;
  onRun: (options?: Record<string, unknown>) => void;
};

const reportLabels: Record<string, string> = {
  fund_flow: "资金流向分析",
  industry: "行业板块分析",
  fundamental: "财务基本面分析",
};

export default function MainForcePage({ model, setModel, result, busy, onRun }: Props) {
  const [daysAgo, setDaysAgo] = useState("90");
  const [startDate, setStartDate] = useState("");
  const [finalN, setFinalN] = useState("5");
  const [maxChange, setMaxChange] = useState("30");
  const [minMarketCap, setMinMarketCap] = useState("50");
  const [maxMarketCap, setMaxMarketCap] = useState("5000");
  const data = result as MainForceResult | undefined;
  const recommendations = data?.final_recommendations || [];
  const candidates = data?.candidates || [];
  const candidateColumns = candidates.length ? Object.keys(candidates[0]).slice(0, 8) : [];

  const run = () => {
    const date = startDate ? new Date(`${startDate}T00:00:00`) : undefined;
    onRun({
      start_date: date && !Number.isNaN(date.getTime()) ? `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日` : undefined,
      days_ago: startDate ? undefined : Number(daysAgo),
      final_n: Number(finalN),
      max_range_change: Number(maxChange),
      min_market_cap: Number(minMarketCap),
      max_market_cap: Number(maxMarketCap),
    });
  };

  return <>
    <PageLead eyebrow="MAIN FORCE SCREENING" title="主力选股" text="从主力资金净流入、涨幅、市值和基本面中筛选候选池，再由分析师团队精选优质标的。" />
    <section className="main-force-config panel">
      <div className="main-force-config-head">
        <div><h3>筛选条件</h3><p>系统先获取主力资金净流入前 100 名，再进行规则筛选和 AI 综合研判。</p></div>
        <PrimaryButton busy={busy} onClick={run}>🚀 开始主力选股</PrimaryButton>
      </div>
      <div className="main-force-fields">
        <label>资金统计周期<select value={daysAgo} disabled={Boolean(startDate)} onChange={(event) => setDaysAgo(event.target.value)}><option value="90">最近 3 个月</option><option value="180">最近 6 个月</option><option value="365">最近 1 年</option></select></label>
        <label>自定义开始日期<input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} /></label>
        <label>最终精选数量<select value={finalN} onChange={(event) => setFinalN(event.target.value)}>{[3, 5, 8, 10].map((value) => <option value={value} key={value}>{value} 只</option>)}</select></label>
        <label>最大区间涨幅 (%)<input type="number" min="5" max="200" step="5" value={maxChange} onChange={(event) => setMaxChange(event.target.value)} /></label>
        <label>最小市值 (亿)<input type="number" min="10" step="10" value={minMarketCap} onChange={(event) => setMinMarketCap(event.target.value)} /></label>
        <label>最大市值 (亿)<input type="number" min="50" step="100" value={maxMarketCap} onChange={(event) => setMaxMarketCap(event.target.value)} /></label>
        <label className="main-force-model">推理模型（可选）<input value={model} onChange={(event) => setModel(event.target.value)} placeholder="使用环境默认模型" /></label>
      </div>
    </section>

    {!data && <Panel title="运行结果"><Empty text="设置筛选条件后开始运行，系统会返回候选池、精选推荐和三类分析师报告。" /></Panel>}
    {data && <MainForceResultView data={data} recommendations={recommendations} candidates={candidates} candidateColumns={candidateColumns} />}
  </>;
}

function MainForceResultView({ data, recommendations, candidates, candidateColumns }: { data: MainForceResult; recommendations: Array<Record<string, unknown>>; candidates: Array<Record<string, unknown>>; candidateColumns: string[] }) {
  if (!data.success) return <Panel title="本次选股未完成"><div className="main-force-error">{data.error || "数据源或分析流程未返回成功结果。"}</div></Panel>;
  return <div className="main-force-results">
    <div className="metrics-row"><Metric label="获取股票数" value={data.total_stocks || 0} note="主力资金候选池" /><Metric label="筛选后" value={data.filtered_stocks || 0} note="符合规则的股票" tone="purple" /><Metric label="最终推荐" value={recommendations.length} note="AI 综合精选" tone="green" /></div>
    <Panel title="精选推荐" action={<span className="success-text">已完成综合研判</span>}>
      {recommendations.length ? <div className="main-force-recommendations">{recommendations.map((item, index) => <RecommendationCard item={item} index={index} key={`${String(item.symbol || item.code)}-${index}`} />)}</div> : <Empty text="本次没有生成最终推荐。" />}
    </Panel>
    {data.analyst_reports && <Panel title="分析师报告"><div className="main-force-reports">{Object.entries(data.analyst_reports).map(([key, value]) => <details key={key}><summary>{reportLabels[key] || key}<span>查看报告</span></summary><p>{displayValue(value)}</p></details>)}</div></Panel>}
    <Panel title="候选股票列表" action={<span className="subtle">筛选后 {candidates.length} 只</span>}>{candidates.length && candidateColumns.length ? <DataTable rows={candidates} columns={candidateColumns} /> : <Empty text="没有可展示的候选股票列表。" />}</Panel>
  </div>;
}

function RecommendationCard({ item, index }: { item: Record<string, unknown>; index: number }) {
  const reasons = Array.isArray(item.reasons) ? item.reasons : item.reasons ? [item.reasons] : [];
  return <article className="main-force-recommendation"><div className="recommendation-rank">第 {Number(item.rank || index + 1)} 名</div><h3>{displayValue(item.name || "未命名股票")} <span>{displayValue(item.symbol)}</span></h3><p className="recommendation-highlight">{displayValue(item.highlights || "主力资金持续关注")}</p>{reasons.length ? <ul>{reasons.map((reason, reasonIndex) => <li key={reasonIndex}>{displayValue(reason)}</li>)}</ul> : null}<div className="recommendation-footer"><span>建议仓位：{displayValue(item.position)}</span><span>投资周期：{displayValue(item.investment_period)}</span></div><p className="recommendation-risk">风险：{displayValue(item.risks || "需关注后续走势")}</p></article>;
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  return typeof value === "string" ? value : JSON.stringify(value);
}
