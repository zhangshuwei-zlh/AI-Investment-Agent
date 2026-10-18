import { type FormEvent, useEffect, useState } from "react";

import { portfolioApi, type HoldingAlert, type HoldingReview, type HoldingReviewTask, type PortfolioStock, type PortfolioTask } from "../../shared/api/client";
import { Empty, Panel, PrimaryButton, TaskPreview } from "../../shared/ui";

const statusCopy: Record<HoldingReview["status"], string> = { stable: "保持跟踪", watch: "等待确认", caution: "需要复核" };
const price = (value?: number) => typeof value === "number" ? value.toFixed(2) : "—";
const money = (value?: number) => typeof value === "number" ? `¥${value.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "—";
const percent = (value?: number) => typeof value === "number" ? `${value >= 0 ? "+" : ""}${value.toFixed(2)}%` : "—";
const numeric = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? value : undefined;
const dimensionLabels: Record<string, string> = { fundamental: "基本面", news: "新闻事件", technical: "技术面", fund_flow: "资金面", market_sentiment: "市场情绪" };

export default function PortfolioPage({ stocks, task, busy, onSubmit, onRun, onRemove, onRefresh }: { stocks: PortfolioStock[]; task?: PortfolioTask; busy: string; onSubmit: (event: FormEvent<HTMLFormElement>) => void; onRun: () => void; onRemove: (id: number) => void; onRefresh: () => void }) {
  const [reviews, setReviews] = useState<Record<number, HoldingReview | undefined>>({});
  const [alerts, setAlerts] = useState<HoldingAlert[]>([]);
  const [reviewTasks, setReviewTasks] = useState<Record<number, HoldingReviewTask | undefined>>({});
  const taskPreview = task ? { ...task, symbol: "持仓组合", period: "1y", analysis_record_id: undefined } : undefined;
  const loadReviews = () => {
    void Promise.all(stocks.map(async (stock) => [stock.id, (await portfolioApi.reviews(stock.id))[0]] as const)).then((items) => setReviews(Object.fromEntries(items)));
    void portfolioApi.alerts().then(setAlerts).catch(() => undefined);
  };
  useEffect(() => { loadReviews(); }, [stocks.map((item) => item.id).join(",")]);
  useEffect(() => {
    const active = Object.values(reviewTasks).filter((item): item is HoldingReviewTask => Boolean(item && ["queued", "running"].includes(item.status)));
    if (!active.length) return;
    const timer = window.setInterval(() => {
      void Promise.all(active.map((current) => portfolioApi.getHoldingReviewTask(current.id))).then((next) => {
        setReviewTasks((previous) => ({ ...previous, ...Object.fromEntries(next.map((item) => [item.portfolio_stock_id, item])) }));
        if (next.some((item) => ["completed", "failed"].includes(item.status))) { loadReviews(); onRefresh(); }
      });
    }, 2000);
    return () => window.clearInterval(timer);
  }, [JSON.stringify(reviewTasks)]);
  const runReview = async (stockId: number) => {
    try {
      const next = await portfolioApi.submitHoldingReview(stockId);
      setReviewTasks((current) => ({ ...current, [stockId]: next }));
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "复盘任务创建失败");
    }
  };
  const completeHolding = async (event: FormEvent<HTMLFormElement>, stockId: number) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await portfolioApi.update(stockId, {
        opened_at: String(form.get("opened_at")), cost_price: Number(form.get("cost_price")), quantity: Number(form.get("quantity")), auto_monitor: true,
      });
      onRefresh();
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "持仓信息保存失败");
    }
  };

  return <>
    <Panel title="添加持仓" action={<span className="subtle">建仓日期、成本和数量只保存在本地</span>}><form className="compact-form holding-entry-form" onSubmit={onSubmit}>
        <input name="code" required placeholder="A 股代码，如 600519" />
        <input name="name" required placeholder="股票名称" />
        <input name="opened_at" required type="date" aria-label="建仓日期" />
        <input name="cost" required type="number" min="0.01" step="0.01" placeholder="建仓成本（元）" />
        <input name="quantity" required type="number" min="1" step="1" placeholder="持仓数量（股）" />
        <input name="note" placeholder="买入逻辑或特别关注点（可选）" />
        <label className="checkbox-field"><input name="auto_monitor" type="checkbox" defaultChecked /> 纳入日终 AI 盯仓</label>
        <PrimaryButton busy={busy === "portfolio"}>添加并开始盯仓</PrimaryButton>
      </form></Panel>
    {taskPreview ? <Panel title="全部持仓更新中" className="holding-task-panel"><TaskPreview task={taskPreview} /></Panel> : null}
    <Panel title="我的持仓与复盘" className="holding-main-panel" action={<span className="subtle">盯仓不执行交易，只提示需要复核的信号</span>}>
      {stocks.length ? <div className="holding-watch-list">{stocks.map((stock) => {
        const review = reviews[stock.id]; const currentTask = reviewTasks[stock.id]; const ready = Boolean(stock.opened_at && stock.cost_price && stock.quantity);
        const quantity = typeof stock.quantity === "number" ? stock.quantity : undefined;
        const costPrice = typeof stock.cost_price === "number" ? stock.cost_price : undefined;
        const currentPrice = review?.current_price;
        const totalCost = costPrice !== undefined && quantity !== undefined ? costPrice * quantity : undefined;
        const marketValue = currentPrice !== undefined && quantity !== undefined ? currentPrice * quantity : undefined;
        const floatingPnl = marketValue !== undefined && totalCost !== undefined ? marketValue - totalCost : undefined;
        const floatingPnlPercent = floatingPnl !== undefined && totalCost ? floatingPnl / totalCost * 100 : review?.pnl_percent;
        return <article className="holding-watch-card" key={stock.id}>
          <header><div><strong>{stock.name}</strong><span>{stock.code} · 建仓于 {stock.opened_at || "未补充"}</span></div><div className="holding-actions"><button className="text-button danger" onClick={() => onRemove(stock.id)}>删除</button>{ready ? <PrimaryButton busy={Boolean(currentTask && ["queued", "running"].includes(currentTask.status))} onClick={() => void runReview(stock.id)}>立即复盘</PrimaryButton> : null}</div></header>
          <div className="holding-baseline"><span>成本价 <b>{price(costPrice)} /股</b></span><span>当前价格 <b>{price(currentPrice)} /股</b></span><span>持仓数量 <b>{quantity ?? "—"} 股</b></span><span>备注 <b>{stock.note || "—"}</b></span></div>
          {review && <div className="holding-financials"><span>持仓总成本 <b>{money(totalCost)}</b></span><span>当前市值 <b>{money(marketValue)}</b></span><span className={floatingPnl !== undefined && floatingPnl < 0 ? "loss" : "profit"}>浮动盈亏 <b>{floatingPnl === undefined ? "—" : `${floatingPnl >= 0 ? "+" : "−"}${money(Math.abs(floatingPnl))}`}</b></span><span className={floatingPnlPercent !== undefined && floatingPnlPercent < 0 ? "loss" : "profit"}>收益率 <b>{percent(floatingPnlPercent)}</b></span></div>}
          {currentTask && ["queued", "running"].includes(currentTask.status) ? <div className="holding-review-progress"><b>{currentTask.progress}%</b><span>{currentTask.stage}</span></div> : review ? <div className={`holding-review ${review.status}`}><div className="holding-review-head"><b>{statusCopy[review.status]}</b><span>最新价 {price(review.current_price)} · 相对成本 {percent(review.pnl_percent)}</span></div><p>{review.summary}</p>{review.report?.price_trend && <p className="holding-trend"><b>股价趋势：</b>{String(review.report.price_trend.direction || "数据不足")} · 建仓以来 {percent(numeric(review.report.price_trend.change_since_entry_pct))} · 最大回撤 {percent(numeric(review.report.price_trend.max_drawdown_since_entry_pct))}</p>}<p className="holding-advice"><b>持仓观察：</b>{review.report?.holding_observation || review.if_held}</p>{review.report?.dimension_findings?.length ? <div className="holding-dimensions">{review.report.dimension_findings.map((item, index) => <span key={`${item.dimension}-${index}`}><b>{dimensionLabels[item.dimension || ""] || item.dimension || "维度"}</b>{item.finding}</span>)}</div> : null}{review.watch_signals.length ? <div className="watch-signals">{review.watch_signals.map((signal) => <span key={signal}>{signal}</span>)}</div> : null}<small>复盘于 {review.created_at} · {review.trigger_type === "end_of_day" ? "日终自动" : "手动发起"} · 数据状态 {review.data_quality}</small></div> : ready ? <Empty text="尚未复盘。首次复盘会建立这只持仓的分析基线。" /> : <form className="holding-complete-form" onSubmit={(event) => void completeHolding(event, stock.id)}><p>这条旧记录缺少盯仓基线。补齐后即可纳入日终复盘。</p><input required name="opened_at" type="date" aria-label="建仓日期" /><input required name="cost_price" type="number" min="0.01" step="0.01" placeholder="建仓成本" /><input required name="quantity" type="number" min="1" step="1" placeholder="持仓数量" /><PrimaryButton>保存并开启盯仓</PrimaryButton></form>}
        </article>;
      })}</div> : <Empty text="尚未添加持仓。录入建仓日期、成本和数量后，AI 才能基于你的真实持仓做复盘。" />}
    </Panel>
    {alerts.length ? <Panel title="近期盯仓预警"><div className="holding-alert-list">{alerts.slice(0, 8).map((alert) => <div className="holding-alert" key={alert.id}><b>{alert.title}</b><p>{alert.message}</p><small>{alert.created_at}</small></div>)}</div></Panel> : null}
  </>;
}
