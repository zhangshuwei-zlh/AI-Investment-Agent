"""提示词迁移的通用验证工具

用法（每个业务域一个 golden_<域>.py，定义 CASES 后调用 run）：

    from scripts.prompt_validation.prompt_migration import run
    run("news_flow", CASES)

    venv/bin/python golden_news_flow.py before   # 改造前抓基线
    venv/bin/python golden_news_flow.py after    # 改造后逐字节比对

原理：把 DeepSeekClient.call_api 换成记录器，于是每个 agent 方法照常执行，
但不发网络请求，只把它构造出来的 messages 和参数留下。改造前后各跑一次，
比对两次的记录——一致就说明提示词在重构中一个字都没变。

数据格式化函数若在别的模块里，各域自行在 CASES 定义前打桩。
"""
from __future__ import annotations

import difflib
import json
import sys
from pathlib import Path
from typing import Callable

OUT_DIR = Path("/tmp/prompt_golden")
OUT_DIR.mkdir(exist_ok=True)

# 各域构造假数据时统一用它代表「格式化后的数据块」
SENTINEL = "<<FORMATTED_DATA>>"


def _install_recorder(current: list, captured: dict):
    """把 call_api 换成记录器，返回原函数以便需要时还原"""
    from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient

    original = DeepSeekClient.call_api

    def recorder(self, messages, model=None, temperature=0.7, max_tokens=2000):
        # 记录该用例内的每一次调用：有些 agent 是两段式（先要JSON再要文稿），
        # 只记第一次会漏掉后半段的提示词
        calls = captured.setdefault(current[0], [])
        calls.append({
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        })
        # 返回一段合法 JSON，让依赖 _extract_json / _parse_json_response 的
        # agent 能走完后续分支
        return '{"_stub": true}'

    DeepSeekClient.call_api = recorder
    return original


def capture(cases: dict[str, Callable]) -> dict:
    """执行每个用例，记录它构造的全部提示词"""
    current = [None]
    captured: dict = {}
    _install_recorder(current, captured)

    for name, fn in cases.items():
        current[0] = name
        try:
            fn()
        except Exception as e:
            captured.setdefault(name, {"error": f"{type(e).__name__}: {e}"})
        if name not in captured:
            captured[name] = {"error": "该用例没有触发任何 call_api 调用"}
    return captured


def _calls(rec):
    """兼容单次记录（dict）与多次记录（list）两种形态"""
    if isinstance(rec, list):
        return rec
    if isinstance(rec, dict) and "messages" in rec:
        return [rec]
    return []


def _diff(before: dict, after: dict) -> int:
    bad = 0
    for key in before:
        b, a = before.get(key), after.get(key)
        bc, ac = _calls(b), _calls(a)
        # 迁移后的捕获器统一用 list 记录调用，旧基线可能是单个 dict。
        # 比较规范化后的调用列表，避免仅因外层容器类型变化误报。
        if bc == ac and (bc or b == a):
            continue
        bad += 1
        print(f"\n❌ {key} 有差异:")
        if len(bc) != len(ac):
            print(f"   调用次数: {len(bc)} → {len(ac)}")
        for idx in range(max(len(bc), len(ac))):
            bi = bc[idx] if idx < len(bc) else {}
            ai = ac[idx] if idx < len(ac) else {}
            if bi == ai:
                continue
            if len(bc) > 1 or len(ac) > 1:
                print(f"   —— 第 {idx + 1} 次调用 ——")
            if bi.get("max_tokens") != ai.get("max_tokens") or \
               bi.get("temperature") != ai.get("temperature"):
                print(f"   参数: max_tokens {bi.get('max_tokens')}→{ai.get('max_tokens')}, "
                      f"temperature {bi.get('temperature')}→{ai.get('temperature')}")
            bt = "\n".join(m["content"] for m in bi.get("messages", [])) or str(bi)
            at = "\n".join(m["content"] for m in ai.get("messages", [])) or str(ai)
            for line in list(difflib.unified_diff(
                    bt.split("\n"), at.split("\n"),
                    fromfile="改造前", tofile="改造后", lineterm="", n=1))[:40]:
                print("   " + line)

    missing = set(before) - set(after)
    extra = set(after) - set(before)
    if missing:
        print(f"\n❌ 改造后缺少用例: {sorted(missing)}")
        bad += len(missing)
    if extra:
        print(f"\n⚠️ 改造后多出用例: {sorted(extra)}")
    return bad


def run(domain: str, cases: dict[str, Callable]) -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "before"
    data = capture(cases)
    path = OUT_DIR / f"{domain}.{mode}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n已抓取 {len(data)} 个用例 → {path}")
    for k, v in data.items():
        if isinstance(v, dict) and "error" in v:
            print(f"  ⚠️ {k}: {v['error']}")
            continue
        calls = _calls(v)
        for i, c in enumerate(calls, 1):
            n = sum(len(m["content"]) for m in c["messages"])
            tag = f"{k}#{i}" if len(calls) > 1 else k
            print(f"  {tag:<26} {n:>6} 字符  max_tokens={c['max_tokens']} temp={c['temperature']}")

    if mode != "after":
        return 0

    before_path = OUT_DIR / f"{domain}.before.json"
    if not before_path.exists():
        print(f"\n❌ 找不到基线 {before_path}，请先在改造前跑一次 before")
        return 1
    before = json.loads(before_path.read_text(encoding="utf-8"))
    bad = _diff(before, data)
    print("\n" + "=" * 60)
    if bad:
        print(f"⚠️ {bad}/{len(before)} 个样本存在差异（见上）")
    else:
        print(f"✅ 全部 {len(before)} 个样本逐字节一致")
    return 1 if bad else 0
