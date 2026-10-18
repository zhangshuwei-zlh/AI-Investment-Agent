"""SQLite 数据文件的统一定位规则。"""

from __future__ import annotations

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def resolve_database_path(
    db_path: str | Path,
    *,
    project_root: Path | None = None,
    data_dir: Path | None = None,
) -> str:
    """返回运行期 SQLite 数据库的统一路径。

    显式传入的绝对路径或带目录的相对路径保持不变。仅传入文件名时，
    统一放入 ``data/``（或 ``AIAGENTS_DATA_DIR`` 指定的目录），避免每个
    业务模块在项目根目录生成独立数据库文件。
    """
    path = Path(db_path).expanduser()
    if path.is_absolute() or path.parent != Path("."):
        return str(path)

    root = project_root or PROJECT_ROOT
    target_dir = data_dir or Path(os.getenv("AIAGENTS_DATA_DIR", root / "data")).expanduser()
    target = target_dir / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    return str(target)


def resolve_runtime_path(
    runtime_path: str | Path,
    *,
    project_root: Path | None = None,
    data_dir: Path | None = None,
) -> str:
    """返回运行时配置文件路径，统一放在 ``data/runtime/`` 下。"""
    path = Path(runtime_path).expanduser()
    if path.is_absolute():
        return str(path)

    root = project_root or PROJECT_ROOT
    target_dir = data_dir or Path(os.getenv("AIAGENTS_DATA_DIR", root / "data")).expanduser()
    target = target_dir / "runtime" / path
    target.parent.mkdir(parents=True, exist_ok=True)
    return str(target)
