import type { Strategy } from "../../shared/api/client";
import { Empty, JsonResult, PageLead, Panel, PrimaryButton } from "../../shared/ui";

export default function StrategyPage({ strategy, model, setModel, result, busy, onRun }: { strategy: Strategy; model: string; setModel: (value: string) => void; result?: Record<string, unknown>; busy: boolean; onRun: () => void }) {
  return <><PageLead eyebrow="AI STRATEGY RESEARCH" title={strategy.label} text={strategy.description}><div className="lead-actions"><label>推理模型（可选）<input value={model} onChange={(event) => setModel(event.target.value)} placeholder="使用默认模型" /></label><PrimaryButton busy={busy} onClick={onRun}>运行分析</PrimaryButton></div></PageLead><div className="strategy-layout"><Panel className="strategy-intro"><div className="radar"><span>AI</span></div><h3>研究工作流</h3><p>聚合公开市场数据、专题数据源和多智能体推理，生成结构化投资研究结论。</p><div className="workflow-steps"><span>01 数据准备</span><span>02 专业分析</span><span>03 综合研判</span></div></Panel><Panel title="分析输出" className="result-panel">{result ? <JsonResult value={result} /> : <Empty text="点击“运行分析”后，这里将展示研究摘要、推荐标的、风险提示和原始结构化结果。" />}</Panel></div></>;
}
