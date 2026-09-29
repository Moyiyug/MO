"""Research-stage identity. Retry logs and secrets are not part of the key."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

_IGNORED = frozenset({"event_time", "retry_count", "retry_log", "created_at"})
_SECRET_KEYS = frozenset(
    {"api_key", "token", "authorization", "access_token", "api_key_env"}
)


def _stable(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def semantic_profile_config(profile: object) -> dict[str, object]:
    """Non-secret profile fields. A profile id alone does not cover these."""
    capabilities = getattr(profile, "capabilities", None)
    if hasattr(capabilities, "model_dump"):
        capabilities = capabilities.model_dump(mode="json")
    return {
        "profile_id": getattr(profile, "id", None),
        "provider": getattr(profile, "provider", None),
        "model_name": getattr(profile, "model_name", None),
        "capabilities": capabilities,
        "default_temperature": getattr(profile, "default_temperature", None),
        "reasoning_effort": getattr(profile, "reasoning_effort", None),
    }


def semantic_recipe_config(recipe: object) -> dict[str, object]:
    role = getattr(recipe, "role", None)
    thinking = getattr(recipe, "thinking", None)
    return {
        "id": getattr(recipe, "id", None),
        "role": getattr(role, "value", role),
        "thinking": getattr(thinking, "value", thinking),
        "json_mode": getattr(recipe, "json_mode", None),
        "max_tokens": getattr(recipe, "max_tokens", None),
        "timeout_seconds": getattr(recipe, "timeout_seconds", None),
        "tool_calling": getattr(recipe, "tool_calling", None),
    }


def stage_identity(facts: Mapping[str, object]) -> str:
    """Fingerprint the research inputs. Event time and retry count do not change it."""
    material = {
        key: value
        for key, value in facts.items()
        if key not in _IGNORED and key not in _SECRET_KEYS
    }
    digest = _stable(material)
    for key, value in facts.items():
        if key in _SECRET_KEYS and isinstance(value, str) and value:
            if value in digest:
                raise RuntimeError("stage identity leaked a secret")
    return digest


def issue_set_fingerprint(
    *,
    research_fingerprint: str,
    draft_fingerprint: str,
    strategy: str,
    issue_codes: tuple[str, ...],
) -> str:
    return _stable(
        {
            "research": research_fingerprint,
            "draft": draft_fingerprint,
            "strategy": strategy,
            "issues": list(issue_codes),
        }
    )


def repeated_issue_action(*, already_seen: bool) -> str:
    """One local repair is allowed. The same issue set does not pay again."""
    if already_seen:
        return "operator_review"
    return "local_repair"
