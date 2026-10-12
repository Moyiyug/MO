"""HMAC-signed decision tokens. Opaque to clients; verified server-side (P1-13)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache

TOKEN_TTL_SECONDS = 30 * 60


class DecisionTokenError(Exception):
    """code is one of TOKEN_MALFORMED, TOKEN_SIGNATURE_INVALID, TOKEN_EXPIRED."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class DecisionClaims:
    task_id: str
    interrupt_id: str
    plan_version: int
    input_fingerprint: str
    action: str
    expires_at: int


@lru_cache
def _secret() -> bytes:
    from ..config import get_settings

    configured = getattr(get_settings(), "decision_token_secret", "")
    return configured.encode() if configured else secrets.token_bytes(32)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue(claims_without_exp: dict, *, now: float | None = None) -> str:
    body = dict(claims_without_exp)
    body["expires_at"] = int((now or time.time()) + TOKEN_TTL_SECONDS)
    payload = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    signature = hmac.new(_secret(), payload, hashlib.sha256).digest()
    return f"{_b64(payload)}.{_b64(signature)}"


def verify(token: str, *, now: float | None = None) -> DecisionClaims:
    try:
        payload_part, signature_part = token.split(".", 1)
        payload = _unb64(payload_part)
        signature = _unb64(signature_part)
    except Exception as exc:
        raise DecisionTokenError("TOKEN_MALFORMED") from exc
    expected = hmac.new(_secret(), payload, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise DecisionTokenError("TOKEN_SIGNATURE_INVALID")
    try:
        claims = DecisionClaims(**json.loads(payload))
    except Exception as exc:
        raise DecisionTokenError("TOKEN_MALFORMED") from exc
    if claims.expires_at < int(now or time.time()):
        raise DecisionTokenError("TOKEN_EXPIRED")
    return claims
