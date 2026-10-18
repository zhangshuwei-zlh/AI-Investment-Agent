# 当前架构说明

## 总体结构

```text
浏览器
  │
  ▼
frontend/                  React + Vite
  │ /api 代理
  ▼
services/api/main.py       FastAPI HTTP API
  │
  ▼
stock_platform/             领域、应用、工作流、基础设施
  │
  ├── data_sources/          行情与新闻数据源
  ├── agents/                多智能体分析
  ├── workflows/             业务流程编排
  ├── repositories/          业务数据访问
  └── infrastructure/        配置、任务、LLM、持久化、通知
       │
       ▼
     data/*.db              运行期 SQLite 数据
     data/runtime/**        运行期可变配置（不与业务数据库混放）
```

## 启动入口

- `services/api/__main__.py`：正式 API 命令行入口（`python -m services.api`）
- `main.py`：本地快捷入口
- `services/api/main.py`：FastAPI 应用装配与未拆分路由
- `frontend/src/main.tsx`：React 最小挂载入口
- `frontend/src/app/App.tsx`：前端应用组合层

项目不再使用 Streamlit，也不再使用旧的 `app.py` 页面入口。

## 任务与报告

单股分析通过 `POST /api/v1/analysis/tasks` 创建后台任务，前端轮询任务状态；任务完成后通过 `analysis_record_id` 获取历史报告详情。

历史报告由 `stock_analysis.db` 保存，当前统一位于：

```text
data/stock_analysis.db
```

其他业务数据库也统一位于 `data/`，例如新闻流量、持仓、龙虎榜和监控数据。实时监测调度配置位于 `data/runtime/monitoring/schedule.json`，不与数据库文件混放。

## 单股研究与跨维度综合

单股研究由 `stock_platform/research/graph.py` 使用 LangGraph 编排。五项研究岗位先在各自的数据和工具权限内独立形成结构化 Claim，风险审查不参与多空投票。

```text
研究时间与证据权限
  → 五项研究 Agent 并行运行
  → 报告完整度校验
  → 确定性跨维度关系计算
       ├─ 基本面 + 新闻事件 → 长期投资逻辑
       ├─ 技术 + 资金 + 市场情绪 → 短期执行条件
       └─ 数据完整度 + 专项风险 → 行动权限
  → 独立风险审查与风险闸门
  → 最终报告分析师（只解释，不修改评级和行动权限）
  → 最终研究结论
```

五个岗位保持独立，不通过相互质询修改原始报告。后端按固定关系组合不同时间尺度：基本面良好但技术偏弱表示“长期逻辑可继续研究、短期执行未确认”，不属于冲突。最终报告分析师同时读取五份结构化报告和后端决策状态，但只能生成解释、观察条件和不确定性，不能覆盖代码确定的评级、风险等级与行动权限。Prompt 位于 `prompts/stock/final_report.toml`。

## 部署

开发环境：

```bash
python -m services.api
npm --prefix frontend run dev
```

Docker 环境：

```bash
docker compose up --build
```

访问地址：

- React：http://localhost:3000
- FastAPI：http://localhost:8000
- Swagger：http://localhost:8000/docs
