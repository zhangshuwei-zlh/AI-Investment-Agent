"""用户画像长期记忆：受控提取、证据留存与合并策略。

这不是“用户每研究一只股票就拥有该行业偏好”的行为日志。只有用户明确表达
偏好，或后续具备可审计的重复信号时，才允许更新长期画像。P0 先支持明确表达，
并为将来的重复行为信号保留 ``source_type`` 契约。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import re
from typing import Any, Protocol

import prompts
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, DeepSeekClient


INDUSTRIES = ("科技", "消费", "医药", "新能源", "金融", "制造")
RISK_VALUES = ("保守", "稳健", "进取", "未明确")
HORIZON_VALUES = ("短期", "中期", "长期", "未明确")
PROFILE_FIELDS = ("industry_preferences", "risk_preference", "investment_horizon")


@dataclass(frozen=True)
class ProfileCandidate:
    field: str
    value: list[str] | str
    confidence: float
    source_type: str
    operation: str = "replace"


class UserProfileExtractor(Protocol):
    def extract(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
    ) -> list[ProfileCandidate]: ...


class LLMUserProfileExtractor:
    """仅在规则发现“明确偏好表达”后调用的结构化 Extractor。"""

    def __init__(self, *, client: DeepSeekClient | None = None) -> None:
        self.client = client or DeepSeekClient()

    def extract(
        self,
        query: str,
        *,
        conversation_history: list[dict[str, str]],
        selected_model: str | None,
    ) -> list[ProfileCandidate]:
        messages, params = prompts.render(
            "investment.user_profile_extractor",
            user_query=query,
            conversation_history=conversation_history[-8:],
            industries=list(INDUSTRIES),
            risk_values=list(RISK_VALUES),
            horizon_values=list(HORIZON_VALUES),
        )
        raw = self.client.call_api(
            messages,
            model=selected_model or None,
            temperature=float(params.get("temperature", 0)),
            max_tokens=int(params.get("max_tokens", 350)),
        )
        return _parse_candidates(raw)


class UserProfileMemoryService:
    """将会话中的明确偏好转成可追溯的长期画像。

    单次“研究宁德时代”不会通过 ``has_explicit_profile_signal``，因而不会触发
    LLM，也不会写入科技偏好。这样既减少延迟，也把行为和偏好严格区分。
    """

    def __init__(self, *, database: Any, extractor: UserProfileExtractor | None = None) -> None:
        self.database = database
        self.extractor = extractor or LLMUserProfileExtractor()

    def observe(
        self,
        *,
        owner_id: str,
        query: str,
        conversation_history: list[dict[str, str]] | None = None,
        selected_model: str | None = None,
    ) -> dict[str, Any]:
        """观察一个用户输入，并在满足规则时更新画像。

        Extractor 不可用不会阻断正常对话：先保留原画像，再用保守的规则兜底。
        """
        profile = self.database.get_user_profile(owner_id)
        if not has_explicit_profile_signal(query):
            return {"updated": False, "reason": "no_explicit_preference_signal", "profile": profile, "updates": []}

        try:
            candidates = self.extractor.extract(
                query,
                conversation_history=conversation_history or [],
                selected_model=selected_model,
            )
        except Exception:
            candidates = _fallback_candidates(query)

        accepted = [candidate for candidate in candidates if _is_acceptable(candidate)]
        if not accepted:
            return {"updated": False, "reason": "no_valid_profile_candidate", "profile": profile, "updates": []}

        merged = _profile_values(profile)
        metadata = dict(profile.get("field_metadata") or {})
        updates: list[dict[str, Any]] = []
        for candidate in accepted:
            evidence_id = self.database.create_user_profile_evidence(
                owner_id=owner_id,
                field_name=candidate.field,
                value=candidate.value,
                confidence=candidate.confidence,
                source_type=candidate.source_type,
                source_text=query,
            )
            if not _merge_candidate(merged, metadata, candidate, evidence_id):
                continue
            updates.append({
                "field": candidate.field,
                "value": merged[candidate.field],
                "confidence": candidate.confidence,
                "evidence_ref": f"user_profile_evidence:{evidence_id}",
            })

        if not updates:
            return {"updated": False, "reason": "merge_policy_kept_existing_profile", "profile": profile, "updates": []}
        profile = self.database.upsert_user_profile(
            owner_id=owner_id,
            industry_preferences=merged["industry_preferences"],
            risk_preference=merged["risk_preference"],
            investment_horizon=merged["investment_horizon"],
            field_metadata=metadata,
        )
        return {"updated": True, "reason": "explicit_preference_saved", "profile": profile, "updates": updates}

    def get_context(self, owner_id: str) -> dict[str, Any]:
        """返回可注入 Workflow 的最小画像，不将原对话/证据文本送入模型。"""
        profile = self.database.get_user_profile(owner_id)
        values = _profile_values(profile)
        metadata = profile.get("field_metadata") or {}
        return {
            "industry_preferences": values["industry_preferences"],
            "risk_preference": values["risk_preference"],
            "investment_horizon": values["investment_horizon"],
            "field_confidence": {
                field: float((metadata.get(field) or {}).get("confidence") or 0)
                for field in PROFILE_FIELDS
            },
            "updated_at": profile.get("updated_at"),
        }


def has_explicit_profile_signal(query: str) -> bool:
    """只判断是否值得调用 Extractor，不判断具体画像值。"""
    text = re.sub(r"\s+", "", str(query or ""))
    if not text:
        return False
    has_preference_language = any(token in text for token in (
        "我偏好", "我喜欢", "我关注", "我主要关注", "我主要看", "我主要投", "我只做", "我的风险偏好",
        "我风险承受", "我比较保守", "我比较稳健", "我比较进取", "我想长期", "我做长期",
        "我长期持有", "我做短线", "我偏短期", "我偏长期",
    ))
    has_profile_value = any(value in text for value in (*INDUSTRIES, *RISK_VALUES[:-1], *HORIZON_VALUES[:-1]))
    return has_preference_language and has_profile_value


def _parse_candidates(raw: str) -> list[ProfileCandidate]:
    if not raw or str(raw).startswith(API_FAILURE_PREFIX):
        return []
    matched = re.search(r"\{[\s\S]*\}", str(raw))
    if not matched:
        return []
    try:
        data = json.loads(matched.group())
    except json.JSONDecodeError:
        return []
    values = data.get("candidate_updates") if isinstance(data, dict) else []
    if not isinstance(values, list):
        return []
    candidates: list[ProfileCandidate] = []
    for item in values:
        if not isinstance(item, dict):
            continue
        field = str(item.get("field") or "")
        value = item.get("value")
        if field == "industry_preferences" and isinstance(value, str):
            value = [value]
        if field not in PROFILE_FIELDS or not isinstance(value, (str, list)):
            continue
        try:
            confidence = float(item.get("confidence", 0))
        except (TypeError, ValueError):
            confidence = 0
        candidates.append(ProfileCandidate(
            field=field,
            value=value,
            confidence=max(0, min(confidence, 1)),
            source_type=str(item.get("source_type") or ""),
            operation=str(item.get("operation") or "replace"),
        ))
    return candidates


def _fallback_candidates(query: str) -> list[ProfileCandidate]:
    """模型不可用时仅提取显式字面表达，绝不从股票名推断行业。"""
    text = str(query or "")
    candidates: list[ProfileCandidate] = []
    industries = [industry for industry in INDUSTRIES if industry in text]
    if industries:
        candidates.append(ProfileCandidate("industry_preferences", industries, 0.78, "explicit_statement", "append"))
    for value in RISK_VALUES[:-1]:
        if value in text:
            candidates.append(ProfileCandidate("risk_preference", value, 0.78, "explicit_statement"))
            break
    for value in HORIZON_VALUES[:-1]:
        if value in text:
            candidates.append(ProfileCandidate("investment_horizon", value, 0.78, "explicit_statement"))
            break
    return candidates


def _is_acceptable(candidate: ProfileCandidate) -> bool:
    if candidate.source_type not in {"explicit_statement", "repeated_consistent_signal"}:
        return False
    minimum = 0.75 if candidate.source_type == "explicit_statement" else 0.85
    if candidate.confidence < minimum:
        return False
    if candidate.field == "industry_preferences":
        return isinstance(candidate.value, list) and bool(candidate.value) and all(value in INDUSTRIES for value in candidate.value)
    if candidate.field == "risk_preference":
        return isinstance(candidate.value, str) and candidate.value in RISK_VALUES
    return isinstance(candidate.value, str) and candidate.value in HORIZON_VALUES


def _profile_values(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "industry_preferences": list(profile.get("industry_preferences") or []),
        "risk_preference": str(profile.get("risk_preference") or "未明确"),
        "investment_horizon": str(profile.get("investment_horizon") or "未明确"),
    }


def _merge_candidate(values: dict[str, Any], metadata: dict[str, Any], candidate: ProfileCandidate, evidence_id: int) -> bool:
    old = metadata.get(candidate.field) or {}
    old_confidence = float(old.get("confidence") or 0)
    # 明确且更晚的表述可以更新风险/周期；低置信候选不能覆盖既有画像。
    if candidate.field != "industry_preferences" and candidate.confidence < old_confidence:
        return False
    if candidate.field == "industry_preferences":
        current = list(values["industry_preferences"])
        if candidate.operation == "replace":
            current = list(candidate.value)  # type: ignore[arg-type]
        else:
            current.extend(candidate.value)  # type: ignore[arg-type]
        values[candidate.field] = list(dict.fromkeys(current))
    else:
        values[candidate.field] = candidate.value
    references = list(old.get("evidence_refs") or [])
    references.append(f"user_profile_evidence:{evidence_id}")
    metadata[candidate.field] = {
        "confidence": candidate.confidence,
        "source_type": candidate.source_type,
        "evidence_refs": references[-10:],
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    return True
