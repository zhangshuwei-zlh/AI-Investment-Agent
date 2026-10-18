"""平台运行配置的统一入口。"""

from __future__ import annotations

from dataclasses import dataclass

from stock_platform.infrastructure.configuration import runtime as config


@dataclass(frozen=True)
class PlatformSettings:
    default_model: str
    default_period: str
    default_interval: str

    @classmethod
    def from_project_config(cls) -> "PlatformSettings":
        return cls(
            default_model=config.DEFAULT_MODEL_NAME,
            default_period=config.DEFAULT_PERIOD,
            default_interval=config.DEFAULT_INTERVAL,
        )
