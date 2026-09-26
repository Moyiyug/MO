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
