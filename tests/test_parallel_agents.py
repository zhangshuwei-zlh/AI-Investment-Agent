"""并发分析师的行为验证（不调用真实API）

覆盖计划里的验证点 2（顺序稳定）与验证点 3（失败路径），
用桩替换6个分析师方法，因此不消耗任何API额度。

运行：venv/bin/python test_parallel_agents.py
"""
import time
import threading

from stock_platform.agents.stock_analysis_agents import StockAnalysisAgents
from stock_platform.infrastructure.llm.deepseek_client import (
    API_FAILURE_PREFIX,
    API_MAX_CONCURRENT,
    LLMCallError,
)

STOCK_INFO = {"symbol": "600547", "name": "山东黄金"}


def _make_agents(behavior):
    """behavior: {result_key: ('ok'|'fail'|'raise', 耗时秒)}

    用桩替换6个分析师方法，故意让耗时倒序——最后一个分析师最快完成，
    以此暴露"按完成顺序收集结果"的bug。
    """
    agents = StockAnalysisAgents.__new__(StockAnalysisAgents)  # 跳过 __init__，不建客户端

    method_map = {
        "technical": "technical_analyst_agent",
        "fundamental": "fundamental_analyst_agent",
        "fund_flow": "fund_flow_analyst_agent",
        "risk_management": "risk_management_agent",
        "market_sentiment": "market_sentiment_agent",
        "news": "news_analyst_agent",
    }
    display = {k: n for k, _s, _d, n in StockAnalysisAgents.ANALYST_ORDER}

    concurrency = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def make_stub(key):
        mode, delay = behavior.get(key, ("ok", 0.05))

        def stub(*_args, **_kwargs):
            with lock:
                concurrency["now"] += 1
                concurrency["peak"] = max(concurrency["peak"], concurrency["now"])
            try:
                time.sleep(delay)
                if mode == "raise":
                    raise RuntimeError(f"{key} 模拟崩溃")
                analysis = (f"{API_FAILURE_PREFIX}: 模拟401" if mode == "fail"
                            else f"{display[key]}的正常报告")
                return {"agent_name": display[key], "analysis": analysis}
            finally:
                with lock:
                    concurrency["now"] -= 1
        return stub

    for key, name in method_map.items():
        setattr(agents, name, make_stub(key))
    return agents, concurrency


def _run(agents):
    return agents.run_multi_agent_analysis(
        STOCK_INFO, None, {}, enabled_analysts={k: True for k in
                                                ("technical", "fundamental", "fund_flow",
                                                 "risk", "sentiment", "news")})


EXPECTED_ORDER = ["technical", "fundamental", "fund_flow",
                  "risk_management", "market_sentiment", "news"]


def test_order_stable_and_concurrent():
    """耗时倒序时，结果顺序仍须是 ANALYST_ORDER，且确实并发了"""
    # 第一个最慢(0.5s)、最后一个最快(0.01s)：串行实现下顺序恰好正确，
    # 按完成顺序收集则会完全倒过来
    delays = [0.50, 0.40, 0.30, 0.20, 0.10, 0.01]
    behavior = {k: ("ok", d) for k, d in zip(EXPECTED_ORDER, delays)}

    agents, conc = _make_agents(behavior)
    t0 = time.time()
    results = _run(agents)
    elapsed = time.time() - t0

    assert list(results.keys()) == EXPECTED_ORDER, f"顺序错乱: {list(results.keys())}"
    assert all(not v.get("failed") for v in results.values())
    # 串行需 1.51s；并发上限4 时约为 max(前4批) + 尾批 ≈ 0.5~0.7s
    assert elapsed < 1.0, f"未真正并发，耗时 {elapsed:.2f}s"
    assert conc["peak"] > 1, f"峰值并发仅 {conc['peak']}"
    print(f"✅ 顺序稳定 + 并发生效（耗时 {elapsed:.2f}s vs 串行 1.51s，峰值并发 {conc['peak']}）")


def test_order_stable_repeated():
    """重复运行两次，键序一致（计划验证点2）"""
    runs = []
    for _ in range(2):
        agents, _ = _make_agents({k: ("ok", 0.05) for k in EXPECTED_ORDER})
        runs.append(list(_run(agents).keys()))
    assert runs[0] == runs[1] == EXPECTED_ORDER, f"两次运行顺序不一致: {runs}"
    print("✅ 重复运行键序一致")


def test_partial_failure_excluded_from_discussion():
    """部分失败：失败者被标记，且不进入讨论提示词"""
    behavior = {k: ("ok", 0.02) for k in EXPECTED_ORDER}
    behavior["fundamental"] = ("fail", 0.02)   # call_api 吞异常成字符串
    behavior["news"] = ("raise", 0.02)         # 方法直接抛异常

    agents, _ = _make_agents(behavior)
    results = _run(agents)

    assert list(results.keys()) == EXPECTED_ORDER, "失败不应打乱顺序"
    assert results["fundamental"]["failed"] is True, "字符串型失败未被识别"
    assert results["news"]["failed"] is True, "异常型失败未被捕获"
    assert not results["technical"].get("failed")

    # 讨论只应拼接成功者。桩掉 call_api 以捕获实际提示词
    captured = {}

    class FakeClient:
        def call_api(self, messages, **kw):
            captured["prompt"] = messages[1]["content"]
            return "讨论结果"

    agents.deepseek_client = FakeClient()
    discussion = agents.conduct_team_discussion(results, STOCK_INFO)

    prompt = captured["prompt"]
    assert "基本面分析师报告" not in prompt, "失败者的报告仍被拼进提示词"
    assert "新闻分析师报告" not in prompt
    assert "技术分析师报告" in prompt
    assert API_FAILURE_PREFIX not in prompt, "错误信息泄漏进提示词"
    assert "缺席" in prompt, "未告知模型哪些维度缺失"
    assert discussion == "讨论结果"
    print("✅ 部分失败：标记正确、错误信息不进提示词、缺席已告知")


def test_all_failed_raises_before_spending_calls():
    """全部失败：抛异常而非发起讨论调用（此前会白烧2次调用）"""
    agents, _ = _make_agents({k: ("fail", 0.02) for k in EXPECTED_ORDER})
    results = _run(agents)
    assert all(v["failed"] for v in results.values())

    calls = []

    class CountingClient:
        def call_api(self, messages, **kw):
            calls.append(1)
            return "不该被调用"

    agents.deepseek_client = CountingClient()
    try:
        agents.conduct_team_discussion(results, STOCK_INFO)
    except LLMCallError as e:
        assert not calls, "全员失败时仍发起了API调用"
        print(f"✅ 全员失败：抛 LLMCallError 且零API调用（{str(e)[:30]}...）")
    else:
        raise AssertionError("全员失败时应抛 LLMCallError")


def test_failed_analyst_is_exportable():
    """失败记录必须能被PDF/Markdown导出消费

    并发新增的失败分支曾往 analysis 里写 None，导致 PDF 导出
    在 analysis_text.replace() 处崩溃、Markdown 渲染出字符串 "None"。
    """
    behavior = {k: ("ok", 0.02) for k in EXPECTED_ORDER}
    behavior["fundamental"] = ("raise", 0.02)   # 异常型
    behavior["fund_flow"] = ("fail", 0.02)      # 字符串型
    agents, _ = _make_agents(behavior)
    results = _run(agents)

    for key in ("fundamental", "fund_flow"):
        analysis = results[key]["analysis"]
        assert isinstance(analysis, str), f"{key} 的 analysis 不是字符串: {type(analysis)}"
        assert "未能完成分析" in analysis, f"{key} 未给出明示失败的文案"
        assert results[key]["error"], f"{key} 未保留原始报错"
    # 原始报错不应被当成报告正文导出
    assert not results["fund_flow"]["analysis"].startswith(API_FAILURE_PREFIX)

    stock = {"name": "山东黄金", "symbol": "600547"}
    from stock_platform.infrastructure.reporting.pdf_generator import (
        create_pdf_report,
        generate_markdown_report,
    )
    md = generate_markdown_report(stock, results, "讨论", {"rating": "持有"})
    assert "\nNone\n" not in md, "Markdown 渲染出了 None"
    create_pdf_report(stock, results, "讨论", {"rating": "持有"})  # 不抛异常即通过
    print("✅ 失败记录可被 Markdown/PDF 正常导出")


def test_disabled_analysts_absent():
    """未启用的分析师不出现在结果里，顺序仍按 ANALYST_ORDER"""
    agents, _ = _make_agents({k: ("ok", 0.02) for k in EXPECTED_ORDER})
    results = agents.run_multi_agent_analysis(
        STOCK_INFO, None, {},
        enabled_analysts={"technical": True, "fundamental": False,
                          "fund_flow": True, "risk": False,
                          "sentiment": True, "news": False})
    assert list(results.keys()) == ["technical", "fund_flow", "market_sentiment"], list(results.keys())
    print("✅ 分析师开关生效且顺序正确")


if __name__ == "__main__":
    print(f"全局并发上限 API_MAX_CONCURRENT = {API_MAX_CONCURRENT}\n")
    for fn in (test_order_stable_and_concurrent,
               test_order_stable_repeated,
               test_partial_failure_excluded_from_discussion,
               test_all_failed_raises_before_spending_calls,
               test_failed_analyst_is_exportable,
               test_disabled_analysts_absent):
        fn()
    print("\n全部通过")
