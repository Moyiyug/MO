# P0-02 报告/恢复路由声明非 2xx 响应

> 阶段：P0。对应：主文档 ARCH-003（§4.3 步骤 P0-a 第二半）。前置：无。规模：S。

## 1. 目标

让 OpenAPI 文档如实列出报告、恢复、执行相关写接口可能返回的非 2xx 状态与响应体形状，**不改变任何运行时行为**。

## 2. 背景

- 业务错误由 `ReportV3Error`（`apps/api/mo_api/services/report_v3_regeneration.py:54-70`，默认 409）和 `ReportRecoveryError`（`services/report_recovery_service.py`）抛出，经 `main.py:115-124` 转成 `{"error","detail","issue_codes?","next_action"}`。
- 恢复接口缺预算/缺确认时返回 422（`report_recovery_service.py:241-243、274-275、354-362`），与 Pydantic 请求体校验的 422（`main.py:106-113`，形状 `{"error":"validation_error","detail":[...]}`）共用状态码但形状不同。
- 路由均未声明 `responses=`（`rg -n "responses=" apps/api/mo_api/routers` 无结果）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/models/api_errors.py` | 定义 `ApiError` 与 `ValidationErrorBody` 两个 Pydantic 模型，以及常量 `REPORT_ERROR_RESPONSES` |
| `apps/api/mo_api/routers/report.py` | 写接口（`:170` generate-report、`:187` export、`:211` regenerate-report、`:227-285` recovery/regeneration-plan/section、`:286` confirm-report）和 `GET /report/progress`（`:136`）加 `responses=` |
| `apps/api/mo_api/routers/tasks.py`、`routers/plans.py` | `/execute`、`/approve-plan`、`/replan`、`/steps/{id}/approve` 等写接口加 `responses=` |
| 新建 `apps/api/mo_api/tests/unit/test_openapi_error_responses.py` | 断言声明存在 |

先用 `rg -n "@router.post" apps/api/mo_api/routers/report.py apps/api/mo_api/routers/tasks.py apps/api/mo_api/routers/plans.py` 列出所有写接口。

## 4. 逐步修改

1. `models/api_errors.py`（采用最简单写法：422 也用 `ApiError` 模型，在描述里说明两种形状）：

```python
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
```

2. 每个写路由装饰器加 `responses=REPORT_ERROR_RESPONSES`。如果某路由已有 `response_model`，保持不变。
3. `GET /report/progress` 只加 `responses={404: REPORT_ERROR_RESPONSES[404]}`。

## 5. 不要改动

- 任何异常处理器、状态码、错误码或错误文案（行为必须不变）。
- 服务层代码。
- 前端代码。

## 6. 测试

新建 `test_openapi_error_responses.py`：

```python
from mo_api.main import create_app

WRITE_PATHS = [
    ("/api/tasks/{task_id}/report/recovery", "post"),
    ("/api/tasks/{task_id}/confirm-report", "post"),
    ("/api/tasks/{task_id}/execute", "post"),
]

def test_write_routes_declare_error_responses():
    spec = create_app().openapi()
    for path, method in WRITE_PATHS:
        responses = spec["paths"][path][method]["responses"]
        for code in ("404", "409", "422"):
            assert code in responses, (path, code)
```

（先打印 `spec["paths"].keys()` 确认实际路径字符串，再写入 `WRITE_PATHS`。）

运行：

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_openapi_error_responses.py apps/api/mo_api/tests/unit/test_agent_architecture_boundaries.py
```

然后跑全量离线回归（索引 §3）。

## 7. 验收清单

- [ ] 所有报告/恢复/执行写接口在 `/openapi.json` 中列出 404、409、422。
- [ ] 全量离线回归通过，无任何既有测试期望值被修改。
- [ ] `git diff` 中没有异常处理器或状态码的改动。

## 8. 回滚

单提交回退；只影响文档输出。

## 9. Grok Build 提示词

```text
你在仓库 MO（FastAPI 后端在 apps/api/mo_api）。任务 P0-02：只补 OpenAPI 的错误响应声明，不改变任何运行时行为。

步骤：
1. 新建 apps/api/mo_api/models/api_errors.py，定义 Pydantic 模型 ApiError(error: str, detail: str, issue_codes: list[str] | None = None, next_action: str | None = None)，以及常量 REPORT_ERROR_RESPONSES = {404: {"model": ApiError, "description": "任务或资源不存在"}, 409: {"model": ApiError, "description": "状态冲突"}, 422: {"model": ApiError, "description": "请求体格式错误（error=validation_error，detail 为列表）或业务前置条件缺失（RECOVERY_BUDGET_REQUIRED、RECOVERY_ACK_REQUIRED）"}}。
2. 用 rg -n "@router.post" 列出 apps/api/mo_api/routers/report.py、tasks.py、plans.py 中的写接口，给每个装饰器加 responses=REPORT_ERROR_RESPONSES；GET /{task_id}/report/progress 只加 responses={404: REPORT_ERROR_RESPONSES[404]}。不要改 response_model。
3. 新建 apps/api/mo_api/tests/unit/test_openapi_error_responses.py：调用 create_app().openapi()，断言 report/recovery、confirm-report、execute 三个 POST 路径都声明了 404/409/422。先打印实际路径键再写断言。
4. 不要修改任何异常处理器、状态码、错误码、服务层或前端。
5. 运行 apps/api/.venv/bin/python -m pytest -q -m "not live_model" -p no:cacheprovider（Windows 用 apps/api/.venv/Scripts/python.exe），全部通过后给出改动摘要。
```
