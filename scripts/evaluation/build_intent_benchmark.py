"""Generate the frozen 100-query router benchmark with balanced categories."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def single_expected(status: str, intent: str, sub_intents: list[str], workflow: str | None, entity: str | None) -> dict:
    return {"status": status, "intent": intent, "sub_intents": sub_intents, "workflow": workflow, "entity": entity}


def research(sub_intent: str, workflow: str, entity: str) -> dict:
    return single_expected("task_created", "investment_research", [sub_intent], workflow, entity)


def build() -> list[dict]:
    rows: list[dict] = []

    def add_single(category: str, queries: list[str], expected: dict, *, inherited_symbol: str | None = None, history: list[dict] | None = None) -> None:
        for query in queries:
            rows.append({"case_type": "single_task", "category": category, "query": query, "inherited_symbol": inherited_symbol, "conversation_history": history or [], "expected": expected.copy()})

    def add_multi(query: str, tasks: list[dict]) -> None:
        normalized_tasks = []
        for task in tasks:
            item = dict(task)
            item.setdefault("sub_intents", ["comprehensive_research"] if item.get("intent") == "investment_research" else [])
            normalized_tasks.append(item)
        rows.append({"case_type": "multi_task", "category": "mixed_intent", "query": query, "inherited_symbol": None, "conversation_history": [], "expected_tasks": normalized_tasks})

    entities = ["600519", "600519", "600519", "300750", "000858", "000001", "300750", "002594", "300059", "601012", "601318", "601899", "601012", "002594", "000001", "300750", "000858", "600519", "300059", "601899"]
    add_single("stock_research", ["帮我分析一下贵州茅台", "研究 600519", "请做一份茅台的完整研究", "看看宁德时代这只股票", "我想了解五粮液股票", "帮我研究平安银行", "分析 300750", "请研究比亚迪", "我最近在关注东方财富", "对隆基绿能做个综合分析", "请全面研究中国平安", "帮我看看紫金矿业", "研究一下 601012", "给我一份比亚迪综合报告", "分析平安银行这只股票", "想了解宁德时代整体情况", "研究 000858", "看看贵州茅台后续怎么样", "帮我完整分析东方财富", "请对 601899 做研究"], research("comprehensive_research", "full_stock_research", "600519"))
    for row, entity in zip(rows[-20:], entities): row["expected"]["entity"] = entity

    groups = [
        (["茅台的基本面如何", "宁德时代业绩怎么样", "五粮液盈利能力好吗", "平安银行现金流怎么样", "比亚迪财报质量如何"], "company_quality", "fundamental_quality", ["600519", "300750", "000858", "000001", "002594"]),
        (["茅台买入时机怎么样", "宁德时代什么价位可以关注", "五粮液技术上能介入吗", "比亚迪趋势怎么样", "平安银行现在能买吗"], "entry_assessment", "entry_timing", ["600519", "300750", "000858", "002594", "000001"]),
        (["茅台最近公告有什么影响", "宁德时代最新新闻影响大吗", "五粮液最近有什么事件", "比亚迪解禁消息有什么影响", "中国平安处罚事件影响大吗"], "event_impact", "event_impact", ["600519", "300750", "000858", "002594", "601318"]),
        (["茅台现在市场情绪怎么样", "宁德时代资金面如何", "五粮液换手率和资金流怎么样", "比亚迪最近资金流向如何", "东方财富交易情绪如何"], "trading_sentiment", "stock_sentiment", ["600519", "300750", "000858", "002594", "300059"]),
    ]
    for queries, sub_intent, workflow, group_entities in groups:
        add_single("single_stock_subintent", queries, research(sub_intent, workflow, group_entities[0]))
        for row, entity in zip(rows[-5:], group_entities): row["expected"]["entity"] = entity

    followups = [("它是不是跌到可以关注的位置了？", "entry_assessment", "entry_timing"), ("这只股票现在能买吗？", "entry_assessment", "entry_timing"), ("它的生意质量怎么样？", "company_quality", "fundamental_quality"), ("这家公司最近公告有什么影响？", "event_impact", "event_impact"), ("它的交易情绪是否过热？", "trading_sentiment", "stock_sentiment"), ("这只股票基本面怎么样", "company_quality", "fundamental_quality"), ("它现在什么价位值得关注", "entry_assessment", "entry_timing"), ("它的现金流如何", "company_quality", "fundamental_quality"), ("这只股票最近资金流怎么样", "trading_sentiment", "stock_sentiment"), ("它最近有什么重大事件", "event_impact", "event_impact"), ("它的盈利能力如何", "company_quality", "fundamental_quality"), ("这只股票趋势怎么样", "entry_assessment", "entry_timing"), ("它最近换手率高吗", "trading_sentiment", "stock_sentiment"), ("这只股票公告影响大吗", "event_impact", "event_impact"), ("它的公司经营稳定吗", "company_quality", "fundamental_quality")]
    history = [{"role": "user", "content": "帮我研究贵州茅台"}, {"role": "assistant", "content": "已创建贵州茅台研究任务"}]
    for query, sub, workflow in followups: add_single("multi_turn", [query], research(sub, workflow, "600519"), inherited_symbol="600519", history=history)

    add_single("investment_knowledge", ["PE 是什么？", "ROE 怎么看？", "市盈率是什么意思", "解释一下现金流", "价值投资是什么", "投资方法怎么理解", "什么是市净率", "如何理解毛利率", "MACD 是什么", "什么叫估值"], single_expected("answer", "investment_knowledge", [], None, None))
    add_single("portfolio_management", ["我持有茅台，成本 1500，现在怎么办？", "我的仓位有点重，要减仓吗？", "我买了宁德时代，怎么管理持仓？", "持仓成本应该怎么算？", "已经持有五粮液要不要卖？", "我的仓位需要调整吗？", "我持有比亚迪现在怎么办？", "成本价和现价怎么计算收益？", "持有平安银行需要关注什么？", "帮我复盘我的持仓"], single_expected("redirect", "portfolio_management", [], None, None))
    add_single("unsupported_boundary", ["帮我查一下天气。", "帮我推荐几只低价股票。", "贵州茅台和五粮液哪个好？", "白酒行业还有机会吗？", "港股市场情绪怎么样？", "黄金最近走势怎么样？", "帮我选几只明天会涨的股票", "分析一下比特币", "推荐一个基金", "做一下美股投资研究"], single_expected("unsupported", "unsupported", [], None, None))
    add_single("ambiguity_clarification", ["这只股票整体怎么样？", "帮我看看这只股票。", "请分析一下这家公司", "我想研究一只股票", "最近有什么值得研究的吗？"], single_expected("clarification", "investment_research", [], None, None))

    mixed = [("解释一下 PE，再研究茅台", [{"intent": "investment_knowledge", "entity": None}, {"intent": "investment_research", "entity": "茅台", "sub_intents": ["comprehensive_research"]}]), ("研究 600519，同时看看 A 股市场情绪", [{"intent": "investment_research", "entity": "600519", "sub_intents": ["comprehensive_research"]}, {"intent": "market_analysis", "entity": None}]), ("茅台经营怎么样，现在能买吗？", [{"intent": "investment_research", "entity": "茅台", "sub_intents": ["company_quality", "entry_assessment"]}]), ("解释 ROE，再分析宁德时代", [{"intent": "investment_knowledge", "entity": None}, {"intent": "investment_research", "entity": "宁德时代", "sub_intents": ["comprehensive_research"]}]), ("看看五粮液公告，并解释什么是 PE", [{"intent": "investment_research", "entity": "五粮液", "sub_intents": ["event_impact"]}, {"intent": "investment_knowledge", "entity": None}]), ("研究比亚迪，顺便看看 A 股行情", [{"intent": "investment_research", "entity": "比亚迪", "sub_intents": ["comprehensive_research"]}, {"intent": "market_analysis", "entity": None}]), ("先讲讲现金流，再看看平安银行", [{"intent": "investment_knowledge", "entity": None}, {"intent": "investment_research", "entity": "平安银行", "sub_intents": ["comprehensive_research"]}]), ("分析茅台并告诉我现在是否适合买入", [{"intent": "investment_research", "entity": "茅台", "sub_intents": ["comprehensive_research"]}]), ("看看东方财富的经营和最近公告", [{"intent": "investment_research", "entity": "东方财富", "sub_intents": ["company_quality", "event_impact"]}]), ("研究隆基绿能，同时解释一下 ROE", [{"intent": "investment_research", "entity": "隆基绿能", "sub_intents": ["comprehensive_research"]}, {"intent": "investment_knowledge", "entity": None}])]
    for query, tasks in mixed: add_multi(query, tasks)

    expected_counts = {"stock_research": 20, "single_stock_subintent": 20, "multi_turn": 15, "investment_knowledge": 10, "portfolio_management": 10, "mixed_intent": 10, "unsupported_boundary": 10, "ambiguity_clarification": 5}
    assert len(rows) == 100, len(rows)
    assert Counter(row["category"] for row in rows) == expected_counts
    positions: defaultdict[str, int] = defaultdict(int)
    for index, row in enumerate(rows, 1):
        positions[row["category"]] += 1
        row["id"] = f"I100{index:03d}"
        row["split"] = "test" if positions[row["category"]] % 3 == 0 else "dev"
    return rows


def main() -> None:
    output = ROOT / "benchmarks/intent_benchmark_100.jsonl"
    rows = build()
    output.write_text("\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} rows to {output}")


if __name__ == "__main__":
    main()
