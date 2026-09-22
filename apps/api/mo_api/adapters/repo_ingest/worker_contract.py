"""Shared ingest limits for Settings, the parent client, and the child worker."""

from __future__ import annotations

import re

DEFAULT_MAX_CONTENT_BYTES = 50_000_000
MAX_CONTENT_BYTES = 200_000_000
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


class IngestLimitError(ValueError):
    """Content-byte limit is outside the shared contract. Never truncated."""

    def __init__(self) -> None:
        self.code = "INGEST_LIMIT_INVALID"
        super().__init__(self.code)


def validate_max_content_bytes(value: object) -> int:
    if isinstance(value, bool) or type(value) is not int:
        raise IngestLimitError()
    if value < 1 or value > MAX_CONTENT_BYTES:
        raise IngestLimitError()
    return value


def public_error_code(exc: object, *, fallback: str = "REPO_STAGE_FAILED") -> str:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and _SAFE_CODE.fullmatch(code):
        return code
    return fallback
