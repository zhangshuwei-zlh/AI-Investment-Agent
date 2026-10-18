# Repository 迁移记录

当前项目的 `*_db.py` 文件属于不同业务域，不是可以安全拼接成一个类的重复实现：

- `analysis`：股票分析和分析任务；
- `monitoring`：盯盘、通知和监控记录；
- `portfolio`：持仓和组合分析；
- `news_flow`：新闻流量、情绪和告警；
- `main_force`：主力选股批量历史；
- `longhubang`、`sector_strategy`、`smart_monitor`：独立策略域。

本阶段新增 `RepositoryRegistry`，通过业务域名称提供统一入口，并懒加载旧实现：

```python
registry = default_repository_registry()
monitor_repository = registry.get("monitoring")
```

历史数据库文件仍保留以延续已有数据；业务模块已经归入 `stock_platform/`。后续迁移某个业务域时，先让新 Repository 实现通过同一契约测试，再替换注册表中的工厂。
