from types import SimpleNamespace

from stock_platform.infrastructure.configuration import runtime
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient


def test_parse_llm_api_configs_preserves_key_and_endpoint_pairs():
    env_text = """
    DEEPSEEK_API_KEY=key-one
    DEEPSEEK_BASE_URL=https://one.example/v1
    DEEPSEEK_API_KEY=key-two
    DEEPSEEK_BASE_URL=https://two.example/v1
    DEFAULT_MODEL_NAME=test-model
    DEEPSEEK_API_KEY=key-three
    DEEPSEEK_BASE_URL=https://three.example/v1
    """

    configs = runtime._parse_llm_api_configs(env_text)

    assert [(item["api_key"], item["base_url"]) for item in configs] == [
        ("key-one", "https://one.example/v1"),
        ("key-two", "https://two.example/v1"),
        ("key-three", "https://three.example/v1"),
    ]
    assert all(item["model"] == "test-model" for item in configs)


def test_parse_indexed_llm_api_configs_supports_docker_environment():
    configs = runtime._parse_indexed_llm_api_configs({
        "DEEPSEEK_API_KEY_2": "key-two",
        "DEEPSEEK_BASE_URL_2": "https://two.example/v1",
        "DEEPSEEK_API_KEY_1": "key-one",
        "DEEPSEEK_BASE_URL_1": "https://one.example/v1",
    })

    assert [(item["api_key"], item["base_url"]) for item in configs] == [
        ("key-one", "https://one.example/v1"),
        ("key-two", "https://two.example/v1"),
    ]


def test_deepseek_client_fails_over_to_next_key(monkeypatch):
    configs = (
        {"api_key": "key-one", "base_url": "https://one.example/v1", "model": "stub"},
        {"api_key": "key-two", "base_url": "https://two.example/v1", "model": "stub"},
        {"api_key": "key-three", "base_url": "https://three.example/v1", "model": "stub"},
    )
    attempts = []
    monkeypatch.setattr(runtime, "LLM_API_CONFIGS", configs)
    monkeypatch.setattr(runtime, "_llm_rotation_index", 0)

    class FakeCompletions:
        def __init__(self, api_config):
            self.api_config = api_config

        def create(self, **_kwargs):
            attempts.append(self.api_config["base_url"])
            if self.api_config["api_key"] != "key-three":
                raise RuntimeError("temporary failure")
            message = SimpleNamespace(content="OK", reasoning_content=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    class FakeClient:
        def __init__(self, api_config):
            self.chat = SimpleNamespace(completions=FakeCompletions(api_config))

    monkeypatch.setattr(
        DeepSeekClient,
        "_client_for",
        staticmethod(lambda api_config: FakeClient(api_config)),
    )

    result = DeepSeekClient(model="stub").call_api(
        [{"role": "user", "content": "hello"}], temperature=0, max_tokens=8
    )

    assert result == "OK"
    assert attempts == [
        "https://one.example/v1",
        "https://two.example/v1",
        "https://three.example/v1",
    ]
