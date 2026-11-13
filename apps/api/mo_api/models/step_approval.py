"""Versioned public approval objects. Never redact an executable into another command."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator, model_validator

from .research_generation import sanitize_generation_error_summary
from .validators import is_valid_github_repo_url

STEP_REJECTED_REPLAN_REASON = "步骤授权已拒绝，未执行此操作；可重新规划并审阅新对象"

_SENSITIVE = re.compile(r"(?i)(?:api[_-]?key|token|secret|password|authorization|bearer)\b|\b(?:sk-|gh[pousr]_)[A-Za-z0-9_-]{12,}|[A-Za-z]:[\\/]|(?<![\w:/.])/[A-Za-z0-9_.-]")
_WINDOWS_HOST_PATH = re.compile(r"(?<![\w.\\])\\(?=\S)|(?<![\w:/.])//(?=\S)")


def _public_text(value: str) -> str:
    # Diagnostic sanitizers truncate long strings and can mistake ./relative
    # paths for host paths. Commands need a full-string, reject-only check.
    if _SENSITIVE.search(value) or _WINDOWS_HOST_PATH.search(value) or re.search(r"https?://[^/\s]*@", value) or any(ord(c) < 32 for c in value):
        raise ValueError("approval text is not public")
    return value


class StepApprovalTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo_url: str
    command: str | None = Field(default=None, max_length=16000)
    attempt_id: str | None = Field(default=None, max_length=200)
    input_fingerprint: str | None = Field(default=None, max_length=200)
    reason_code: str | None = Field(default=None, max_length=200)
    chunks_added: int | None = Field(default=None, ge=0)
    seconds_added: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @field_validator("repo_url")
    @classmethod
    def safe_repo(cls, value: str) -> str:
        url = urlsplit(value)
        if (url.scheme != "https" or url.hostname != "github.com" or url.username
                or url.password or url.query or url.fragment or url.port
                or not is_valid_github_repo_url(value)):
            raise ValueError("repository cannot be publicly reviewed")
        return value

    @field_validator("command", "attempt_id", "input_fingerprint", "reason_code")
    @classmethod
    def safe_text(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        if info.field_name != "command" and sanitize_generation_error_summary(value) != value:
            raise ValueError("approval metadata requires redaction")
        return _public_text(value)


class StepApprovalScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    action: Literal["smoke_test", "repo_clone", "embedding_cache", "repo_ingest_retry", "index_expansion", "repo_ingest_window"]
    targets: list[StepApprovalTarget] = Field(min_length=1, max_length=100)
    consequences: str
    fingerprint: str

    @model_validator(mode="after")
    def complete(self):
        for target in self.targets:
            if self.action == "smoke_test" and not target.command:
                raise ValueError("missing command")
            if self.action == "repo_ingest_retry" and not (target.attempt_id and target.input_fingerprint and target.reason_code):
                raise ValueError("missing retry identity")
            if self.action == "index_expansion" and not (target.attempt_id and target.chunks_added is not None and target.seconds_added is not None):
                raise ValueError("missing budget identity")
        if self.consequences != _CONSEQUENCES[self.action] or self.fingerprint != scope_fingerprint(self.action, self.targets):
            raise ValueError("approval scope changed")
        return self


_CONSEQUENCES = {
    "smoke_test": "批准后立即在各仓库的任务沙箱目录尝试运行以下完整命令，并继续工作流。命令可能写入文件或访问网络；原有命令白名单、沙箱和网络审批仍生效。此授权不代表复现成功。",
    "repo_clone": "批准后立即下载以下仓库并继续摄取、索引和已批准的研究流程；后续模型调用可能产生费用。",
    "embedding_cache": "批准后重新检查本地向量模型缓存；仍缺少时停止。不会自动下载模型。",
    "repo_ingest_retry": "批准后为以下指定仓库的当前输入重新尝试生成仓库卡，可能再次产生模型费用；先前结果仍未知。随后继续工作流。",
    "index_expansion": "批准后为以下仓库的指定尝试增加所列索引分块数和时间额度，并继续未完成阶段；后续模型调用可能产生费用。",
    "repo_ingest_window": "批准后继续以下仓库已持久化的摄取阶段；已完成阶段不重做，后续模型调用可能产生费用。",
}


def scope_fingerprint(action: str, targets: list[StepApprovalTarget]) -> str:
    value = {"version": 1, "action": action, "targets": [t.model_dump(mode="json", exclude_none=True) for t in targets], "consequences": _CONSEQUENCES[action]}
    return "sha256:" + hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def capture_step_scope(payload: dict) -> StepApprovalScope | None:
    try:
        action = payload.get("action")
        if action not in _CONSEQUENCES:
            return None
        targets = [StepApprovalTarget.model_validate(t) for t in payload.get("targets", [])]
        return StepApprovalScope(action=action, targets=targets, consequences=_CONSEQUENCES[action], fingerprint=scope_fingerprint(action, targets))
    except (ValidationError, ValueError, TypeError, KeyError):
        return None


def public_step_scope(value: dict | None) -> StepApprovalScope | None:
    try:
        return StepApprovalScope.model_validate(value) if value else None
    except (ValidationError, ValueError, TypeError, KeyError):
        return None
