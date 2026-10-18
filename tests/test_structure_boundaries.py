import ast
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_platform_code_does_not_import_root_configuration_or_utils():
    violations = []
    for path in (PROJECT_ROOT / "stock_platform").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "config" or alias.name.startswith("utils."):
                        violations.append(f"{path.relative_to(PROJECT_ROOT)} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "config" or node.module.startswith("utils."):
                    violations.append(f"{path.relative_to(PROJECT_ROOT)} imports {node.module}")

    assert not violations, "\n".join(violations)


def test_frontend_app_is_only_a_composition_layer():
    frontend = PROJECT_ROOT / "frontend" / "src"
    app_source = (frontend / "app" / "App.tsx").read_text(encoding="utf-8")
    expected_features = [
        "features/analysis/AnalysisPage.tsx",
        "features/selection/SelectionPage.tsx",
        "features/strategy/StrategyPage.tsx",
        "features/portfolio/PortfolioPage.tsx",
        "features/monitoring/MonitorPage.tsx",
        "features/history/HistoryPage.tsx",
        "shared/ui.tsx",
        "app/useDashboard.ts",
    ]

    assert all((frontend / path).is_file() for path in expected_features)
    assert "../shared/api/client" not in app_source
    assert "useDashboard" in app_source


def test_platform_package_exports_only_existing_modules():
    import stock_platform

    for name in stock_platform.__all__:
        assert (PROJECT_ROOT / "stock_platform" / name).is_dir(), name
