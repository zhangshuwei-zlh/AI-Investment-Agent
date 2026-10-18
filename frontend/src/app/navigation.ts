import type { Selection, Strategy } from "../shared/api/client";

export type Page = "analysis" | "research-console" | "selection" | "strategy" | "portfolio" | "monitor" | "smart-monitor" | "history" | "settings";
export type NavItem = { page: Page; icon: string; label: string; target?: string };

export const selectionFallback: Selection[] = [
  { id: "low-price-bull", icon: "🐂", label: "低价擒牛", description: "低价高成长股票筛选", highlights: ["低价", "高增长", "沪深 A 股"] },
  { id: "small-cap", icon: "📊", label: "小市值策略", description: "小盘高成长股票筛选", highlights: ["市值", "营收", "净利"] },
  { id: "profit-growth", icon: "📈", label: "净利增长", description: "稳健成长股票筛选", highlights: ["成长", "净利", "成交额"] },
  { id: "value-stock", icon: "💎", label: "低估值策略", description: "价值投资股票筛选", highlights: ["PE", "PB", "股息"] },
];
export const strategyFallback: Strategy[] = [
  { id: "main-force", label: "主力选股", description: "资金流、行业与基本面综合选股" }, { id: "sector", label: "智策板块", description: "板块轮动与行业策略" },
  { id: "longhubang", label: "智瞰龙虎", description: "龙虎榜、游资与题材分析" }, { id: "news-flow", label: "新闻流量", description: "新闻热度、情绪与 AI 研判" },
  { id: "macro-analysis", label: "宏观分析", description: "宏观指标与行业映射" }, { id: "macro-cycle", label: "宏观周期", description: "康波长波与美林时钟" },
];
export const navGroups: Array<{ title: string; items: NavItem[] }> = [
  { title: "工作台", items: [{ page: "analysis", icon: "＋", label: "新对话" }, { page: "portfolio", icon: "◉", label: "AI 盯仓" }, { page: "research-console", icon: "◫", label: "研究运行后台" }] },
];
