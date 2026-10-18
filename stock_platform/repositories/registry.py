"""业务域 Repository 注册表。

当前项目的多个数据库类属于不同业务域，不能简单合并成一个巨型 DB 类。
注册表先统一访问入口，并使用懒加载避免启动时初始化所有数据库。
"""

from __future__ import annotations

import importlib
from typing import Any, Callable


RepositoryFactory = Callable[[], Any]


class RepositoryRegistry:
    def __init__(self):
        self._instances: dict[str, Any] = {}
        self._factories: dict[str, RepositoryFactory] = {}

    def register(self, name: str, repository: Any) -> None:
        if not name or repository is None:
            raise ValueError("Repository 名称和实例不能为空")
        self._instances[name] = repository
        self._factories.pop(name, None)

    def register_factory(self, name: str, factory: RepositoryFactory) -> None:
        if not name or not callable(factory):
            raise ValueError("Repository 名称和工厂函数不能为空")
        self._factories[name] = factory

    def get(self, name: str) -> Any:
        if name in self._instances:
            return self._instances[name]
        try:
            factory = self._factories[name]
        except KeyError as exc:
            raise KeyError(f"未注册 Repository: {name}") from exc
        repository = factory()
        self._instances[name] = repository
        return repository

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(set(self._instances) | set(self._factories)))


def _module_instance(module_name: str, attribute: str) -> RepositoryFactory:
    def factory():
        module = importlib.import_module(module_name)
        return getattr(module, attribute)

    return factory


def _class_instance(module_name: str, class_name: str) -> RepositoryFactory:
    def factory():
        module = importlib.import_module(module_name)
        return getattr(module, class_name)()

    return factory


def default_repository_registry() -> RepositoryRegistry:
    """返回项目现有数据库实现的兼容注册表。

    这里只注册工厂，不会在调用方需要之前导入或初始化对应数据库。
    """
    from stock_platform.infrastructure.persistence.stock_analysis_database import db
    from .analysis_repository import AnalysisRepository

    registry = RepositoryRegistry()
    registry.register("analysis", AnalysisRepository(db))
    registry.register_factory(
        "monitoring",
        _module_instance("stock_platform.repositories.monitoring.monitor_repository", "monitor_db"),
    )
    registry.register_factory("portfolio", _module_instance("stock_platform.repositories.portfolio.portfolio_repository", "portfolio_db"))
    registry.register_factory(
        "news_flow",
        _module_instance("stock_platform.repositories.strategy.news_flow_repository", "news_flow_db"),
    )
    registry.register_factory(
        "main_force",
        _module_instance("stock_platform.repositories.selection.main_force_repository", "batch_db"),
    )
    registry.register_factory(
        "longhubang",
        _class_instance(
            "stock_platform.repositories.strategy.longhubang_repository", "LonghubangDatabase"
        ),
    )
    registry.register_factory(
        "sector_strategy",
        _class_instance(
            "stock_platform.repositories.strategy.sector_strategy_repository",
            "SectorStrategyDatabase",
        ),
    )
    registry.register_factory(
        "smart_monitor",
        _class_instance("stock_platform.repositories.monitoring.smart_monitor_repository", "SmartMonitorDB"),
    )
    return registry
