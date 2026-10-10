# P1-13 `POST /decisions` 与 problem+json 错误

> 阶段：P1。对应：主文档 ARCH-003 P1-b。前置：P1-12。规模：L（3 个提交）。

## 1. 目标

1. 新增 `POST /api/tasks/{task_id}/decisions`：客户端只需提交 `decision_token` + `action` + 动作需要的输入（`budget`、`charge_ack`），服务端从令牌恢复中断 id、版本、指纹，转调现有 `ReportRecoveryService.decide`。
2. 新接口的错误统一为 `application/problem+json`：令牌问题与冲突用 **409**，缺预算/缺确认用 **428**（并列出 `required_inputs`），找不到用 **404**；**422 只用于请求体格式错误**。
3. `start_execution=true`（默认 `false`，保留 R-001“批准不自动开始执行”）时，在同一请求内按现有 `/execute` 规则启动执行。
4. 旧接口 `POST /report/recovery` 标记 `deprecated`，行为不变；前端切到新接口。

## 2. 背景

- 旧接口：`apps/api/mo_api/routers/report.py:246-266`，`ReportRecoveryError(code, message, status_code)`（`services/report_recovery_service.py:37-42`）转成 `HTTPException(detail=message)`。错误码：`RECOVERY_NOT_FOUND`（404）、`RECOVERY_BUDGET_REQUIRED`/`RECOVERY_ACK_REQUIRED`（422）、`RECOVERY_CONFLICT`/`RECOVERY_NOT_AVAILABLE`（409）。
- 请求体：`ReportRecoveryRequest`（`models/report_recovery.py:16-23`）；响应 `ReportRecoveryDecision`（`:33-41`，含 `requires_explicit_execute`、`execution_context`）。
- 执行入口：`routers/events.py:112-162` `execute_task`（预检 + `executor.start(task_id, payload)`；P0-10 后还有研究网络预检日志）。
- 全局异常处理：`apps/api/mo_api/main.py:90-125`。请求体校验错误为 `{"error":"validation_error","detail":[...]}`（`:106-113`），本任务不改。
- 令牌：P1-12 的 `services/decision_token.py`（`verify` → `DecisionClaims`，错误码 `TOKEN_*`）。
- P0-02 的 `ApiError` 与 `REPORT_ERROR_RESPONSES`（如已完成）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/models/problem.py` | `Problem` 模型、`ProblemError` 异常 |
| `apps/api/mo_api/main.py` | `ProblemError` 处理器（`application/problem+json`） |
| 新建 `apps/api/mo_api/models/decision.py` | `DecisionRequest`、`DecisionResponse` |
| 新建 `apps/api/mo_api/services/decision_service.py` | 令牌校验、转调、错误映射、可选启动 |
| 新建 `apps/api/mo_api/routers/decisions.py`；`main.py` 注册 | 路由 |
| `apps/api/mo_api/routers/events.py` | 抽出 `start_execution_with_preflight(...)` 供复用（行为不变） |
| `apps/api/mo_api/routers/report.py` | 旧接口 `deprecated=True` |
| 前端 `api/reportV3.ts`、`types/reportV3.ts`、`api/client.ts`（problem 解析） | 切换 |
| 测试 | 见 §6 |

## 4. 逐步修改

### 提交 1：problem+json 基础

`models/problem.py`：

```python
from __future__ import annotations

from pydantic import BaseModel, Field


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str | None = None
    next_action: str | None = None
    required_inputs: list[str] = Field(default_factory=list)


class ProblemError(Exception):
    def __init__(self, status: int, code: str, title: str, *, detail: str | None = None,
                 next_action: str | None = None, required_inputs: list[str] | None = None) -> None:
        super().__init__(code)
        self.problem = Problem(
            type=f"https://mo.local/problems/{code.lower()}",
            title=title, status=status, code=code, detail=detail,
            next_action=next_action, required_inputs=required_inputs or [],
        )


PROBLEM_RESPONSES = {
    404: {"model": Problem, "content": {"application/problem+json": {}}},
    409: {"model": Problem, "content": {"application/problem+json": {}}},
    428: {"model": Problem, "content": {"application/problem+json": {}}},
}
```

`main.py` 增加：

```python
    @app.exception_handler(ProblemError)
    async def _problem_handler(request: Request, exc: ProblemError):
        return JSONResponse(
            status_code=exc.problem.status,
            content=exc.problem.model_dump(),
            media_type="application/problem+json",
        )
```

`detail` 只放固定文案或已脱敏短句；不放令牌、指纹、operation key。

### 提交 2：`/decisions`（不含启动执行）

`models/decision.py`：

```python
class DecisionRequest(BaseModel):
    decision_token: str = Field(min_length=10, max_length=4096)
    action: Literal["approve_retry", "choose_bounded_report", "request_replan", "reject"]
    budget: ApprovedBudget | None = None
    charge_ack: bool = False
    start_execution: bool = False
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)


class DecisionResponse(BaseModel):
    decision: ReportRecoveryDecision
    execution_started: bool = False
```

`services/decision_service.py` 核心：

```python
_RECOVERY_TO_PROBLEM = {
    "RECOVERY_NOT_FOUND": (404, "恢复请求不存在或已结束"),
    "RECOVERY_BUDGET_REQUIRED": (428, "该动作需要预算"),
    "RECOVERY_ACK_REQUIRED": (428, "该动作需要确认可能的重复扣费"),
    "RECOVERY_CONFLICT": (409, "恢复状态已变化，请刷新后重试"),
    "RECOVERY_NOT_AVAILABLE": (409, "当前不能执行该动作"),
}
_REQUIRED_INPUTS = {"RECOVERY_BUDGET_REQUIRED": ["budget"], "RECOVERY_ACK_REQUIRED": ["charge_ack"]}


def decide(session, task_id: str, body: DecisionRequest) -> ReportRecoveryDecision:
    try:
        claims = decision_token.verify(body.decision_token)
    except decision_token.DecisionTokenError as exc:
        raise ProblemError(409, exc.code, "决策令牌无效或已过期，请刷新后重试") from None
    if claims.task_id != task_id or claims.action != body.action:
        raise ProblemError(409, "TOKEN_ACTION_MISMATCH", "决策令牌与任务或动作不匹配")
    key = body.idempotency_key or "decision-" + hashlib.sha256(body.decision_token.encode()).hexdigest()[:32]
    request = ReportRecoveryRequest(
        interrupt_id=claims.interrupt_id,
        idempotency_key=key,
        expected_plan_version=claims.plan_version,
        expected_manifest_fingerprint=claims.input_fingerprint,
        action=body.action,
        approved_budget=body.budget,
        acknowledge_possible_duplicate_charge=body.charge_ack,
    )
    try:
        return ReportRecoveryService(session).decide(task_id, request)
    except ReportRecoveryError as exc:
        status, title = _RECOVERY_TO_PROBLEM.get(exc.code, (exc.status_code, "恢复决定被拒绝"))
        raise ProblemError(status, exc.code, title, required_inputs=_REQUIRED_INPUTS.get(exc.code)) from None
```

`routers/decisions.py`：

```python
router = APIRouter(prefix="/api/tasks", tags=["decisions"])

@router.post("/{task_id}/decisions", response_model=DecisionResponse, responses=PROBLEM_RESPONSES)
async def post_decision(task_id: str, body: DecisionRequest, session: Session = Depends(get_session)):
    if TaskRepository(session).get(task_id) is None:
        raise ProblemError(404, "TASK_NOT_FOUND", "任务不存在")
    decision = decision_service.decide(session, task_id, body)
    return DecisionResponse(decision=decision, execution_started=False)
```

本提交暂不处理 `start_execution`：始终返回 `execution_started=False`（提交 3 再实现）。

旧接口：`report.py:246` 的装饰器加 `deprecated=True`。

### 提交 3：`start_execution` 与前端切换

1. `routers/events.py`：把 `execute_task` 中“预检 + `executor.start`”抽成模块级 `async def start_execution_with_preflight(task_id, payload, session, executor) -> TaskStatus`，`execute_task` 改为调用它（行为、错误完全不变；现有执行测试必须全部通过）。
2. `post_decision`：当 `body.start_execution` 且 `decision.requires_explicit_execute` 且 `decision.execution_context` 非空时，构造 `ExecuteStartRequest(idempotency_key=key + "-start", expected_plan_version=ctx.expected_plan_version, interrupt_id=ctx.interrupt_id, expected_input_fingerprint=ctx.expected_input_fingerprint)` 调用该函数；成功则 `execution_started=True`。预检失败按原 409 `preflight_failed` 语义改为 `ProblemError(409, "PREFLIGHT_FAILED", ..., detail=错误列表拼接)`。
3. 前端：
   - `api/client.ts`：响应 `content-type` 含 `application/problem+json` 时，把 `code`、`title`、`required_inputs` 放进抛出的错误对象（保持现有错误类型兼容）。
   - `api/reportV3.ts`：新增 `submitDecision(taskId, descriptor, { budget, chargeAck, startExecution })`，恢复面板改用它；`decideReportRecovery`/`approveReportRecovery` 保留但不再被组件使用（标注 `@deprecated`）。
   - UI 上“批准并立即开始”需要二次确认；默认按钮仍是“仅批准”。

## 5. 不要改动

- `ReportRecoveryService.decide` 的业务规则；旧接口的请求/响应与状态码。
- 全局 `RequestValidationError` 处理与其他异常处理器。
- R-001：`start_execution` 默认 `false`。
- 不在 problem 中回显令牌、指纹或内部 id。

## 6. 测试

后端 `tests/integration/test_decisions_api.py`（参照现有恢复集成测试准备“等待恢复”的任务，`rg -ln "report/recovery" apps/api/mo_api/tests/integration`）：

1. 从 `GET /report/progress` 取 `available_actions`，用 `reject` 的令牌 → 200。
2. 篡改令牌 → 409，`content-type` 为 `application/problem+json`，`code == "TOKEN_SIGNATURE_INVALID"`。
3. 令牌动作与 `action` 不一致 → 409 `TOKEN_ACTION_MISMATCH`。
4. 付费动作不带预算 → 428，`required_inputs == ["budget"]`；需确认时不带 `charge_ack` → 428，`["charge_ack"]`。
5. 同一令牌重复提交 → 幂等（与旧接口同 `idempotency_key` 行为一致）。
6. 请求体缺 `decision_token` → 422（格式错误）。
7. OpenAPI：`/api/tasks/{task_id}/decisions` 的 `responses` 含 404/409/428；旧接口 `deprecated: true`。
8. 提交 3：`start_execution=true` 时任务进入执行（使用现有执行测试的假图 fixture）；`false` 时不启动。

前端：`client.test.ts` 解析 problem；`reportV3.test.ts` 的 `submitDecision` 请求体只含令牌、动作与用户输入；面板测试中未勾选确认时请求体 `charge_ack: false`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_decisions_api.py
cd apps/web && npm run test:contracts && npm run test:unit && npm run lint && npm run build
```

再按 README §3 第 1 级运行 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；仅当满足第 2 级触发条件（共享基础设施、testmon 选中 >300 例或验收明确要求）时，每个任务跑一次快速层（`-n 2`）；全量由 CI 负责。

## 7. 验收清单

- [ ] 仅凭 `available_actions` 即可完成恢复（测试 1、8）。
- [ ] 新接口错误 100% 为 problem+json；422 只出现在格式错误。
- [ ] 旧接口行为不变且标记 deprecated。
- [ ] `start_execution` 默认不启动。
- [ ] 前端切换完成，P0-01 的确认规则仍成立。

## 8. 回滚

逐个回退提交；旧接口始终可用，前端回退后继续用旧接口。

## 9. Grok Build 提示词

建议分 3 次粘贴。

```text
你在仓库 MO。任务 P1-13（第 N 步，共 3 步）：新增 POST /api/tasks/{task_id}/decisions 与 problem+json 错误。详细代码见 docs/maintenance/refactor-tasks/P1-13-decisions-endpoint-problem-json.md §4。

第 1 步：新建 models/problem.py（Problem、ProblemError、PROBLEM_RESPONSES），在 main.py 注册 ProblemError 处理器，media_type="application/problem+json"。不改其他处理器。
第 2 步：新建 models/decision.py、services/decision_service.py、routers/decisions.py 并注册。decide() 先用 decision_token.verify 校验令牌（错误 → 409，code 为令牌错误码），再检查 task_id 与 action 一致（否则 409 TOKEN_ACTION_MISMATCH），用令牌里的中断 id/版本/指纹构造 ReportRecoveryRequest 转调 ReportRecoveryService.decide；ReportRecoveryError 映射：NOT_FOUND→404，BUDGET_REQUIRED/ACK_REQUIRED→428（required_inputs 分别为 ["budget"]/["charge_ack"]），CONFLICT/NOT_AVAILABLE→409。旧接口 /report/recovery 加 deprecated=True，行为不变。写 tests/integration/test_decisions_api.py 覆盖任务文件 §6 的 1–7。
第 3 步：把 routers/events.py 中 execute_task 的“预检 + executor.start”抽成 start_execution_with_preflight()（行为不变）；/decisions 在 start_execution=true 且决定要求显式执行时调用它。前端 client.ts 解析 problem+json，reportV3.ts 新增 submitDecision 并让恢复面板使用；“批准并立即开始”需二次确认，默认只批准。

约束：不改 ReportRecoveryService 业务规则、旧接口行为、RequestValidationError 处理；start_execution 默认 false；problem 中不回显令牌或内部 id。每步运行相关测试、与改动相关的前端脚本（四项由 CI `frontend` 负责）与后端快速层测试（README §3）。
```
