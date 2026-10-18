# 前后端边界

项目正式运行形态为 React 浏览器前端与 FastAPI HTTP 后端。旧的同进程页面
实现已经移除，不能作为启动入口或运行时依赖。

## 前端

`frontend/` 负责页面、组件、导航状态和展示格式；`services/api/` 负责 HTTP 适配。前端不得直接写 SQLite、请求行情接口或调用 LLM 客户端。

## 后端

`stock_platform/application/` 负责编排用例；`workflows/` 负责多步骤流程；`agents/` 负责角色推理；`tools/` 和 `data_sources/` 封装数据能力；`repositories/` 与 `infrastructure/` 负责持久化、通知、任务、LLM 和交易适配。

## 调用方向

`presentation → application → workflows / agents / tools → data_sources / repositories / infrastructure`

旧页面中仍有直接访问仓储的历史代码。后续迁移以功能页为单位为其补 Application Service，再删除该直接依赖；不在未覆盖测试时强行改成 HTTP 调用。

## 当前 API 入口

`services/api/` 是后端 HTTP 入口。单股分析与持仓批量分析都是持久化后台任务：

```text
POST /api/v1/analysis/tasks
GET  /api/v1/analysis/tasks/{task_id}
GET  /api/v1/analysis/records
GET  /api/v1/analysis/records/{record_id}
DELETE /api/v1/analysis/records/{record_id}
GET  /api/v1/strategies
POST /api/v1/strategies/{strategy_id}/run
GET  /api/v1/monitors
POST /api/v1/monitors
GET  /api/v1/monitoring/runtime
POST /api/v1/monitoring/start
POST /api/v1/monitoring/stop
GET  /api/v1/monitoring/scheduler
PUT  /api/v1/monitoring/scheduler
POST /api/v1/monitoring/scheduler/start
POST /api/v1/monitoring/scheduler/stop
GET  /api/v1/monitoring/quant/status
POST /api/v1/monitoring/quant/connect
POST /api/v1/monitoring/quant/disconnect
GET  /api/v1/portfolio/stocks
POST /api/v1/portfolio/stocks
GET  /api/v1/portfolio/stocks/{stock_id}
PUT  /api/v1/portfolio/stocks/{stock_id}
DELETE /api/v1/portfolio/stocks/{stock_id}
GET  /api/v1/portfolio/stocks/{stock_id}/analysis-history
POST /api/v1/portfolio/analysis-tasks
GET  /api/v1/portfolio/analysis-tasks/{task_id}
GET  /health
```

持仓页和持仓定时器均只提交 `PortfolioAnalysisTaskService` 任务。任务负责运行批量分析，并由 `PortfolioAnalysisPostProcessor` 统一完成历史保存、可选监控同步和可选通知发送；页面只读取任务状态和精简展示结果，不再直接调用仓储或通知服务。

启动命令：`python main.py`（仅 API），或 `docker compose up --build`（API 与 React 前端）。
策略中心通过 `StrategyService` 调用主力选股、龙虎榜、新闻流、板块策略、宏观分析和宏观周期等工作流；工作流只在请求运行时导入，页面不直接访问数据源或数据库。

所有 API 写操作默认要求 `X-API-Key`。在 `.env` 中设置 `API_AUTH_TOKEN`；仅本地临时调试可显式设置 `API_AUTH_ENABLED=false`。成功的写操作记录到 `api_audit.db`，不会写入密钥或完整敏感请求正文。
