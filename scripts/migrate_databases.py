"""将历史 SQLite 数据库从项目根目录复制到统一的 ``data/`` 目录。"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


DATABASE_NAMES = (
    "longhubang.db",
    "low_price_bull_monitor.db",
    "main_force_batch.db",
    "news_flow.db",
    "portfolio_stocks.db",
    "profit_growth_monitor.db",
    "sector_strategy.db",
    "smart_monitor.db",
    "stock_analysis.db",
    "stock_monitor.db",
)


def migrate(root: Path, *, apply: bool, move: bool) -> list[tuple[Path, Path, str]]:
    """生成或执行迁移计划；默认只预览，``--apply`` 默认复制而不删除源文件。"""
    data_dir = root / "data"
    results = []
    for name in DATABASE_NAMES:
        source = root / name
        target = data_dir / name
        if not source.exists():
            continue
        if target.exists():
            results.append((source, target, "已存在，跳过"))
            continue
        if apply:
            data_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if move:
                source.unlink()
                results.append((source, target, "已移动"))
            else:
                results.append((source, target, "已复制（根目录源文件保留）"))
        else:
            results.append((source, target, "待复制"))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="执行复制；未指定时仅预览")
    parser.add_argument("--move", action="store_true", help="复制成功后删除根目录源文件（必须配合 --apply）")
    args = parser.parse_args()
    if args.move and not args.apply:
        parser.error("--move 必须与 --apply 一起使用")

    root = Path(__file__).resolve().parents[1]
    results = migrate(root, apply=args.apply, move=args.move)
    if not results:
        print("没有发现需要迁移的历史数据库。")
        return
    for source, target, status in results:
        print(f"{status}: {source.name} -> {target.relative_to(root)}")


if __name__ == "__main__":
    main()
