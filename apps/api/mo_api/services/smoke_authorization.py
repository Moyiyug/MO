"""Signed, single-use smoke authorization files. Pure local logic, no network."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

KEY_ENV = "MO_SMOKE_AUTH_KEY"


class SmokeAuthorizationError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class SmokeAuthorizationFile(BaseModel):
    version: int = 1
    issued_by: str = Field(min_length=1, max_length=80)
    issued_at: datetime
    expires_at: datetime
    nonce: str = Field(min_length=16, max_length=64)
    task_scope: str = Field(default="new", max_length=80)
    create: bool = True
    execute: bool = True
    confirm: bool = False
    export: bool = False
    recovery_categories: list[str] = Field(default_factory=list, max_length=8)
    logical_budget: int = Field(ge=0, le=50)
    transport_budget: int = Field(ge=0, le=50)
    time_budget_minutes: int = Field(ge=1, le=240)
    max_cost_note: str = Field(default="", max_length=200)
    signature: str = ""


def _key() -> bytes:
    value = os.environ.get(KEY_ENV, "")
    if not value:
        raise SmokeAuthorizationError("AUTH_KEY_MISSING")
    return value.encode()


def _canonical(data: SmokeAuthorizationFile) -> bytes:
    body = data.model_dump(mode="json", exclude={"signature"})
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def sign(data: SmokeAuthorizationFile) -> SmokeAuthorizationFile:
    signature = hmac.new(_key(), _canonical(data), hashlib.sha256).hexdigest()
    return data.model_copy(update={"signature": signature})


def new_nonce() -> str:
    return secrets.token_hex(16)


def load_and_verify(path: Path, *, now: datetime, used_nonces: Path) -> SmokeAuthorizationFile:
    try:
        data = SmokeAuthorizationFile.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError):
        raise SmokeAuthorizationError("AUTH_SCHEMA_INVALID") from None
    expected = hmac.new(_key(), _canonical(data), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, data.signature):
        raise SmokeAuthorizationError("AUTH_SIGNATURE_INVALID")
    if not (data.issued_at <= now < data.expires_at):
        raise SmokeAuthorizationError("AUTH_EXPIRED")
    if used_nonces.exists() and data.nonce in used_nonces.read_text(encoding="utf-8").split():
        raise SmokeAuthorizationError("AUTH_NONCE_REUSED")
    return data


def consume_nonce(data: SmokeAuthorizationFile, used_nonces: Path) -> None:
    used_nonces.parent.mkdir(parents=True, exist_ok=True)
    with used_nonces.open("a", encoding="utf-8") as handle:
        handle.write(data.nonce + "\n")


def to_runtime(data: SmokeAuthorizationFile):
    """Convert to the script's SmokeAuthorization keyword arguments."""
    return {
        "create": data.create,
        "execute": data.execute,
        "confirm": data.confirm,
        "export": data.export,
        "recovery_categories": tuple(data.recovery_categories),
        "logical_budget": data.logical_budget,
        "transport_budget": data.transport_budget,
        "time_budget": timedelta(minutes=data.time_budget_minutes),
    }
