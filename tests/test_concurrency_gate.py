"""验证全局并发闸门：批量模式下不会出现请求风暴（不消耗API额度）

计划里指出的风险：批量分析已有 ThreadPoolExecutor(max_workers=3)，
内层再并发6个分析师 → 3×6=18 路并发打向API。
本测试桩掉真正的网络调用，走完整的 call_api → _api_gate 路径，
测量全进程峰值并发是否被压在 API_MAX_CONCURRENT 以内。

运行：venv/bin/python test_concurrency_gate.py
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import stock_platform.infrastructure.llm.deepseek_client as deepseek_client
from stock_platform.infrastructure.llm.deepseek_client import API_MAX_CONCURRENT, DeepSeekClient

_state = {"now": 0, "peak": 0}
_lock = threading.Lock()


class _FakeResponse:
    class _Choice:
        class _Msg:
            content = "桩响应"
        message = _Msg()
    choices = [_Choice()]


def _fake_create(**kwargs):
    """替换真实的 chat.completions.create，只记录并发数"""
    with _lock:
        _state["now"] += 1
        _state["peak"] = max(_state["peak"], _state["now"])
    time.sleep(0.05)          # 模拟网络往返
    with _lock:
        _state["now"] -= 1
    return _FakeResponse()


def test_gate_caps_batch_fanout():
    client = DeepSeekClient.__new__(DeepSeekClient)   # 跳过 __init__，不建真实客户端
    client.model = "stub"

    class _Completions:
        create = staticmethod(_fake_create)

    class _Chat:
        completions = _Completions()

    class _Client:
        chat = _Chat()

    client.client = _Client()

    msgs = [{"role": "user", "content": "x"}]

    def one_stock():
        """模拟单只股票的6个分析师并发"""
        with ThreadPoolExecutor(max_workers=6) as ex:
            list(ex.map(lambda _: client.call_api(msgs), range(6)))

    # 模拟批量：3只股票并行，每只内部6个分析师 → 未加闸门时峰值18
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(lambda _: one_stock(), range(3)))
    elapsed = time.time() - t0

    assert _state["peak"] <= API_MAX_CONCURRENT, (
        f"峰值并发 {_state['peak']} 超过闸门上限 {API_MAX_CONCURRENT}")
    assert _state["peak"] == API_MAX_CONCURRENT, (
        f"闸门未跑满，峰值仅 {_state['peak']}，可能未真正并发")
    print(f"✅ 18路请求被压到峰值 {_state['peak']} 路（上限 {API_MAX_CONCURRENT}），"
          f"18次调用耗时 {elapsed:.2f}s")


def test_gate_released_on_exception():
    """调用抛异常时闸门必须归还，否则批量跑几轮就会永久死锁"""
    client = DeepSeekClient.__new__(DeepSeekClient)
    client.model = "stub"

    def _boom(**kwargs):
        raise RuntimeError("模拟网络错误")

    class _Client:
        class chat:
            class completions:
                create = staticmethod(_boom)

    client.client = _Client()
    msgs = [{"role": "user", "content": "x"}]

    # 连续失败次数远超闸门容量；若信号量泄漏，这里会挂死
    for _ in range(API_MAX_CONCURRENT * 3):
        r = client.call_api(msgs)
        assert r.startswith(deepseek_client.API_FAILURE_PREFIX)

    # 闸门应回到满额：能一次性拿满所有名额
    acquired = [deepseek_client._api_gate.acquire(blocking=False)
                for _ in range(API_MAX_CONCURRENT)]
    for _ in range(sum(acquired)):
        deepseek_client._api_gate.release()
    assert all(acquired), f"信号量泄漏，只剩 {sum(acquired)}/{API_MAX_CONCURRENT} 个名额"
    print(f"✅ 异常路径不泄漏信号量（连续失败 {API_MAX_CONCURRENT * 3} 次后名额仍满）")


if __name__ == "__main__":
    test_gate_caps_batch_fanout()
    test_gate_released_on_exception()
    print("\n全部通过")
