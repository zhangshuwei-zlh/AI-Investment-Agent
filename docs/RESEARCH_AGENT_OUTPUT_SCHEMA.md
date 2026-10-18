# 单股研究分析师输出契约

本契约是五个分析师提示词输出格式的汇总说明；实际约束分别写在
`prompts/stock/technical.toml`、`fundamental.toml`、`fund_flow.toml`、
`sentiment.toml` 和 `news.toml` 的 JSON 输出要求中。公共字段用于跨岗位质询、
共识和风险闸门；`structured_result` 是 `AgentReport` 内部保存的岗位结果。
交付给用户的报告 DTO 会把它放在 `analyst_type` 对应的 `result` 字段中，前端按岗位
自己的结果组件分点展示。

## 公共外层

```json
{
  "action": "finalize",
  "report": {
    "analysis": "本岗位结论摘要，不超过120字",
    "position": "bullish | neutral | bearish | unknown",
    "claims": [
      {
        "statement": "可由本次证据核验的主张",
        "proposition": "岗位允许的标准命题",
        "horizon": "thesis | execution",
        "stance": "support | neutral | oppose",
        "kind": "fact | inference",
        "data_period": "事实覆盖期间",
        "invalidation_conditions": ["主张失效条件"]
      }
    ],
    "risks": ["本岗位风险"],
    "missing_data": ["数据缺口"],
    "structured_result": {}
  }
}
```

`structured_result` 不能成为跨岗位共识的第二套事实来源。它只能解释本岗位
负责的问题；事实和证据仍由工具结果、Evidence Ledger 和运行时绑定。

## 技术分析师

职责：未来 5–20 个交易日的价格结构、趋势、量价、动量、波动和后端介入规则。
不负责基本面、估值、资金意图、仓位或目标价。

```json
{
  "schema_version": 1,
  "technical_assessment": {"status": "strong | constructive | neutral | weak | insufficient", "summary": ""},
  "current_trend": {"status": "走强 | 走弱 | 震荡 | 修复中 | 数据不足", "summary": ""},
  "entry_assessment": {
    "status": "eligible | watch | not_ready | insufficient",
    "setup_type": "breakout_confirmation | pullback_in_uptrend | none",
    "conclusion": "",
    "rules_met": [], "rules_unmet": [], "watch_zone": null,
    "confirmation": "", "invalidation": ""
  },
  "key_levels": [{"type": "下方观察区 | 上方确认区 | 判断失效位", "price": 0, "reason": ""}],
  "watch_next": [],
  "invalidation_conditions": [],
  "contradictions": [],
  "data_limitations": []
}
```

## 基本面分析师

职责：盈利能力、业绩动能、现金流质量和财务健康，判断未来 6–12 个月的经营
逻辑是否成立。不负责交易位置、估值或仓位。

```json
{
  "schema_version": 1,
  "fundamental_conclusion": {"status": "support | neutral | oppose | insufficient", "summary": ""},
  "dimension_judgements": {
    "profitability_quality": {"status": "positive | neutral | negative | insufficient", "summary": ""},
    "earnings_momentum": {"status": "positive | neutral | negative | insufficient", "summary": ""},
    "cashflow_quality": {"status": "positive | neutral | negative | insufficient", "summary": ""},
    "financial_health": {"status": "positive | neutral | negative | insufficient", "summary": ""}
  },
  "positive_signals": [], "risk_signals": [], "watch_conditions": [],
  "contradictions": [], "data_limitations": []
}
```

## 资金流向分析师

职责：解释实际取得的资金与成交资料，以及它们对短期交易条件的辅助意义。
必须区分逐日明细、单日快照和量价代理，不能把快照写成持续主力趋势。

```json
{
  "schema_version": 1,
  "data_scope": {"granularity": "daily_detail | snapshot | proxy | unavailable", "as_of": "", "coverage": "", "limitations": []},
  "flow_assessment": {"status": "support | neutral | pressure | unavailable", "direction": "inflow | outflow | mixed | neutral | unknown", "persistence": "confirmed | not_confirmed | single_day | not_available", "summary": ""},
  "price_volume_confirmation": {"status": "support | neutral | conflict | unavailable", "summary": ""},
  "trading_implication": {"status": "support | neutral | pressure | unavailable", "summary": ""},
  "watch_next": [], "contradictions": [], "data_limitations": []
}
```

## 大盘环境分析师

职责：解释当前 A 股市场的赚钱效应、风险偏好、流动性和交易活跃度对个股短期
执行条件的影响。不判断个股基本面，也不单独给出买卖建议。

```json
{
  "schema_version": 1,
  "data_scope": {"available_dimensions": [], "missing_dimensions": [], "as_of": ""},
  "market_environment": {"status": "supportive | neutral | cautious | unavailable", "summary": ""},
  "breadth": {"status": "strong | balanced | weak | unavailable", "summary": ""},
  "risk_appetite": {"status": "high | neutral | low | unavailable", "summary": ""},
  "liquidity_activity": {"status": "active | normal | subdued | unavailable", "summary": ""},
  "impact_on_stock": {"status": "support | neutral | pressure | unavailable", "summary": ""},
  "watch_next": [], "contradictions": [], "data_limitations": []
}
```

## 事件与预期分析师

职责：区分新闻事实、来源可信度、事件重要性、影响窗口和预期差，指出需要等待
确认的后续事件。不负责技术、资金、仓位、目标价或买卖建议。

```json
{
  "schema_version": 1,
  "event_summary": [{"title": "", "published_at": "", "source": "", "nature": "positive | neutral | negative | mixed", "credibility": "high | medium | low | unknown", "importance": "high | medium | low", "fact": ""}],
  "impact_assessment": {"status": "positive | neutral | negative | mixed | unavailable", "short_term": "", "medium_term": "", "industry": "", "summary": ""},
  "market_expectation": {"surprise": "positive | neutral | negative | unknown", "market_reaction": "", "prepriced_risk": ""},
  "follow_up_events": [], "risk_signals": [], "watch_next": [],
  "contradictions": [], "data_limitations": []
}
```

运行时会对上述结构做归一化和长度限制，旧报告没有 `structured_result` 时仍可
读取，但新任务必须按岗位契约输出。用户报告维度示例：

```json
{
  "key": "technical",
  "analyst_type": "technical",
  "result": {
    "technical_assessment": {"status": "constructive", "summary": ""},
    "current_trend": {"status": "震荡", "summary": ""},
    "entry_assessment": {"status": "watch", "setup_type": "none", "conclusion": ""}
  }
}
```

前端只展示岗位自己的结构化字段，不展示原始 JSON。

`stock_platform/research/output_schema.py` 只负责模型返回后的运行时校验：检查
类型、枚举值和缺失字段。它不是另一套分析模型，也不会决定分析师输出内容；
输出内容仍由上述五份岗位提示词按各自职责生成。
