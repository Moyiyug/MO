# P2-02 执行控制不变量组合测试（并补上“未提供的动作也被接受”的缺口）

> 阶段：P2。对应：主文档 ARCH-002 分阶段步骤 2（P2-b）与“测试与可观测性”。前置：P2-01（策略表）。规模：M（4 个提交，前 3 个只加测试）。
> 依赖说明：主文档建议用 Hypothesis `RuleBasedStateMachine`。当前环境**未安装** Hypothesis（`constraints.txt` 中没有），本任务改用 `itertools` 穷举，不新增依赖；是否引入 Hypothesis 留给后续评审。

## 1. 目标

用穷举组合测试固定三条不变量：

- **I1 策略自洽**（纯函数）：任何失败组合下，动作集合合法、`reject` 总是可选、“需确认扣费”只出现在含付费动作时、空支撑包永远不提供付费重试。
- **I2 每次授权至多一次同类修复**：同一指纹 + 同一修复策略在同一 grant 下第二次被拒（`not_sent` 的记录不算），换新 grant 后再次允许；章节修复与大纲修复使用同一作用域。
- **I3 提供的动作 = 可执行的动作**：对每种失败场景，界面上提供的每个动作，用合法输入调用 `ReportRecoveryService.decide` 必须成功；**未提供**的动作必须被拒绝。

调研时已离线验证：I2 的 11 个用例全部通过；I3 中“提供的动作都能执行”的 32 个组合全部通过，但发现 **9 个未提供的动作被旧接口接受**（见 §2）。第 4 个提交修复此缺口。

## 2. 背景

- 策略：P2-01 的 `services/execution_policy.py` `decide()`；兼容入口 `services/report_operation_close.py:438` `recovery_allowed_actions`。
- 进度读模型用 `boundary.failure_code` 与 `boundary.failure_data` 计算动作（`services/report_progress.py:252-258`）；`ExecutionBoundaryTable.failure_code/failure_data` 在 `storage/tables.py:281-282`。
- 旧恢复接口：`services/report_recovery_service.py:196` `ReportRecoveryService.decide`，按 `request.action` 分四个分支（`:241-292`），**不检查**该动作是否在提供的列表中。P1-13 的新 `decisions` 接口用令牌绑定动作，因此只影响旧接口 `/report/recovery`。
- 已发现被旧接口接受的未提供动作（失败码 → 动作）：`EMPTY_SUPPORT_PACKET` → `approve_retry`、`choose_bounded_report`；`EVIDENCE_INSUFFICIENT` → `approve_retry`；`BUDGET_EXHAUSTED`（两种 request_state）→ `choose_bounded_report`；`MODEL_OUTPUT_CONTRACT_INVALID` → `request_replan`、`choose_bounded_report`；`OPERATOR_REVIEW` → `approve_retry`、`choose_bounded_report`。
- 修复额度：`services/report_budget.py:225` `issue_already_repaired`（有 grant 时排除 `request_state='not_sent'`）、`:278` `assert_issue_repair_allowed`、`:355` `section_repair_already_used`；作用域上下文变量 `_repair_scope`（`:334`，由 `operation_transport_scope` 在 `:461` 设置）。
- 可复用测试辅助：`tests/integration/test_report_recovery_lifecycle.py` 的 `_seed`（`:74`）、`_budget`（`:138`）；`engine` 固件来自 `tests/conftest.py`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/tests/unit/test_execution_invariants.py` | I1、I2 |
| 新建 `apps/api/mo_api/tests/integration/test_recovery_action_invariants.py` | I3 |
| `apps/api/mo_api/services/report_recovery_service.py` | 提交 4：拒绝未提供的动作 |
| `apps/api/mo_api/routers/report.py`（或 P1-13 的问题映射） | 提交 4：新错误码映射为 409 |

## 4. 逐步修改

### 提交 1：I1 策略自洽（纯函数）

```python
import itertools

import pytest

from mo_api.services.execution_policy import ALL_ACTIONS, RULES, decide

CODES = sorted({c for r in RULES for c in r.codes} | {"MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY", "OTHER", ""})
ISSUES = sorted({c for r in RULES for c in r.issue_codes} | {"X"})
PAID = {"approve_retry", "choose_bounded_report"}


def _cases():
    for code in CODES:
        for n in (0, 1, 2):
            for issues in itertools.combinations(ISSUES, n):
                for data_code in (None, "MODEL_OUTPUT_CONTRACT_INVALID"):
                    for charge in (False, True):
                        yield code, set(issues), data_code, charge


@pytest.mark.parametrize("code,issues,data_code,charge", list(_cases()))
def test_policy_is_self_consistent(code, issues, data_code, charge):
    d = decide(failure_code=code, issue_codes=issues, data_code=data_code, charge_unknown=charge)
    assert set(d.user_actions) <= set(ALL_ACTIONS)
    assert len(d.user_actions) == len(set(d.user_actions))
    assert "reject" in d.user_actions
    if d.acknowledgement_required:
        assert PAID & set(d.user_actions)
    if "approve_retry" in d.user_actions:
        assert d.retry_mode == "user_approved"
    if code == "EMPTY_SUPPORT_PACKET" or "EMPTY_SUPPORT_PACKET" in issues:
        assert not PAID & set(d.user_actions)
```

### 提交 2：I2 修复额度（已验证 11 个用例通过）

追加到同一文件：

```python
from uuid import uuid4

from sqlmodel import SQLModel, create_engine

import mo_api.storage.tables  # noqa: F401  register tables
from mo_api.services import report_budget as rb

STRATEGIES = ("outline-repair", rb.SECTION_LOCAL_REPAIR)
STATES = ("reserved", "sent", "received", "unknown", "not_sent")


@pytest.fixture
def ledger_engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'inv.db'}")
    SQLModel.metadata.create_all(engine)
    return engine


def _record(engine, *, op, grant, fp, strategy, state):
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO report_transport_ledger (ledger_id, operation_key, logical_call_id, transport_attempt_id,"
            " request_state, issue_fingerprint, repair_strategy, grant_id, created_at)"
            " VALUES (?, ?, 'l', ?, ?, ?, ?, ?, '2026-10-09 00:00:00')",
            (uuid4().hex, op, uuid4().hex, state, fp, strategy, grant),
        )


@pytest.mark.parametrize("strategy,state", list(itertools.product(STRATEGIES, STATES)))
def test_one_repair_per_grant(ledger_engine, strategy, state):
    engine, op, fp = ledger_engine, "op-1", "fp-1"
    token = rb._repair_scope.set((engine, op, "g1"))
    try:
        rb.assert_issue_repair_allowed(engine, operation_key=op, issue_fingerprint=fp, repair_strategy=strategy)
        _record(engine, op=op, grant="g1", fp=fp, strategy=strategy, state=state)
        if state == "not_sent":
            rb.assert_issue_repair_allowed(engine, operation_key=op, issue_fingerprint=fp, repair_strategy=strategy)
        else:
            with pytest.raises(rb.RepeatedIssueBlocked):
                rb.assert_issue_repair_allowed(engine, operation_key=op, issue_fingerprint=fp, repair_strategy=strategy)
    finally:
        rb._repair_scope.reset(token)
    token = rb._repair_scope.set((engine, op, "g2"))
    try:
        rb.assert_issue_repair_allowed(engine, operation_key=op, issue_fingerprint=fp, repair_strategy=strategy)
    finally:
        rb._repair_scope.reset(token)


def test_section_and_outline_share_scope(ledger_engine):
    engine, op = ledger_engine, "op-1"
    fp = rb.section_local_repair_fingerprint("conclusion")
    token = rb._repair_scope.set((engine, op, "g1"))
    try:
        assert rb.section_repair_already_used("conclusion") is False
        _record(engine, op=op, grant="g1", fp=fp, strategy=rb.SECTION_LOCAL_REPAIR, state="sent")
        assert rb.section_repair_already_used("conclusion") is True
        with pytest.raises(rb.RepeatedIssueBlocked):
            rb.assert_issue_repair_allowed(engine, operation_key=op, issue_fingerprint=fp,
                                           repair_strategy=rb.SECTION_LOCAL_REPAIR)
    finally:
        rb._repair_scope.reset(token)
    token = rb._repair_scope.set((engine, op, "g2"))
    try:
        assert rb.section_repair_already_used("conclusion") is False
    finally:
        rb._repair_scope.reset(token)
```

（直接设置私有 `_repair_scope` 只在测试中允许；`operation_transport_scope` 还会安装传输守卫，这里不需要。）

### 提交 3：I3 提供 = 可执行（已验证“提供的都能执行”32 个组合通过）

`tests/integration/test_recovery_action_invariants.py`：

```python
import pytest
from sqlmodel import Session

from mo_api.models.enums import TaskStatus
from mo_api.models.report_recovery import ReportRecoveryRequest
from mo_api.services.report_operation_close import recovery_allowed_actions
from mo_api.services.report_recovery_service import ReportRecoveryError, ReportRecoveryService
from mo_api.storage.repositories import TaskRepository
from mo_api.tests.integration.test_report_recovery_lifecycle import _budget, _seed

ALL = ("approve_retry", "choose_bounded_report", "request_replan", "reject")
PAID = {"approve_retry", "choose_bounded_report"}
SCENARIOS = [
    ("EMPTY_SUPPORT_PACKET", {"code": "EMPTY_SUPPORT_PACKET"}),
    ("EVIDENCE_INSUFFICIENT", {"code": "EVIDENCE_INSUFFICIENT"}),
    ("BUDGET_EXHAUSTED", {"code": "BUDGET_EXHAUSTED", "request_state": "response_recorded"}),
    ("BUDGET_EXHAUSTED", {"code": "BUDGET_EXHAUSTED", "request_state": "unknown"}),
    ("MODEL_OUTPUT_CONTRACT_INVALID", {"code": "MODEL_OUTPUT_CONTRACT_INVALID", "request_state": "response_recorded"}),
    ("OPERATOR_REVIEW", {"code": "OPERATOR_REVIEW"}),
    ("MODEL_OUTCOME_UNKNOWN", {"code": "MODEL_OUTCOME_UNKNOWN", "request_state": "unknown"}),
    ("SOMETHING_ELSE", {"code": "SOMETHING_ELSE"}),
]
FINGERPRINT = "sha256:" + "a" * 64


def _request(interrupt_id, task_id, action, ack):
    return ReportRecoveryRequest(
        interrupt_id=interrupt_id, idempotency_key=f"k-{task_id}", expected_plan_version=1,
        expected_manifest_fingerprint=FINGERPRINT, action=action,
        approved_budget=_budget() if action in PAID else None,
        acknowledge_possible_duplicate_charge=ack,
    )


@pytest.mark.parametrize("index", range(len(SCENARIOS)))
@pytest.mark.parametrize("action", ALL)
def test_offered_actions_are_exactly_the_executable_ones(engine, index, action):
    code, data = SCENARIOS[index]
    task_id = f"inv-{index}-{action}"
    _seed(engine, task_id)
    with Session(engine) as session:
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)
        service = ReportRecoveryService(session)
        interrupt_id = service.open_wait(task_id, plan_version=1, manifest_fingerprint=FINGERPRINT,
                                         failure_code=code, failure_data=data)
        offered, ack = recovery_allowed_actions(failure_code=code, failure_data=data)
        request = _request(interrupt_id, task_id, action, ack)
        if action in offered:
            service.decide(task_id, request)          # must not raise
        else:
            with pytest.raises(ReportRecoveryError) as caught:
                service.decide(task_id, request)
            assert caught.value.code == "RECOVERY_ACTION_NOT_OFFERED"
```

在提交 3 中，`else` 分支会因当前缺口失败 9 次。为了让提交 3 保持全绿，先把 `else` 分支包成：

```python
        else:
            pytest.xfail("legacy /report/recovery accepts actions it did not offer (fixed in P2-02 commit 4)")
```

### 提交 4：旧接口拒绝未提供的动作（行为变更，需负责人确认）

`report_recovery_service.py` 的 `decide()`，在 `if pending.status is not InterruptStatus.WAITING_USER:` 检查（`:236-240`）之后、`if request.action == "approve_retry":` 之前插入：

```python
        from .report_operation_close import recovery_allowed_actions

        offered, _ack = recovery_allowed_actions(
            failure_code=boundary.failure_code,
            failure_data=boundary.failure_data if isinstance(boundary.failure_data, dict) else None,
        )
        if request.action not in offered:
            raise ReportRecoveryError(
                "RECOVERY_ACTION_NOT_OFFERED",
                "this recovery action is not available for the current failure",
            )
```

`ReportRecoveryError` 默认 `status_code=409`。在路由的错误映射中（`rg -n "RECOVERY_NOT_AVAILABLE" apps/api/mo_api/routers apps/api/mo_api/services/decision_service.py`）把新码与 `RECOVERY_NOT_AVAILABLE` 同样处理（409）。前端：`rg -n "RECOVERY_NOT_AVAILABLE" apps/web/src` 若有文案映射，加同样的中文文案“该恢复动作当前不可用，请刷新后重试”。

然后把提交 3 中的 `pytest.xfail(...)` 换回 `with pytest.raises(...)` 断言。运行现有恢复测试，若有测试依赖“未提供的动作被接受”，**停下来报告**，不要修改那些测试的断言。

## 5. 不要改动

- 策略表规则（P2-01）与 `recovery_allowed_actions` 的结果。
- `report_budget.py` 的任何逻辑。
- 提交 1–3 不改任何产品代码。
- 不新增第三方依赖。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_execution_invariants.py apps/api/mo_api/tests/integration/test_recovery_action_invariants.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```

I3 有 32 个用例，每个都建库，约 20 秒，属正常。

## 7. 验收清单

- [ ] I1 全部通过（约 3216 个参数化用例，已离线验证）。
- [ ] I2 11 个用例通过。
- [ ] 提交 3：23 passed + 9 xfailed（提供的 23 个动作可执行）；提交 4 后 32 passed。
- [ ] 提交 4 获得负责人确认，且现有测试无需改断言。

## 8. 回滚

提交 1–3 只有测试；回退提交 4 即恢复旧接口的宽松行为（同时把 I3 的 else 分支改回 xfail）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P2-02：执行控制不变量组合测试。测试代码在 docs/maintenance/refactor-tasks/P2-02-invariant-tests.md §4，请照抄。不新增依赖（不要安装 hypothesis）。

第 1 步：新建 apps/api/mo_api/tests/unit/test_execution_invariants.py，写 I1 策略自洽测试。提交。
第 2 步：同文件追加 I2 修复额度测试（临时 SQLite + 直接插 report_transport_ledger 行）。提交。
第 3 步：新建 apps/api/mo_api/tests/integration/test_recovery_action_invariants.py（I3），未提供动作的分支先用 pytest.xfail。预期 23 passed、9 xfailed。提交。
第 4 步（需要负责人确认后再做）：在 ReportRecoveryService.decide 中，WAITING_USER 检查之后、按动作分支之前，用 recovery_allowed_actions(boundary.failure_code, boundary.failure_data) 计算提供的动作，不在其中则抛 ReportRecoveryError("RECOVERY_ACTION_NOT_OFFERED", ...)（409）。把 I3 的 xfail 换回断言。若有现有测试因此失败，停下来报告，不要改它们的断言。提交。

约束：不改策略表、recovery_allowed_actions、report_budget.py 的逻辑。
每步运行：apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```
