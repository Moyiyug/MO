# P1-12 动作描述符与 `decision_token`

> 阶段：P1。对应：主文档 ARCH-003 P1-a。前置：P0-01（前端扣费确认）、P0-05（`blocking` 投影）。规模：M。

## 1. 目标

报告恢复的每个可选动作，都由服务端下发一个**动作描述符**：动作名、该动作需要的输入（`budget`、`charge_ack`）、建议预算、扣费确认文案，以及服务端签名的 `decision_token`（封装中断 id、计划版本、输入指纹、过期时间）。本任务**只新增只读字段并签发令牌**；令牌的校验与新接口在 P1-13。旧字段（`allowed_actions` 等）保留。前端改为用描述符决定是否要预算/确认、使用建议预算，不再写死 `2/2/240`。

## 2. 背景

- 进度中的恢复摘要：`ReportRecoverySummary`（`apps/api/mo_api/models/report_progress.py:28-41`）只有 `allowed_actions: list[str]` 与 `requires_unknown_charge_ack`。
- 动作由 `recovery_allowed_actions(failure_code, failure_data)` 计算（`apps/api/mo_api/services/report_operation_close.py:438-473`），在 `services/report_progress.py:252-266` 填入摘要。
- 请求体 `ReportRecoveryRequest`（`models/report_recovery.py:16-23`）需要 7 个字段；预算 `ApprovedBudget`（`:10-13`）。
- 服务端校验：缺预算 422 `RECOVERY_BUDGET_REQUIRED`（`services/report_recovery_service.py:241-243、274-275`），缺确认 422 `RECOVERY_ACK_REQUIRED`（`:354-362`）。哪些动作需要预算：以这两处判断为准（实施前先读一遍，记录到描述符规则里）。
- 前端写死预算：`apps/web/src/api/reportV3.ts:97-149`（P0-01 后确认已由用户勾选）。
- P0-05 新增的 `TaskBlocking`（`models/task.py`）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/decision_token.py` | 签发/校验（校验在 P1-13 使用，本任务先写好并测试） |
| `apps/api/mo_api/models/report_progress.py` | `ActionDescriptor`；`ReportRecoverySummary.available_actions` |
| `apps/api/mo_api/services/report_operation_close.py` | `recovery_action_descriptors(...)` |
| `apps/api/mo_api/services/report_progress.py` | 填充 `available_actions` |
| `apps/api/mo_api/models/task.py`、`services/task_blocking.py` | `TaskBlocking.available_actions`（报告恢复类） |
| `apps/api/mo_api/config.py`、`.env.example` | `decision_token_secret`、`DEFAULT_RECOVERY_BUDGET` 常量 |
| 前端 `types/reportV3.ts`、`api/reportV3.ts`、恢复面板组件 | 使用描述符 |
| 测试 | 见 §6 |

## 4. 逐步修改

> **提交划分（粒度审计 2026-10-10）**：提交 1 = 第 1–2 项（`decision_token_secret` 与 `services/decision_token.py` + 测试）；提交 2 = 第 3–6 项（描述符模型、`report_operation_close`、`report_progress`、`TaskBlocking`，含后端测试）；提交 3 = 第 7 项起（前端）。

1. `config.py`：`decision_token_secret: str = ""`（注释：为空时进程启动生成随机密钥，重启后旧令牌失效；多进程部署必须显式设置）。`.env.example` 增加 `DECISION_TOKEN_SECRET=` 及说明（不要写入任何真实值）。

2. `services/decision_token.py`：

```python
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
```

3. `models/report_progress.py`：

```python
class SuggestedBudget(BaseModel):
    max_logical_calls: int = Field(ge=0)
    max_transport_attempts: int = Field(ge=0)
    max_wall_seconds: int = Field(ge=0)


class ActionDescriptor(BaseModel):
    action: Literal["approve_retry", "choose_bounded_report", "request_replan", "reject"]
    decision_token: str
    requires: list[Literal["budget", "charge_ack"]] = Field(default_factory=list)
    suggested_budget: SuggestedBudget | None = None
    charge_ack_message: str | None = None

# ReportRecoverySummary 增加：
    available_actions: list[ActionDescriptor] = Field(default_factory=list)
```

   确认文件已导入 `Literal`。

4. `report_operation_close.py` 新增（放在 `recovery_allowed_actions` 之后）：

```python
DEFAULT_RECOVERY_BUDGET = {"max_logical_calls": 2, "max_transport_attempts": 2, "max_wall_seconds": 240}
_PAID_ACTIONS = {"approve_retry", "choose_bounded_report"}
CHARGE_ACK_MESSAGE = "上一次模型调用结果未知，可能已经计费；继续可能产生重复费用。"


def recovery_action_descriptors(*, task_id, interrupt_id, plan_version, input_fingerprint, actions, requires_ack):
    from ..models.report_progress import ActionDescriptor, SuggestedBudget
    from .decision_token import issue

    descriptors = []
    for action in actions:
        paid = action in _PAID_ACTIONS
        requires = []
        if paid:
            requires.append("budget")
        if paid and requires_ack:
            requires.append("charge_ack")
        descriptors.append(
            ActionDescriptor(
                action=action,
                decision_token=issue({
                    "task_id": task_id,
                    "interrupt_id": interrupt_id,
                    "plan_version": plan_version,
                    "input_fingerprint": input_fingerprint,
                    "action": action,
                }),
                requires=requires,
                suggested_budget=SuggestedBudget(**DEFAULT_RECOVERY_BUDGET) if paid else None,
                charge_ack_message=CHARGE_ACK_MESSAGE if "charge_ack" in requires else None,
            )
        )
    return descriptors
```

   **重要**：`requires` 的规则必须与服务端校验一致。实施前读 `report_recovery_service.py:230-370`，若 `choose_bounded_report` 实际不需要预算，或确认只对 `approve_retry` 生效，按代码修正 `_PAID_ACTIONS` 与条件，并在测试中固定。

5. `report_progress.py:255-266`：在构造 `ReportRecoverySummary` 时增加 `available_actions=recovery_action_descriptors(task_id=progress.task_id, interrupt_id=pending.id, plan_version=boundary.plan_version, input_fingerprint=boundary.input_fingerprint, actions=actions, requires_ack=ack)`。
6. `TaskBlocking`：增加 `available_actions: list[ActionDescriptor] = Field(default_factory=list)`；`public_task_blocking` 在 `kind == "report_recovery"` 时用同样方式填充（复用 `recovery_allowed_actions` + `recovery_action_descriptors`）。
7. 前端：
   - `types/reportV3.ts`：增加 `ActionDescriptor` 类型与 `recovery.available_actions?: ActionDescriptor[]`。
   - `api/reportV3.ts`：`decideReportRecovery` 增加可选参数 `descriptor?: ActionDescriptor` 与 `budget?`；预算优先取 `descriptor.suggested_budget`，没有时回退到原 `2/2/240` 常量（提取为 `FALLBACK_RECOVERY_BUDGET`）；`acknowledge_possible_duplicate_charge` 仍只来自用户勾选（P0-01 的规则不变）。
   - 恢复面板：确认框的显示条件改为 `descriptor.requires.includes('charge_ack')`（没有描述符时回退到 `requires_unknown_charge_ack`），文案用 `charge_ack_message`。

## 5. 不要改动

- 旧接口 `POST /report/recovery` 的请求/响应与校验（P1-13 再转调）。
- `recovery_allowed_actions` 的判定逻辑。
- 不把令牌密钥写入日志、响应或文档示例。
- 前端不得在用户未勾选时发送确认（P0-01 的测试必须仍然通过）。

## 6. 测试

- `tests/unit/test_decision_token.py`：签发后校验成功；改一个字节 → `TOKEN_SIGNATURE_INVALID`；`now` 超过 TTL → `TOKEN_EXPIRED`；乱码 → `TOKEN_MALFORMED`。测试前 `decision_token._secret.cache_clear()`，并 monkeypatch `get_settings` 给固定密钥。
- `tests/unit/test_recovery_action_descriptors.py`：对 `recovery_allowed_actions` 的每个分支（`EMPTY_SUPPORT_PACKET`、`EVIDENCE_INSUFFICIENT`、`BUDGET_EXHAUSTED`+ack、`MODEL_OUTPUT_CONTRACT_INVALID`、`OPERATOR_REVIEW`、`MODEL_OUTCOME_UNKNOWN`）断言描述符动作集合与 `allowed_actions` 一致、`requires` 符合服务端校验。
- 集成：现有报告进度恢复测试（`rg -ln "requires_unknown_charge_ack" apps/api/mo_api/tests`）增加断言 `available_actions` 非空且每个 `decision_token` 能 `verify`。
- 前端：`reportV3.test.ts` 断言使用描述符的建议预算；面板测试断言确认框由 `requires` 驱动；P0-01 的断言保持通过。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_decision_token.py apps/api/mo_api/tests/unit/test_recovery_action_descriptors.py
cd apps/web && npm run test:contracts && npm run test:unit && npm run lint && npm run build
```

再按 README §3 第 1 级运行 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；仅当满足第 2 级触发条件（共享基础设施、testmon 选中 >300 例或验收明确要求）时，每个任务跑一次快速层（`-n 2`）；全量由 CI 负责。

## 7. 验收清单

- [x] 进度与任务资源都带 `available_actions`，与 `allowed_actions` 一致。
- [x] `requires` 与服务端校验一致（测试覆盖所有分支）。
- [x] 令牌可校验、篡改/过期被拒。
- [x] 前端预算来自描述符；确认仍需用户勾选。
- [ ] 推送后 CI 四个作业通过。

## 8. 回滚

回退提交；新增字段可选，旧客户端不受影响。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-12：为报告恢复动作下发“动作描述符”和服务端签名的 decision_token。只新增字段与令牌签发，不改旧接口行为。详细代码见 docs/maintenance/refactor-tasks/P1-12-action-descriptors.md §4。

后端：
1. config.py 增加 decision_token_secret: str = ""；.env.example 增加 DECISION_TOKEN_SECRET= 和说明（不要填真实值）。
2. 新建 services/decision_token.py：HMAC-SHA256 签名的 issue(claims) / verify(token)，TTL 30 分钟，错误码 TOKEN_MALFORMED / TOKEN_SIGNATURE_INVALID / TOKEN_EXPIRED；密钥为空时进程内随机生成。
3. models/report_progress.py 增加 SuggestedBudget、ActionDescriptor，ReportRecoverySummary 增加 available_actions。
4. services/report_operation_close.py 增加 recovery_action_descriptors(...)：付费动作（先读 report_recovery_service.py 230-370 行确认哪些动作要预算、何时要确认）requires 含 budget，需要确认时含 charge_ack，并给出建议预算 2/2/240 与确认文案。
5. services/report_progress.py 填充 available_actions；models/task.py 的 TaskBlocking 增加 available_actions，services/task_blocking.py 在报告恢复中断时填充。
6. 新建 tests/unit/test_decision_token.py 与 tests/unit/test_recovery_action_descriptors.py；在现有进度恢复集成测试中断言 available_actions 与 allowed_actions 一致且令牌可校验。

前端：
7. types/reportV3.ts 增加 ActionDescriptor；api/reportV3.ts 预算优先用 descriptor.suggested_budget，回退常量 FALLBACK_RECOVERY_BUDGET；确认框按 descriptor.requires 是否含 charge_ack 显示，文案用 charge_ack_message。确认值仍只能来自用户勾选，P0-01 的测试必须仍通过。

不要改旧接口的请求、响应和校验；不要记录或返回密钥。运行新测试、与改动相关的前端脚本（四项由 CI `frontend` 负责）和 README §3 第 1 级 testmon（第 2 级仅触发时）。
```
