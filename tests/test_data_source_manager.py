from stock_platform.data_sources.manager import LazyDataSourceManager


def test_data_source_manager_initializes_only_on_first_use():
    created = []

    class FakeManager:
        available = True

        def __init__(self):
            created.append(True)

    manager = LazyDataSourceManager(factory=FakeManager)

    assert manager.is_initialized is False
    assert created == []
    assert manager.available is True
    assert manager.is_initialized is True
    assert created == [True]
