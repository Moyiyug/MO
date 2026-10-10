"""OpenAPI shapes for report, recovery, and execute error responses."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ApiError(BaseModel):
    """Business error body produced by the ReportV3Error handler.

    Request validation uses the same field names, with ``detail`` as a list.
    ``ReportRecoveryError`` is converted to ``HTTPException`` and is not this shape.
    """

    error: str
    detail: str
    issue_codes: list[str] | None = None
    next_action: str | None = None


class HttpExceptionError(BaseModel):
    """Body FastAPI returns for ``raise HTTPException``.

    The JSON is ``{"detail": ...}`` and has no ``error`` field. Most of these
    routes put a string in ``detail``. ``POST /api/tasks/{task_id}/execute``
    preflight puts a dict there: ``{"code": "preflight_failed", "errors": [...]}``.
    This model documents that response. It does not change the runtime body.
    """

    detail: str | dict[str, Any]


def responses_using_http_exception(*codes: int) -> dict[int | str, dict[str, Any]]:
    """Copy the shared error responses and point the given codes at HTTPException."""

    selected = set(codes)
    result: dict[int | str, dict[str, Any]] = {}
    for code, body in REPORT_ERROR_RESPONSES.items():
        if code in selected:
            result[code] = {
                "model": HttpExceptionError,
                "description": body["description"],
            }
        else:
            result[code] = body
    return result


REPORT_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"model": ApiError, "description": "任务或资源不存在"},
    409: {"model": ApiError, "description": "状态冲突：计划版本/指纹过期、中断已不在等待等"},
    422: {
        "model": ApiError,
        "description": (
            "请求体格式错误时 error=validation_error，detail 为错误列表。"
            "ReportV3Error 的 422 也使用 error 与 detail。"
        ),
    },
}
