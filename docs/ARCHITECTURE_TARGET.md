# aiagents-stock 目标架构

结构化迁移正在收口：业务实现统一位于 `stock_platform/`，根目录只保留启动、
构建、依赖与项目元数据。旧顶层业务模块和伪兼容入口不再支持。

```text
React / FastAPI
      ↓
Presentation Controller
      ↓
Application Service
      ↓
Workflow
      ↓
Agent Team ── Tool ── Data Source Adapter ── 外部接口
      ↓
Repository ── SQLite / PostgreSQL
```

## 当前已经接入

- `stock_platform/application/`：应用服务
- `BatchAnalysisService`：主页面、主力选股和龙虎榜共享的批量分析入口
- `stock_platform/workflows/`：单股分析工作流
- `stock_platform/agents/`：旧 Agent 的稳定访问边界
- `stock_platform/tools/`：行情、财务、资金流、新闻等工具
- `stock_platform/data_sources/`：数据源能力目录
- `stock_platform/repositories/`：数据库访问边界
- `frontend/`：React 展示层；`services/api/routers/`：按业务域拆分的 FastAPI HTTP 控制器
- `stock_platform/infrastructure/`：配置等基础设施

## 配置与部署边界

- 业务模块统一从 `stock_platform.infrastructure.configuration.runtime` 读取运行配置；
  不再提供根目录 `config.py` 兼容导入。
- 数据源请求辅助工具位于 `stock_platform/data_sources/support/`，不得依赖根目录 `utils/`。
- Docker Compose 使用两个服务：`api`（8000）和 `frontend`（3000）；
  前端通过 Nginx 将 `/api` 反向代理到 FastAPI，运行数据通过 `data/` 卷持久化。

## 运行数据

- 新建 SQLite 数据库统一写入项目的 `data/` 目录，或由 `AIAGENTS_DATA_DIR` 指向的目录。
- 根目录历史 `.db` 已迁入 `data/`；新运行不应再在根目录创建数据库或调度配置。调度等可变运行配置统一位于 `data/runtime/`。
- 需要整理外部历史文件时，先执行 `python -m scripts.migrate_databases` 预览，再执行
  `python -m scripts.migrate_databases --apply` 复制。

## 迁移规则

1. 新功能必须依赖 `stock_platform` 内的接口。
2. 页面不直接调用 AKShare、Tushare 或 SQLite。
3. Agent 不直接操作数据库。
4. 运行入口和验证脚本必须直接导入 `stock_platform`，不得新增根目录业务模块。
5. 每迁移一个模块，补充一个不依赖网络的契约测试。

## 当前迁移边界

- React 页面不得直连 SQLite、行情接口或 LLM；批量单股分析统一使用 `BatchAnalysisService`。
- `reporting/` 只生成报告内容，下载按钮由 React 展示层负责。
- 运行中的通知和监控服务不得依赖页面会话；React 页面从持久化通知记录读取展示数据。
