# Docker 部署指南

当前生产架构为 React 前端 + FastAPI 后端，使用根目录的 `docker-compose.yml` 编排两个服务。

## 前置条件

- Docker 20.10+
- Docker Compose 2.0+
- 可用的 DeepSeek API Key

## 配置并启动

```bash
cp .env.example .env
# 编辑 .env，填写 DEEPSEEK_API_KEY 和 API_AUTH_TOKEN
docker compose up -d --build
```

服务地址：

- 前端：http://localhost:3000
- API：http://localhost:8000
- 健康检查：http://localhost:8000/health
- Swagger：http://localhost:8000/docs

## 数据持久化

Compose 将宿主机 `data/` 挂载到容器 `/app/data`。所有 SQLite 数据库统一存放在 `data/`，不再挂载根目录下的单独 `.db` 文件。

```yaml
volumes:
  - ./data:/app/data
```

## 运维命令

```bash
docker compose ps
docker compose logs -f api
docker compose logs -f frontend
docker compose restart
docker compose down
```

## 鉴权配置

生产环境：

```env
API_AUTH_ENABLED=true
API_AUTH_TOKEN=请替换为高强度随机字符串
```

本地调试可以设置：

```env
API_AUTH_ENABLED=false
```

## 多 Key 配置

Docker 中使用编号变量配置多个 Key，避免重复环境变量被覆盖：

```env
DEEPSEEK_API_KEY_1=your_first_key
DEEPSEEK_BASE_URL_1=https://api.deepseek.com/v1
DEEPSEEK_API_KEY_2=your_second_key
DEEPSEEK_BASE_URL_2=https://api.deepseek.com/v1
```

## 故障排查

```bash
curl http://localhost:8000/health
docker compose logs --tail=200 api
```

如果端口被占用，修改 `docker-compose.yml` 中的端口映射，并同步修改前端请求地址配置。
