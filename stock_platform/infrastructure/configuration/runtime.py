"""平台运行配置。

唯一负责加载项目环境变量；业务模块应导入本模块，而非项目根目录 ``config``。
"""

import os
import re
import threading
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple
from dotenv import load_dotenv

# 加载本地 .env，但不覆盖容器、CI 或系统注入的环境变量。
load_dotenv(override=False)

# DeepSeek API配置
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL_NAME = os.getenv("DEFAULT_MODEL_NAME", "deepseek-chat")


def _env_value(value: str) -> str:
    """解析 .env 中的简单引号值，不记录或输出敏感内容。"""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _parse_llm_api_configs(
    env_text: str,
    default_base_url: str = DEFAULT_DEEPSEEK_BASE_URL,
    default_model: str = "deepseek-chat",
) -> Tuple[Dict[str, str], ...]:
    """从 .env 文本读取重复的 ``DEEPSEEK_API_KEY`` 配置块。

    每个 key 与它后面的 ``DEEPSEEK_BASE_URL`` 配对。这样即使 dotenv
    对重复环境变量只保留一个值，应用仍然能完整保留所有 API 配置。
    """
    configs = []
    current: Optional[Dict[str, str]] = None

    for raw_line in env_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        name, value = line.split("=", 1)
        name = name.strip()
        value = _env_value(value)

        if name == "DEEPSEEK_API_KEY":
            if current and current.get("api_key"):
                configs.append(current)
            current = {
                "api_key": value,
                "base_url": default_base_url,
                "model": default_model,
            }
        elif name == "DEEPSEEK_BASE_URL" and current is not None:
            current["base_url"] = value or default_base_url
        elif name == "DEFAULT_MODEL_NAME":
            default_model = value or default_model
            if current is not None:
                current["model"] = default_model

    if current and current.get("api_key"):
        configs.append(current)

    # DEFAULT_MODEL_NAME 通常位于所有 API 配置之后，统一补到前面的配置块。
    for item in configs:
        item["model"] = default_model
    return tuple(configs)


def _parse_indexed_llm_api_configs(
    values: Mapping[str, str],
    default_base_url: str = DEFAULT_DEEPSEEK_BASE_URL,
    default_model: str = "deepseek-chat",
) -> Tuple[Dict[str, str], ...]:
    """读取带数字后缀的 API Key 配置，适用于 Docker 环境。

    Docker env_file 对重复变量名只会保留最后一项，因此容器部署必须使用
    带数字后缀的变量。保留无后缀解析逻辑，用于兼容已有本地 .env。
    """
    indexed_keys: list[tuple[int, str]] = []
    for name, value in values.items():
        match = re.fullmatch(r"DEEPSEEK_API_KEY_(\d+)", name)
        if match and value:
            indexed_keys.append((int(match.group(1)), value))

    configs = []
    for index, api_key in sorted(indexed_keys):
        base_url = values.get(f"DEEPSEEK_BASE_URL_{index}", default_base_url) or default_base_url
        model = values.get(f"DEEPSEEK_MODEL_{index}", default_model) or default_model
        configs.append({"api_key": api_key, "base_url": base_url, "model": model})
    return tuple(configs)


def _load_llm_api_configs() -> Tuple[Dict[str, str], ...]:
    """加载项目 .env 中的全部模型 API 配置，兼容单 key 老配置。"""
    env_path = Path(__file__).resolve().parents[3] / ".env"
    env_text = ""
    if env_path.exists():
        try:
            env_text = env_path.read_text(encoding="utf-8-sig")
        except OSError:
            env_text = ""

    default_base_url = os.getenv("DEEPSEEK_BASE_URL", DEFAULT_DEEPSEEK_BASE_URL)
    configs = _parse_llm_api_configs(
        env_text,
        default_base_url=default_base_url,
        default_model=DEFAULT_MODEL_NAME,
    )
    if configs:
        return configs

    indexed_configs = _parse_indexed_llm_api_configs(
        os.environ,
        default_base_url=default_base_url,
        default_model=DEFAULT_MODEL_NAME,
    )
    if indexed_configs:
        return indexed_configs

    # 没有项目 .env 时，仍支持部署环境注入的单个 key。
    api_key = os.getenv("DEEPSEEK_API_KEY", "")
    if not api_key:
        return ()
    return ({
        "api_key": api_key,
        "base_url": default_base_url,
        "model": DEFAULT_MODEL_NAME,
    },)


LLM_API_CONFIGS = _load_llm_api_configs()
LLM_API_KEY_COUNT = len(LLM_API_CONFIGS)

# 兼容尚未迁移的旧调用方：默认暴露最后一组配置（当前 .env 中是可用的第三组）。
DEEPSEEK_API_KEY = LLM_API_CONFIGS[-1]["api_key"] if LLM_API_CONFIGS else os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = LLM_API_CONFIGS[-1]["base_url"] if LLM_API_CONFIGS else os.getenv(
    "DEEPSEEK_BASE_URL", DEFAULT_DEEPSEEK_BASE_URL
)

_llm_rotation_lock = threading.Lock()
_llm_rotation_index = 0


def next_llm_api_config() -> Dict[str, str]:
    """以线程安全的轮询方式取得下一组 API 配置。"""
    global _llm_rotation_index
    if not LLM_API_CONFIGS:
        return {
            "api_key": DEEPSEEK_API_KEY,
            "base_url": DEEPSEEK_BASE_URL,
            "model": DEFAULT_MODEL_NAME,
        }

    with _llm_rotation_lock:
        item = LLM_API_CONFIGS[_llm_rotation_index % len(LLM_API_CONFIGS)]
        _llm_rotation_index += 1
    return dict(item)

# You.com API配置
YDC_API_KEY = os.getenv("YDC_API_KEY", "")

# 其他配置
TUSHARE_TOKEN = os.getenv("TUSHARE_TOKEN", "")

# 股票数据源配置
DEFAULT_PERIOD = "1y"  # 默认获取1年数据
DEFAULT_INTERVAL = "1d"  # 默认日线数据

# MiniQMT量化交易配置
MINIQMT_CONFIG = {
    'enabled': os.getenv("MINIQMT_ENABLED", "false").lower() == "true",
    'account_id': os.getenv("MINIQMT_ACCOUNT_ID", ""),
    'host': os.getenv("MINIQMT_HOST", "127.0.0.1"),
    'port': int(os.getenv("MINIQMT_PORT", "58610")),
}

# TDX股票数据API配置项目地址github.com/oficcejo/tdx-api
TDX_CONFIG = {
    'enabled': os.getenv("TDX_ENABLED", "false").lower() == "true",
    'base_url': os.getenv("TDX_BASE_URL", "http://192.168.1.222:8181"),
}
