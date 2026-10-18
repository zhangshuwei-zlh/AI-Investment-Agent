from pathlib import Path

from stock_platform.infrastructure.persistence.database_paths import resolve_database_path


def test_database_path_uses_data_directory_even_when_legacy_file_exists(tmp_path: Path):
    legacy = tmp_path / "stock_analysis.db"
    legacy.touch()

    result = resolve_database_path("stock_analysis.db", project_root=tmp_path)

    assert Path(result) == tmp_path / "data" / legacy.name


def test_database_path_prefers_data_directory_after_migration(tmp_path: Path):
    legacy = tmp_path / "stock_analysis.db"
    legacy.touch()
    migrated = tmp_path / "data" / legacy.name
    migrated.parent.mkdir()
    migrated.touch()

    result = resolve_database_path("stock_analysis.db", project_root=tmp_path)

    assert Path(result) == migrated


def test_database_path_creates_data_directory_for_new_database(tmp_path: Path):
    result = resolve_database_path("api_audit.db", project_root=tmp_path)

    assert Path(result) == tmp_path / "data" / "api_audit.db"
    assert (tmp_path / "data").is_dir()
