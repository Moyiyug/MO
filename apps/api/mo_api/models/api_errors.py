"""OpenAPI shapes for report, recovery, and execute error responses."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ApiError(BaseModel):
    """Business error body produced by ReportV3Error / ReportRecoveryError handlers."""

    error: str
    detail: str
    issue_codes: list[str] | None = None
    next_action: str | None = None


REPORT_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"model": ApiError, "description": "任务或资源不存在"},
    409: {"model": ApiError, "description": "状态冲突：计划版本/指纹过期、中断已不在等待等"},
    422: {
        "model": ApiError,
        "description": (
            "两种形状：请求体格式错误时 error=validation_error、detail 为列表；"
            "业务前置条件缺失时 error=RECOVERY_BUDGET_REQUIRED 或 RECOVERY_ACK_REQUIRED"
        ),
    },
}
