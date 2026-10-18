"""
宏观分析板块 - AI智能体
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List

from stock_platform.infrastructure.configuration import runtime as config
from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient
import prompts


class MacroAnalysisAgents:
    """宏观分析多智能体"""

    def __init__(self, model: str | None = None) -> None:
        self.model = model or config.DEFAULT_MODEL_NAME
        self.client = DeepSeekClient(model=self.model)

    def macro_analyst_agent(self, context_text: str) -> Dict[str, Any]:
        messages, params = prompts.render(
            "macro_analysis.macro", context_text=context_text)
        return self._call_text(
            messages, params,
            agent_name="宏观总量分析师",
            focus_areas=["增长", "通胀", "就业", "地产", "信用"],
        )

    def policy_analyst_agent(self, context_text: str) -> Dict[str, Any]:
        messages, params = prompts.render(
            "macro_analysis.policy", context_text=context_text)
        return self._call_text(
            messages, params,
            agent_name="政策流动性分析师",
            focus_areas=["货币", "财政", "产业政策", "估值", "风格"],
        )

    def sector_mapper_agent(self, context_text: str, rule_view: Dict[str, Any], sector_pool: List[str]) -> Dict[str, Any]:
        messages, params = prompts.render(
            "macro_analysis.sector_select",
            context_text=context_text,
            rule_view_json=json.dumps(rule_view, ensure_ascii=False, indent=2),
            sector_pool=sector_pool,
        )
        structured = self._call_json(
            messages, params,
            fallback=rule_view,
        )
        report_messages, report_params = prompts.render(
            "macro_analysis.sector_report",
            structured_json=json.dumps(structured, ensure_ascii=False, indent=2),
        )
        analysis = self.client.call_api(report_messages, **report_params)
        return {
            "agent_name": "行业映射分析师",
            "agent_role": "将宏观变量映射为A股行业利好与利空方向",
            "analysis": analysis,
            "structured": structured,
            "focus_areas": ["行业轮动", "顺周期", "红利", "科技成长"],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    def stock_selector_agent(
        self,
        context_text: str,
        sector_view: Dict[str, Any],
        stock_candidates: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        candidate_text = json.dumps(stock_candidates, ensure_ascii=False, indent=2)
        messages, params = prompts.render(
            "macro_analysis.stock_select",
            context_text=context_text,
            sector_view_json=json.dumps(sector_view, ensure_ascii=False, indent=2),
            candidates_json=candidate_text,
        )
        fallback = {
            "recommended_stocks": stock_candidates[:6],
            "watchlist": stock_candidates[6:10],
        }
        structured = self._call_json(
            messages, params,
            fallback=fallback,
        )
        report_messages, report_params = prompts.render(
            "macro_analysis.stock_report",
            structured_json=json.dumps(structured, ensure_ascii=False, indent=2),
        )
        analysis = self.client.call_api(report_messages, **report_params)
        return {
            "agent_name": "优质标的分析师",
            "agent_role": "从宏观受益方向中筛选更适合当前环境的A股标的",
            "analysis": analysis,
            "structured": structured,
            "focus_areas": ["候选股筛选", "风险收益比", "风格适配"],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    def chief_strategist_agent(
        self,
        context_text: str,
        macro_report: str,
        policy_report: str,
        sector_view: Dict[str, Any],
        stock_view: Dict[str, Any],
    ) -> Dict[str, Any]:
        messages, params = prompts.render(
            "macro_analysis.chief_strategist",
            context_text=context_text,
            macro_report=macro_report,
            policy_report=policy_report,
            sector_view_json=json.dumps(sector_view, ensure_ascii=False, indent=2),
            stock_view_json=json.dumps(stock_view, ensure_ascii=False, indent=2),
        )
        return self._call_text(
            messages, params,
            agent_name="首席策略官",
            focus_areas=["总策略", "行业配置", "选股落地", "风险提示"],
            max_tokens=4200,
            temperature=0.45,
        )

    def _call_text(
        self,
        messages: List[Dict[str, str]],
        params: Dict[str, Any],
        agent_name: str,
        focus_areas: List[str],
        max_tokens: int = 3200,
        temperature: float = 0.45,
    ) -> Dict[str, Any]:
        # 参数由提示词文件声明；保留形参作为兼容兜底，避免旧调用改变行为。
        call_params = dict(params or {})
        call_params.setdefault("max_tokens", max_tokens)
        call_params.setdefault("temperature", temperature)
        analysis = self.client.call_api(messages, **call_params)
        return {
            "agent_name": agent_name,
            "analysis": analysis,
            "focus_areas": focus_areas,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _call_json(
        self,
        messages: List[Dict[str, str]],
        params: Dict[str, Any],
        fallback: Dict[str, Any],
        max_tokens: int = 2800,
    ) -> Dict[str, Any]:
        call_params = dict(params or {})
        call_params.setdefault("max_tokens", max_tokens)
        call_params.setdefault("temperature", 0.2)
        response = self.client.call_api(messages, **call_params)
        parsed = self._extract_json(response)
        if isinstance(parsed, dict):
            return parsed
        return fallback

    @staticmethod
    def _extract_json(text: str) -> Dict[str, Any] | None:
        if not text:
            return None
        text = text.strip()
        candidates = [text]

        fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
        candidates.extend(fenced)

        brace_match = re.search(r"(\{.*\})", text, re.S)
        if brace_match:
            candidates.append(brace_match.group(1))

        for candidate in candidates:
            try:
                return json.loads(candidate)
            except Exception:
                continue
        return None
