"""提示词集中管理。

## 为什么独立成包

改造前，38 处提示词散在 10 个文件里：同一批股票分析师，3 个的提示词在
`deepseek_client.py`、3 个在 `ai_agents.py`，分界线是历史顺序而非设计。
更麻烦的是「有数据说一套、没数据说另一套」这类**提示词逻辑**被写成了
Python 的 if 语句，导致改一句话必须改代码。

现在提示词是数据：`prompts/<域>/<名字>.toml`，内容用 Jinja2 模板表达，
调用方只负责准备数据、不负责组织文字。

## 用法

    from prompts import render
    messages, params = render("stock.fundamental",
                              stock=stock_info, quarterly=quarterly_text)
    return self.call_api(messages, **params)

## 文件格式

    name = "stock.fundamental"
    version = 1

    [params]                    # 跟着提示词走，不再是调用点的魔数
    max_tokens = 4000
    temperature = 0.7

    system = '''...'''          # 角色设定
    user = '''...'''            # Jinja2 模板

TOML 的 ''' 是字面量多行串，不处理转义，正好容纳含引号和 {{ }} 的提示词。
tomllib 是 Python 3.11+ 标准库，本项目（本地与 Docker 均为 3.12）零新增依赖。

## 未定义变量会报错

Environment 用 StrictUndefined：模板里写了 `{{ stcok.symbol }}` 这种拼写错误
会当场抛 UndefinedError，而不是静默渲染成空串发给模型。允许缺省的字段
显式写 `| default('N/A')`。
"""
from __future__ import annotations

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 及以下使用兼容包
    import tomli as tomllib
from pathlib import Path
from typing import Any

from jinja2 import Environment, StrictUndefined

_DIR = Path(__file__).parent

# trim_blocks / lstrip_blocks：让 {% if %} 这类块标签不残留自己所在行的空白，
#   `{% if x %}\n内容\n{% endif %}` 在 x 为真时渲染成 "内容\n"、为假时渲染成 ""。
#   没有它们，条件块会凭空多出换行，与改造前的提示词对不上。
# keep_trailing_newline：保留模板末尾换行，避免渲染结果与原提示词差一个 \n
_env = Environment(
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)
# 研究材料和证据编号以中文保存。tojson 默认会把中文转成 \\u 转义序列，
# 对模型和人工审阅都不友好；这里统一保持可读的 UTF-8 JSON。
_env.policies["json.dumps_kwargs"] = {"ensure_ascii": False}

_cache: dict[str, dict] = {}


class PromptNotFound(KeyError):
    """提示词不存在。名字形如 '域.名字'，对应 prompts/域/名字.toml"""


def _path_of(name: str) -> Path:
    parts = name.split(".")
    if len(parts) != 2:
        raise PromptNotFound(f"提示词名应为 '域.名字' 形式，收到: {name!r}")
    return _DIR / parts[0] / f"{parts[1]}.toml"


def load(name: str) -> dict[str, Any]:
    """读取提示词定义（带缓存）"""
    if name in _cache:
        return _cache[name]
    path = _path_of(name)
    if not path.exists():
        raise PromptNotFound(f"找不到提示词 {name!r}（期望路径 {path}）")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    for field in ("system", "user"):
        if field not in data:
            raise ValueError(f"{path} 缺少必需字段 {field!r}")
    _cache[name] = data
    return data


def render(name: str, **ctx: Any) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """渲染成 (messages, params)

    params 可直接展开给 call_api：call_api(messages, **params)
    """
    data = load(name)
    system = _env.from_string(data["system"]).render(**ctx).strip()
    user = _env.from_string(data["user"]).render(**ctx)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    return messages, dict(data.get("params", {}))


def all_names() -> list[str]:
    """列出全部提示词，供测试遍历"""
    return sorted(
        f"{p.parent.name}.{p.stem}"
        for p in _DIR.rglob("*.toml")
    )


def clear_cache() -> None:
    """清空缓存。改完 .toml 不重启即可生效，便于调试"""
    _cache.clear()
