import type { MonitoringRuntime } from "../../shared/api/client";

export default function SmartMonitorPage({ runtime, onGoMonitor }: { runtime?: MonitoringRuntime; onGoMonitor: () => void }) {
  return <>
    <section className="page-lead"><span>AI TRADING ASSISTANT</span><h1>AI 盯盘</h1><p>面向行情、技术指标和风险事件的辅助决策工作台。</p></section>
    <div className="smart-hero"><div><span className="smart-badge">AI</span><h2>交易决策需要数据先行</h2><p>AI 盯盘依赖行情数据源、实时监控服务和 MiniQMT 连接。当前版本仅提供受控监控，模拟模式不会自动下单。</p><button className="primary-button" onClick={onGoMonitor}>前往实时监测</button></div><div className="decision-card"><p>系统状态</p><strong>{runtime?.monitoring_active ? "监控服务在线" : "等待启动"}</strong><span>监测标的 {runtime?.monitored_stock_count ?? 0} 只</span><hr /><p>安全原则</p><small>AI 仅提供辅助判断，不自动执行真实交易。</small></div></div>
    <div className="three-cards"><section className="panel"><h3>行情快照</h3><p className="settings-copy">等待接入实时数据流。</p></section><section className="panel"><h3>技术指标</h3><p className="settings-copy">均线、动量、波动率。</p></section><section className="panel"><h3>风险决策</h3><p className="settings-copy">T+1 约束与仓位控制。</p></section></div>
  </>;
}
