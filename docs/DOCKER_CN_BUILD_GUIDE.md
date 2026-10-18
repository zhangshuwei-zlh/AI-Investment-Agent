# Docker 国内网络构建指南

当前项目使用 React + FastAPI，由 Docker Compose 同时启动前端和后端。

## 快速启动

```bash
cp .env.example .env
# 编辑 .env，至少填写 DEEPSEEK_API_KEY 和 API_AUTH_TOKEN
docker compose up --build
```

启动后访问：

- 前端：http://localhost:3000
- API 健康检查：http://localhost:8000/health
- API 文档：http://localhost:8000/docs

## 国内镜像源

当前根目录的 [Dockerfile](../Dockerfile) 已配置：

- 华为云 Python 基础镜像
- 阿里云 Debian 软件源
- 清华 PyPI 镜像

因此不再需要旧版 `Dockerfile国内源版`，也不再使用 Streamlit 的 8501 端口。

## 数据持久化

Compose 会把本地 `data/` 挂载到容器 `/app/data`：

```yaml
volumes:
  - ./data:/app/data
```

所有 SQLite 数据库都应位于 `data/`，不要在项目根目录手工创建数据库文件。

## 常用命令

```bash
# 后台启动
docker compose up -d --build

# 查看日志
docker compose logs -f api
docker compose logs -f frontend

# 停止服务
docker compose down

# 重建服务
docker compose up -d --build --force-recreate
```

## API 鉴权

生产环境保持：

```env
API_AUTH_ENABLED=true
API_AUTH_TOKEN=请替换为高强度随机字符串
```

本地调试可以明确关闭鉴权：

```env
API_AUTH_ENABLED=false
```

## 多组 DeepSeek Key

如果需要轮询多个 Key，使用编号变量，避免 Docker `env_file` 对重复变量名的覆盖：

```env
DEEPSEEK_API_KEY_1=your_first_key
DEEPSEEK_BASE_URL_1=https://api.deepseek.com/v1
DEEPSEEK_API_KEY_2=your_second_key
DEEPSEEK_BASE_URL_2=https://api.deepseek.com/v1
```

## 故障排查

```bash
# 查看容器状态
docker compose ps

# 检查 API
curl http://localhost:8000/health

# 查看后端日志
docker compose logs --tail=200 api
```

如果 3000 端口被占用，修改 `docker-compose.yml` 的前端端口映射；如果 8000 端口被占用，修改 API 端口映射，并同步调整前端 API 地址配置。
