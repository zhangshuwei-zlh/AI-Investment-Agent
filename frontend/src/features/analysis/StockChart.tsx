import { useEffect, useMemo, useState } from "react";

import { analysisApi, type StockChart } from "../../shared/api/client";
import "./stock-chart.css";

type Props = { symbol: string; period: string; chart?: StockChart };
type ChartState = { chart?: StockChart; error?: string; loading: boolean };

const width = 1000;
const priceHeight = 260;
const volumeTop = 292;
const chartHeight = 390;
const chartCache = new Map<string, StockChart>();

export default function StockChart({ symbol, period, chart }: Props) {
  const [state, setState] = useState<ChartState>({ loading: true });
  useEffect(() => {
    let cancelled = false;
    if (chart) {
      setState({ chart, loading: false });
      return () => { cancelled = true; };
    }
    const cacheKey = `${symbol.trim().toUpperCase()}:${period}`;
    const cached = chartCache.get(cacheKey);
    if (cached) {
      setState({ chart: cached, loading: false });
      return () => { cancelled = true; };
    }
    setState({ loading: true });
    analysisApi.chart(symbol, period)
      .then((chart) => {
        chartCache.set(cacheKey, chart);
        if (!cancelled) setState({ chart, loading: false });
      })
      .catch((error: unknown) => { if (!cancelled) setState({ error: error instanceof Error ? error.message : "行情图表加载失败", loading: false }); });
    return () => { cancelled = true; };
  }, [symbol, period, chart]);

  const geometry = useMemo(() => {
    const points = state.chart?.points || [];
    const values = points.flatMap((point) => [point.low, point.high, point.close].filter((value): value is number => typeof value === "number"));
    const minimum = Math.min(...values); const maximum = Math.max(...values); const padding = Math.max((maximum - minimum) * 0.08, maximum * 0.002, 0.01);
    const low = minimum - padding; const high = maximum + padding; const span = Math.max(high - low, 0.01); const volumeMax = Math.max(...points.map((point) => point.volume || 0), 1);
    const x = (index: number) => points.length < 2 ? width / 2 : 28 + index * (width - 56) / (points.length - 1);
    const y = (value: number) => 18 + (high - value) / span * (priceHeight - 34);
    const line = (field: "ma5" | "ma20") => points.map((point, index) => point[field] === undefined ? "" : `${x(index)},${y(point[field]!)}`).filter(Boolean).join(" ");
    return { points, x, y, low, high, volumeMax, ma5: line("ma5"), ma20: line("ma20") };
  }, [state.chart]);

  if (state.loading) return <div className="chart-state">正在加载行情图表…</div>;
  if (state.error || !geometry.points.length) return <div className="chart-state chart-error">{state.error || "暂无可展示的行情图表"}</div>;
  const { points, x, y, low, high, volumeMax, ma5, ma20 } = geometry;
  const candleWidth = Math.max(2, Math.min(8, (width - 56) / points.length * 0.65));
  const labels = [high, (high * 2 + low) / 3, (high + low * 2) / 3, low];
  return <div className="stock-chart"><div className="chart-legend"><span className="candle-legend">K 线</span><span className="ma5">MA5</span><span className="ma20">MA20</span><small>最近 {points.length} 个交易日 · {state.chart?.period}</small></div><svg viewBox={`0 0 ${width} ${chartHeight}`} role="img" aria-label={`${symbol} K 线和成交量图表`}><g className="chart-grid">{labels.map((value) => <g key={value}><line x1="28" x2={width - 28} y1={y(value)} y2={y(value)} /><text x={width - 24} y={y(value) + 4}>{value.toFixed(2)}</text></g>)}</g>{ma20 && <polyline className="chart-line ma20-line" points={ma20} />}{ma5 && <polyline className="chart-line ma5-line" points={ma5} />}{points.map((point, index) => { const open = point.open ?? point.close; const highValue = point.high ?? Math.max(open, point.close); const lowValue = point.low ?? Math.min(open, point.close); const rising = point.close >= open; const bodyTop = Math.min(y(open), y(point.close)); return <g key={point.date}><line className={`wick ${rising ? "rising" : "falling"}`} x1={x(index)} x2={x(index)} y1={y(highValue)} y2={y(lowValue)} /><rect className={`candle ${rising ? "rising" : "falling"}`} x={x(index) - candleWidth / 2} y={bodyTop} width={candleWidth} height={Math.max(1.5, Math.abs(y(open) - y(point.close)))} /></g>; })}<line className="volume-baseline" x1="28" x2={width - 28} y1={volumeTop + 70} y2={volumeTop + 70} />{points.map((point, index) => { const open = point.open ?? point.close; const rising = point.close >= open; const barHeight = (point.volume || 0) / volumeMax * 65; return <rect key={`${point.date}-volume`} className={`volume-bar ${rising ? "rising" : "falling"}`} x={x(index) - candleWidth / 2} y={volumeTop + 70 - barHeight} width={candleWidth} height={barHeight} />; })}<text className="volume-label" x="28" y={volumeTop + 12}>成交量</text><text className="date-label" x="28" y={chartHeight - 10}>{points[0].date}</text><text className="date-label" x={width - 28} y={chartHeight - 10} textAnchor="end">{points[points.length - 1].date}</text></svg></div>;
}
