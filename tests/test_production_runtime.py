from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_production_runtime_has_no_streamlit_dependency():
    production_paths = [
        PROJECT_ROOT / "stock_platform",
        PROJECT_ROOT / "services",
        PROJECT_ROOT / "main.py",
    ]
    imports = []
    for path in production_paths:
        paths = path.rglob("*.py") if path.is_dir() else [path]
        for source_path in paths:
            source = source_path.read_text(encoding="utf-8")
            if "import streamlit" in source or "from streamlit" in source:
                imports.append(str(source_path.relative_to(PROJECT_ROOT)))

    assert not imports, "生产代码仍依赖 Streamlit: " + ", ".join(imports)
    requirement_names = {
        line.split("=", 1)[0].split(">", 1)[0].strip().lower()
        for line in (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert "streamlit" not in requirement_names
    assert "streamlit:" not in (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")


def test_repository_has_no_deprecated_streamlit_or_code_files_in_docs():
    assert not (PROJECT_ROOT / ".streamlit").exists()
    assert not (PROJECT_ROOT / "legacy").exists()
    assert not (PROJECT_ROOT / "stock_platform" / "presentation" / "streamlit").exists()
    assert not list((PROJECT_ROOT / "docs").rglob("*.py"))


def test_repository_has_no_root_level_legacy_runtime_entrypoints_or_artifacts():
    retired_paths = [
        PROJECT_ROOT / "run.py",
        PROJECT_ROOT / "config.py",
        PROJECT_ROOT / "start_app.bat",
        PROJECT_ROOT / "env_example.txt",
        PROJECT_ROOT / "risk_data_debug_output.txt",
        PROJECT_ROOT / "verify_agents_cache.json",
        PROJECT_ROOT / "monitor_schedule_config.json",
        PROJECT_ROOT / "Dockerfile国际源版",
    ]
    assert not [str(path.relative_to(PROJECT_ROOT)) for path in retired_paths if path.exists()]
    assert (PROJECT_ROOT / "services" / "api" / "__main__.py").exists()
    assert (PROJECT_ROOT / "scripts" / "windows" / "start_api.bat").exists()
