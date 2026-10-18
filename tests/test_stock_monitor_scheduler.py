from pathlib import Path

from stock_platform.infrastructure.jobs.stock_monitor_scheduler import TradingTimeScheduler


def test_scheduler_uses_runtime_directory_for_runtime_configuration(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("AIAGENTS_DATA_DIR", str(tmp_path / "runtime-data"))

    scheduler = TradingTimeScheduler(monitor_service=object())

    assert scheduler.config_file == tmp_path / "runtime-data" / "runtime" / "monitoring" / "schedule.json"
    scheduler.update_config(enabled=True)
    assert scheduler.config_file.exists()


def test_scheduler_reads_legacy_data_root_config_then_saves_to_runtime_directory(monkeypatch, tmp_path: Path):
    data_dir = tmp_path / "runtime-data"
    monkeypatch.setenv("AIAGENTS_DATA_DIR", str(data_dir))
    legacy_file = data_dir / "monitor_schedule_config.json"
    legacy_file.parent.mkdir(parents=True)
    legacy_file.write_text('{"enabled": true, "market": "HK"}', encoding="utf-8")

    scheduler = TradingTimeScheduler(monitor_service=object())

    assert scheduler.config["market"] == "HK"
    scheduler.update_config(auto_stop=False)
    assert scheduler.config_file.exists()
    assert '"market": "HK"' in scheduler.config_file.read_text(encoding="utf-8")
