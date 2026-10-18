"""从源码自动提取提示词生成 TOML

适用于「纯变量插值、无条件拼装」的提示词：直接从 AST 拿到 f-string 的
字面段和插值段，重建成 Jinja 模板。比人工转抄可靠——不会漏掉行尾空白，
也不会把 {{ }} 转义弄错。

有条件拼装（if 有数据 then 换个说法）的提示词不适用，仍需手写模板。

用法见 __main__ 段。
"""
from __future__ import annotations

import ast
import pathlib
import re


def _enclosing_function(tree, lineno):
    best = None
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if fn.lineno <= lineno <= (fn.end_lineno or fn.lineno):
                if best is None or fn.lineno > best.lineno:
                    best = fn
    return best


def extract(path: str, func_name: str, var_map: dict[str, str] | None = None):
    """返回 (system, user_template, max_tokens, temperature)"""
    src = pathlib.Path(path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    var_map = var_map or {}

    fn = next(f for f in ast.walk(tree)
              if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
              and f.name == func_name)

    # 1. 找 f-string 提示词
    joined = None
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.JoinedStr):
            ids = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if any("prompt" in i.lower() for i in ids):
                joined = node.value
                break
    if joined is None:
        raise ValueError(f"{func_name}: 没找到 prompt 的 f-string")

    parts = []
    for v in joined.values:
        if isinstance(v, ast.Constant):
            parts.append(v.value)          # 已由 Python 解转义，{{ 变成 {
        else:
            if v.format_spec or v.conversion != -1:
                raise ValueError(f"{func_name}: 含格式说明符/转换，需手写模板")
            expr = ast.get_source_segment(src, v.value)
            parts.append("\x00" + var_map.get(expr, expr) + "\x01")

    body = "".join(parts)
    # 字面段里若出现 {{ }} {% %}，会被 Jinja 误解析，必须先转义
    for bad in ("{{", "}}", "{%", "%}"):
        if bad in body.replace("\x00", "").replace("\x01", ""):
            raise ValueError(f"{func_name}: 字面文本含 {bad}，需手写模板")
    body = body.replace("\x00", "{{ ").replace("\x01", " }}")

    # 2. 找 system prompt
    system = None
    for node in ast.walk(fn):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            if "role" in keys and "content" in keys:
                d = dict(zip(keys, node.values))
                r = d.get("role")
                if isinstance(r, ast.Constant) and r.value == "system":
                    c = d.get("content")
                    if isinstance(c, ast.Constant):
                        system = c.value
                        break
    if system is None:
        raise ValueError(f"{func_name}: 没找到 system prompt")

    # 3. 找 call_api 的参数
    max_tokens, temperature = 2000, 0.7
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "call_api":
            for kw in node.keywords:
                if kw.arg == "max_tokens" and isinstance(kw.value, ast.Constant):
                    max_tokens = kw.value.value
                if kw.arg == "temperature" and isinstance(kw.value, ast.Constant):
                    temperature = kw.value.value
            break

    return system, body, max_tokens, temperature


def write_toml(out_path: str, name: str, description: str,
               system: str, user: str, max_tokens: int, temperature: float,
               note: str = ""):
    if "'''" in system or "'''" in user:
        raise ValueError(f"{name}: 提示词含 ''' ，与 TOML 字面串冲突")
    p = pathlib.Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    # TOML 会吃掉紧跟 ''' 的那个换行——也就是我们下面写的 "'''\n" 里的 \n。
    # user 自带的前导换行不受影响，因此这里不需要额外补。
    p.write_text(
        f'name = "{name}"\n'
        f"version = 1\n"
        f'description = "{description}"\n\n'
        f"params = {{ max_tokens = {max_tokens}, temperature = {temperature} }}\n\n"
        f"system = '''\n{system.strip()}\n'''\n\n"
        + (f"{note}\n" if note else "")
        + f"user = '''\n{user}'''\n",
        encoding="utf-8")
    return p


if __name__ == "__main__":
    JOBS = [
        # (源文件, 函数名, 提示词名, 描述, 变量映射)
        ("macro_cycle_agents.py", "kondratieff_wave_agent",
         "macro_cycle.kondratieff", "康波长波周期：60年长周期定位与战略配置", {}),
        ("macro_cycle_agents.py", "merrill_lynch_clock_agent",
         "macro_cycle.merrill_clock", "美林投资时钟（中国化）：经济增长×通胀×政策三维", {}),
        ("macro_cycle_agents.py", "china_policy_agent",
         "macro_cycle.china_policy", "中国政策研究：货币/财政/产业政策意图与投资含义", {}),
        ("macro_cycle_agents.py", "chief_macro_strategist_agent",
         "macro_cycle.chief_strategist", "首席宏观策略师：康波×时钟×政策三维合一",
         {"kondratieff_report": "kondratieff", "merrill_report": "merrill",
          "policy_report": "policy"}),

        ("main_force_analysis.py", "_fund_flow_overall_analysis",
         "main_force.fund_flow", "资金面整体分析：批量主力净流入股票的资金特征",
         {"len(df)": "row_count", "data_table": "data_table"}),
        ("main_force_analysis.py", "_industry_overall_analysis",
         "main_force.industry", "行业板块整体分析：热点板块与集中度",
         {"len(df)": "row_count"}),
        ("main_force_analysis.py", "_fundamental_overall_analysis",
         "main_force.fundamental", "基本面整体分析：批量标的的财务质量",
         {"len(df)": "row_count"}),
        ("main_force_analysis.py", "_select_best_stocks",
         "main_force.select_best", "精选个股：综合三位分析师意见选出最优标的",
         {"len(df)": "row_count"}),
    ]
    for path, func, name, desc, vmap in JOBS:
        try:
            system, user, mt, temp = extract(path, func, vmap)
            domain, stem = name.split(".")
            out = write_toml(f"prompts/{domain}/{stem}.toml", name, desc,
                             system, user, mt, temp)
            print(f"  ✓ {name:<32} → {out}  (system {len(system)}字, user {len(user)}字)")
        except Exception as e:
            print(f"  ❌ {name}: {e}")
