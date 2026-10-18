import openai
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Any, Optional
from stock_platform.infrastructure.configuration import runtime as config
import prompts

# 全局API并发闸门。
# 项目中多处会并发调用大模型：单股分析的6个分析师、批量分析的线程池、
# 7个后台调度线程。它们共用同一个API配额，此前没有任何全局上限，
# 叠加起来容易触发服务端限流。此信号量为所有调用点统一兜底。
# 可通过 .env 的 LLM_MAX_CONCURRENT 调整。
API_MAX_CONCURRENT = int(os.getenv("LLM_MAX_CONCURRENT", "4"))
_api_gate = threading.BoundedSemaphore(API_MAX_CONCURRENT)


class LLMCallError(Exception):
    """大模型调用失败。用于让调用方区分"分析结果"与"调用出错"。"""
    pass


@dataclass(frozen=True)
class LLMCallMetrics:
    """单次模型请求的可观测指标；模型未返回 usage 时 Token 保持为空。"""

    latency_ms: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    model: str = ""
    success: bool = False


# call_api 失败时返回的字符串前缀。历史实现把异常吞成返回值，
# 38个调用点均未做检查，此常量供调用方识别这类伪结果。
API_FAILURE_PREFIX = "API调用失败"


class DeepSeekClient:
    """DeepSeek API客户端"""

    def __init__(self, model=None):
        self.model = model or config.DEFAULT_MODEL_NAME
        self.last_call_metrics = LLMCallMetrics(model=self.model)
        self.metrics_history: list[LLMCallMetrics] = []
        # 标记正常构造的客户端使用轮询池；保留对旧测试/集成代码手工注入
        # ``client.client`` 的兼容能力。
        self._rotation_enabled = True

    @staticmethod
    def _client_for(api_config: Dict[str, str]):
        """按 key 和地址创建 OpenAI 兼容客户端。"""
        return openai.OpenAI(
            api_key=api_config["api_key"],
            base_url=api_config["base_url"],
            # 部分中转站的WAF会屏蔽 openai SDK 默认的 "OpenAI/Python" User-Agent（返回403
            # "Your request was blocked."），覆盖为浏览器UA可绕过，对官方接口无影响
            default_headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/131.0.0.0 Safari/537.36"
            }
        )
        
    def call_api(self, messages: List[Dict[str, str]], model: Optional[str] = None,
                 temperature: float = 0.7, max_tokens: int = 2000,
                 response_format: Optional[Dict[str, Any]] = None) -> str:
        """调用DeepSeek API"""
        started = time.perf_counter()
        # 使用实例的模型，如果没有传入则使用默认模型
        model_to_use = model or self.model
        
        # 对于 reasoner 模型，自动增加 max_tokens
        if "reasoner" in model_to_use.lower() and max_tokens <= 2000:
            max_tokens = 8000  # reasoner 模型需要更多 tokens 来输出推理过程

        # 兼容旧的手工注入客户端（主要用于并发闸门测试及外部集成）。
        legacy_client = getattr(self, "client", None)
        if not getattr(self, "_rotation_enabled", False) and legacy_client is not None:
            try:
                with _api_gate:
                    request_body = {
                        "model": model_to_use, "messages": messages,
                        "temperature": temperature, "max_tokens": max_tokens,
                    }
                    if response_format:
                        request_body["response_format"] = response_format
                    response = legacy_client.chat.completions.create(**request_body)
                self._set_call_metrics(response, started, model_to_use, success=True)
                return self._response_text(response)
            except Exception as e:
                self._set_call_metrics(None, started, model_to_use, success=False)
                return f"{API_FAILURE_PREFIX}: {str(e)}"
        
        configs = config.LLM_API_CONFIGS
        if not configs:
            self._set_call_metrics(None, started, model_to_use, success=False)
            return f"{API_FAILURE_PREFIX}: 未配置可用的模型 API key"

        errors = []
        # 一次请求最多尝试每组配置一次：先轮询，失败后自动切换到下一组。
        for _ in range(len(configs)):
            api_config = config.next_llm_api_config()
            try:
                client = self._client_for(api_config)
                # 仅对网络调用限流，不包住提示词构造
                with _api_gate:
                    request_body = {
                        "model": model_to_use or api_config.get("model", config.DEFAULT_MODEL_NAME),
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    }
                    if response_format:
                        request_body["response_format"] = response_format
                    response = client.chat.completions.create(**request_body)

                self._set_call_metrics(response, started, model_to_use, success=True)
                return self._response_text(response)

            except Exception as e:
                # 错误信息用于诊断，但绝不把 key 写入返回值或日志。
                error_text = str(e).replace(api_config.get("api_key", ""), "***")
                errors.append(f"{api_config.get('base_url', 'unknown')}: {error_text}")

        self._set_call_metrics(None, started, model_to_use, success=False)
        return f"{API_FAILURE_PREFIX}: " + " | ".join(errors)

    def _set_call_metrics(self, response: Any, started: float, model: str, *, success: bool) -> None:
        usage = getattr(response, "usage", None)
        metrics = LLMCallMetrics(
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=self._usage_value(usage, "prompt_tokens"),
            completion_tokens=self._usage_value(usage, "completion_tokens"),
            total_tokens=self._usage_value(usage, "total_tokens"),
            model=model,
            success=success,
        )
        self.last_call_metrics = metrics
        self.metrics_history.append(metrics)

    @staticmethod
    def _usage_value(usage: Any, name: str) -> int | None:
        if isinstance(usage, dict):
            value = usage.get(name)
        else:
            value = getattr(usage, name, None) if usage is not None else None
        return int(value) if isinstance(value, (int, float)) else None

    def call_structured_json(self, messages: List[Dict[str, str]], *, json_schema: Dict[str, Any],
                             model: Optional[str] = None, temperature: float = 0,
                             max_tokens: int = 800) -> Dict[str, Any]:
        """请求模型按 JSON Schema 返回结构化结果。

        优先使用 OpenAI 兼容接口的 ``json_schema``。少数中转模型尚未支持该
        参数时，降级为 JSON object；两种方式都解析失败才由上层选择业务降级。
        """
        strict_format = {"type": "json_schema", "json_schema": json_schema}
        raw = self.call_api(
            messages, model=model, temperature=temperature, max_tokens=max_tokens,
            response_format=strict_format,
        )
        parsed = self._parse_json_object(raw)
        if parsed is not None:
            return parsed

        raw = self.call_api(
            messages, model=model, temperature=temperature, max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        parsed = self._parse_json_object(raw)
        if parsed is not None:
            return parsed
        raise LLMCallError(f"结构化输出解析失败：{raw[:500]}")

    @staticmethod
    def _parse_json_object(raw: str) -> Optional[Dict[str, Any]]:
        if not raw or raw.startswith(API_FAILURE_PREFIX):
            return None
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else None
        except json.JSONDecodeError:
            # 某些 reasoner 模型会把推理内容写在 JSON 前，尽可能仅提取对象部分。
            start, end = raw.find("{"), raw.rfind("}")
            if start < 0 or end <= start:
                return None
            try:
                value = json.loads(raw[start:end + 1])
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None

    @staticmethod
    def _response_text(response: Any) -> str:
        """提取普通模型和 reasoner 模型的文本响应。"""
        message = response.choices[0].message
        result = ""
        if hasattr(message, 'reasoning_content') and message.reasoning_content:
            result += f"【推理过程】\n{message.reasoning_content}\n\n"
        if message.content:
            result += message.content
        return result if result else "API返回空响应"
    
    def technical_analysis(self, stock_info: Dict, stock_data: Any, indicators: Dict) -> str:
        """技术面分析（兼容旧调用方，使用同一套后端技术事实构建器）。"""
        from stock_platform.research.technical_facts import build_technical_prompt_context

        prompt_context = build_technical_prompt_context({
            "stock_info": stock_info or {}, "stock_data": stock_data,
            "indicators": indicators or {}, "research_context": {},
        })
        messages, params = prompts.render("stock.technical", **prompt_context)
        return self.call_api(messages, **params)
    
    def fundamental_analysis(self, stock_info: Dict, financial_data: Dict = None, quarterly_data: Dict = None) -> str:
        """基本面分析（兼容旧调用方，使用同一套后端事实构建器）。"""
        from stock_platform.research.fundamental_facts import build_fundamental_prompt_context

        prompt_context = build_fundamental_prompt_context({
            "stock_info": stock_info or {},
            "financial_data": financial_data or {},
            "quarterly_data": quarterly_data or {},
            "research_context": {},
        })
        messages, params = prompts.render("stock.fundamental", **prompt_context)
        return self.call_api(messages, **params)
    
    def fund_flow_analysis(self, stock_info: Dict, indicators: Dict, fund_flow_data: Dict = None) -> str:
        """资金面分析"""
        fund_flow = None
        if fund_flow_data and fund_flow_data.get('data_success'):
            from stock_platform.data_sources.adapters.fund_flow_akshare import FundFlowAkshareDataFetcher
            fund_flow = FundFlowAkshareDataFetcher().format_fund_flow_for_ai(fund_flow_data)

        messages, params = prompts.render(
            "stock.fund_flow", stock=stock_info, ind=indicators, fund_flow=fund_flow)
        return self.call_api(messages, **params)
    
    
    def final_decision(self, comprehensive_discussion: str, stock_info: Dict, 
                      indicators: Dict) -> Dict[str, Any]:
        """最终投资决策"""
        messages, params = prompts.render(
            "legacy_stock.decision", stock=stock_info, ind=indicators,
            discussion=comprehensive_discussion)

        response = self.call_api(messages, **params)
        
        try:
            # 尝试解析JSON响应
            import re
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                decision_json = json.loads(json_match.group())
                return decision_json
            else:
                # 如果无法解析JSON，返回文本响应
                return {"decision_text": response}
        except:
            return {"decision_text": response}
