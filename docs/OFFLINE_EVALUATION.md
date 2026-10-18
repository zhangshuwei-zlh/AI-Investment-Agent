# 离线评测

项目提供两套不依赖真实行情和数据库的 Benchmark：

- `benchmarks/intent_benchmark.jsonl`：单任务主意图、子意图、澄清和边界样本。
- `benchmarks/intent_multitask_benchmark.jsonl`：多任务拆解与同标的多标签样本。
- `benchmarks/primary_intent_benchmark.jsonl`：只评估主意图 LLM 的 single/multi 判断、任务拆解、一级意图和实体原文，不评估子意图。
- `benchmarks/memory_benchmark.jsonl`：长期记忆的意图相关性、用户隔离、股票隔离和失活过滤样本。

运行规则 Router 与 SQLite 记忆基线：

```bash
./venv/bin/python scripts/evaluation/run_benchmarks.py \
  --intent-mode rule \
  --output outputs/intent-memory-benchmark-result.json
```

运行 100 条冻结意图集：

```bash
./venv/bin/python scripts/evaluation/run_benchmarks.py \
  --intent-mode rule \
  --intent-dataset benchmarks/intent_benchmark_100.jsonl \
  --output outputs/intent-100-benchmark-result.json
```

100 条统一集的配额为：股票综合研究 20、单股子意图 20、多轮追问 15、投资知识问答 10、持仓管理 10、混合意图 10、不支持与边界 10、异常/歧义/澄清 5。每条记录带有 `category`、`case_type`、`split` 和结构化期望结果；混合意图使用 `expected_tasks`，不与单任务字段混算。

生成或更新 100 条冻结集的模板脚本：

```bash
./venv/bin/python scripts/evaluation/build_intent_benchmark.py
```

运行真实研究图的 Mock 端到端评测：

```bash
./venv/bin/python scripts/evaluation/run_e2e_benchmark.py \
  --output outputs/e2e-benchmark-result.json
```

如果需要评估真实的主意图模型、子意图模型和多任务拆解模型：

```bash
./venv/bin/python scripts/evaluation/run_benchmarks.py --intent-mode llm
```

`llm` 模式会调用当前配置的 LLM API，产生费用并受模型、网络和服务限流影响；建议只在固定模型配置下运行，并保存输出结果用于版本对比。

## 指标

意图识别：

- `primary_intent.exact_match`：主意图规划结果中 `is_multi_task`、任务顺序、一级 `intent` 和实体原文同时正确的比例。
- `intent.exact_match`：端到端单任务路由中状态、主意图、子意图集合和 Workflow 同时正确的比例。
- `intent_multitask.exact_match`：端到端多任务路由中任务顺序、主意图、子意图和实体同时正确的比例；它包含主意图层与子意图层，不应替代分层指标。
- `per_intent_accuracy`：按主意图拆分的准确率。
- `field_accuracy`：分别统计 `status`、一级 `intent`、`sub_intents` 和 `workflow` 的字段准确率，便于定位是边界判断、子意图还是能力映射出了问题。
- `latency_ms.mean/p50/p95`：规则或 LLM 路由单条 Query 的平均、P50 和 P95 耗时。该值是评测脚本本地路由耗时，不等同于真实网络端到端响应时间。
- `failed_cases`：便于定位具体表达和规则缺口。

长期记忆：

- `recall_at.1/3/5`：前 K 条结果命中相关记忆的比例。
- `mrr`：第一个相关记忆的平均倒数排名。
- `exact_order_rate`：是否完全符合预期排序，主要用于小型契约集回归。

当前脚本评估的是“检索和路由行为”，不是投资收益预测准确率，也不代表真实用户效果。扩充 Benchmark 时应保留训练集、开发集和冻结测试集，避免把调试样本反复调到满分。

端到端 Mock 评测执行真实 LangGraph、岗位输出校验、Coverage、Risk Gate 和最终报告拼装，但模型与行情数据使用确定性桩，只能衡量链路可靠性。简历中的“端到端任务完成率”应最终替换为线上或真实 API 固定样本的结果。

本次本地基线（2026-09-12）已记录在 `outputs/intent-100-benchmark-result.json` 与 `outputs/e2e-benchmark-result.json`：100 条统一集中的 90 条单任务由规则 Router 评测，完全匹配率为 100%；10 条混合意图在规则模式下明确跳过，需使用 `--intent-mode llm` 评测主意图拆解。Mock 端到端任务完成率与报告结构完整率均为 100%。这些数字分别是冻结规则集和 Mock 链路指标，不能写成“相比单层 LLM 降低了多少”；对照实验必须在同一模型、同一 Query、同一上下文下完成后再填写 Token 与 P95 降幅。

运行结果中的规则基线可作为回归基线保存；只有在固定模型、Prompt、网络环境和同一批 Query 下重复运行，才可以比较 LLM 路由的 Token 消耗或响应时延变化。`DeepSeekClient.last_call_metrics` 会保留最近一次模型调用的耗时和服务端返回的 Token usage；当服务商不返回 usage 时，对应 Token 字段为 `null`，不应自行估算。
