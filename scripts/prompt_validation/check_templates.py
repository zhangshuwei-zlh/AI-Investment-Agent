"""只比对模板渲染结果与黄金样本，不触碰生产代码。

把「模板是否忠实」和「调用点改写是否正确」两件事拆开验证，
出问题时能立刻定位是哪一半。

用法：venv/bin/python check_templates.py
"""
import json
import difflib
from pathlib import Path

import prompts
from scripts.prompt_validation.capture_golden_prompts import (
    FINANCIAL,
    INDICATORS,
    SENTINEL,
    STOCK_INFO,
)

GOLDEN = json.loads(Path("/tmp/prompt_golden/before.json").read_text(encoding="utf-8"))

_DISPLAY = ["技术分析师", "基本面分析师", "资金面分析师",
            "风险管理师", "市场情绪分析师", "新闻分析师"]


def _reports(absent=()):
    present = [d for d in _DISPLAY if d not in absent]
    return present, "\n\n".join(f"【{d}报告】\n{d}的报告正文" for d in present)


_all_participants, _all_reports = _reports()
_some_participants, _some_reports = _reports(absent=["新闻分析师"])

CASES = {
    "technical": ("stock.technical", dict(stock=STOCK_INFO, ind=INDICATORS)),

    "fundamental.no_data": ("stock.fundamental",
                            dict(stock=STOCK_INFO, ratios=None, quarterly=None)),
    "fundamental.with_data": ("stock.fundamental",
                              dict(stock=STOCK_INFO,
                                   ratios=FINANCIAL["financial_ratios"],
                                   quarterly=SENTINEL)),

    "fund_flow.no_data": ("stock.fund_flow",
                          dict(stock=STOCK_INFO, ind=INDICATORS, fund_flow=None)),
    "fund_flow.with_data": ("stock.fund_flow",
                            dict(stock=STOCK_INFO, ind=INDICATORS, fund_flow=SENTINEL)),

    "risk.no_data": ("stock.risk", dict(stock=STOCK_INFO, ind=INDICATORS, risk=None)),
    "risk.with_data": ("stock.risk", dict(stock=STOCK_INFO, ind=INDICATORS, risk=SENTINEL)),

    "sentiment.no_data": ("stock.sentiment", dict(stock=STOCK_INFO, sentiment=None)),
    "sentiment.with_data": ("stock.sentiment", dict(stock=STOCK_INFO, sentiment=SENTINEL)),

    "news.no_data": ("stock.news", dict(stock=STOCK_INFO, news=None)),
    "news.with_data": ("stock.news", dict(stock=STOCK_INFO, news=SENTINEL)),

    "discussion.all_ok": ("stock.discussion",
                          dict(stock=STOCK_INFO, participants=_all_participants,
                               reports=_all_reports, absent=[])),
    "discussion.some_absent": ("stock.discussion",
                               dict(stock=STOCK_INFO, participants=_some_participants,
                                    reports=_some_reports, absent=["新闻分析师"])),

    "decision": ("stock.decision",
                 dict(stock=STOCK_INFO, ind=INDICATORS, discussion="讨论内容占位")),
}


def main():
    ok = bad = 0
    for case, (name, ctx) in CASES.items():
        gold = GOLDEN[case]
        try:
            messages, params = prompts.render(name, **ctx)
        except Exception as e:
            print(f"❌ {case}: 渲染异常 {type(e).__name__}: {e}")
            bad += 1
            continue

        problems = []
        for i, field in ((0, "system"), (1, "user")):
            got, want = messages[i]["content"], gold["messages"][i]["content"]
            if got != want:
                problems.append((field, want, got))
        if params.get("max_tokens") != gold["max_tokens"]:
            problems.append(("max_tokens", gold["max_tokens"], params.get("max_tokens")))
        if params.get("temperature") != gold["temperature"]:
            problems.append(("temperature", gold["temperature"], params.get("temperature")))

        if not problems:
            ok += 1
            print(f"✅ {case}")
            continue

        bad += 1
        print(f"❌ {case}")
        for field, want, got in problems:
            if not isinstance(want, str):
                print(f"     {field}: 期望 {want}，实际 {got}")
                continue
            print(f"     {field} 有差异:")
            for line in list(difflib.unified_diff(
                    want.split("\n"), got.split("\n"),
                    fromfile="黄金样本", tofile="模板渲染", lineterm="", n=1))[:30]:
                print("       " + line)

    print(f"\n{'='*50}\n{ok} 通过 / {bad} 失败 / 共 {len(CASES)}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
