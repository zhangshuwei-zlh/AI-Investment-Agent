# 快速启动

当前正式运行方式是 React 前端加 FastAPI 服务；旧 Streamlit 页面和 `python main.py` 不是当前产品入口。

## 前置条件

- Python 3.10 或更高版本（项目使用 Python 3.12 验证）
- Node.js 与 npm
- 可选：Docker Desktop

## 本地开发

```bash
# 在项目根目录创建并启用 Python 环境
python3.12 -m venv venv
source venv/bin/activate

# 安装运行与测试依赖
python -m pip install -r requirements-dev.txt

# 配置运行环境（至少填写 DeepSeek API Key 和 API_AUTH_TOKEN）
cp .env.example .env

# 启动后端；另开一个终端启动前端
python -m services.api --reload
npm --prefix frontend install
npm --prefix frontend run dev
```

前端地址为 `http://127.0.0.1:3000`，接口文档为 `http://127.0.0.1:8000/docs`。

前端写接口会读取 `frontend/.env` 中的 `VITE_API_KEY` 并作为 `X-API-Key` 发送。开发时请将它设为与根目录 `.env` 的 `API_AUTH_TOKEN` 一致；或者仅在本地临时调试时设置 `API_AUTH_ENABLED=false`。

Windows 下可使用 `scripts/windows/start_api.bat` 启动 API，前端仍需在 `frontend/` 目录执行 npm 命令。

## Docker

```bash
docker compose up --build
```

Docker 同样使用根目录 `.env`，运行数据默认保存在 `data/`。

## 验证

激活虚拟环境后执行：

```bash
python -m pytest -q
npm --prefix frontend run build
```

如果 `pytest` 报缺失，请确认安装的是 `requirements-dev.txt`，并确认 `python --version` 不低于 3.10。

## 常见问题

### 使用系统 Python 后测试导入失败

系统自带的 Python 可能低于项目要求，或没有安装 `langgraph`。请启用项目虚拟环境，使用 `python -m pip install -r requirements-dev.txt` 安装依赖后再运行测试。

### 看不到研究结果

分析任务先异步执行，完成后的临时报告默认只保留两小时。需要长期留存时，请在结论页点击“保存研究报告”。

### 监控没有启动

监控服务需要在前端的“实时监测”页面主动启动。MiniQMT 等交易能力默认关闭，详见 [MiniQMT 交易边界](MINIQMT_INTEGRATION_GUIDE.md)。
