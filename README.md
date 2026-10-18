# AI Agents Stock

多智能体股票研究平台。正式架构为 React 前端、FastAPI API 和独立的业务平台包。

## 快速启动

推荐 Docker：

```bash
docker compose up --build
```

访问前端 `http://127.0.0.1:3000`，API 文档 `http://127.0.0.1:8000/docs`。

本地开发：

```bash
python -m services.api --reload
npm --prefix frontend run dev
```

Windows 可运行 `scripts/windows/start_api.bat` 启动 API。

## 目录职责

```text
stock_platform/   领域、应用服务、工作流、基础设施实现
services/api/     FastAPI HTTP 适配层
frontend/         React 前端
scripts/          维护、迁移、验证与平台启动脚本
prompts/          版本化提示词资产
data/             本地数据库与运行时状态（不纳入 Git）
docs/             当前文档与历史归档
examples/         独立示例，不参与生产运行
tests/            自动化测试
```

## 配置

复制 `.env.example` 为 `.env`。生产部署使用编号形式的模型配置：

```env
DEEPSEEK_API_KEY_1=...
DEEPSEEK_BASE_URL_1=https://api.deepseek.com/v1
DEEPSEEK_API_KEY_2=...
DEEPSEEK_BASE_URL_2=https://api.deepseek.com/v1
```

运行时数据目录可通过 `AIAGENTS_DATA_DIR` 覆盖，默认是 `data/`。

## 开发验证

```bash
python -m pytest -q
npm --prefix frontend run build
```

详细使用、部署和架构说明见 [docs/README.md](docs/README.md)。旧版 Streamlit 项目的历史资料仅保存在 `docs/archive/`，不构成当前运行方式。

## AI 产品作品集

产品定位、问题拆解、质量评估闭环与面试表达见 [AI 产品经理作品集案例](docs/AI_PM_PORTFOLIO_CASE.md)。
