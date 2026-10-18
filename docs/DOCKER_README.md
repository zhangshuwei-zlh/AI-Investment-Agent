# Docker 快速参考

完整部署说明请查看 [DOCKER_DEPLOYMENT.md](DOCKER_DEPLOYMENT.md)。

```bash
cp .env.example .env
docker compose up -d --build
```

访问：

- React 前端：http://localhost:3000
- FastAPI：http://localhost:8000
- API 文档：http://localhost:8000/docs

常用命令：

```bash
docker compose ps
docker compose logs -f api
docker compose down
```

运行数据统一保存在 `data/`，包括分析历史、新闻、持仓和监控数据。
