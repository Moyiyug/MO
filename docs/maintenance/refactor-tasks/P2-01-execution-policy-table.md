# P2-01 执行策略表 execution_policy

> 阶段：P2。对应：主文档 ARCH-005（隐式恢复规则散落）与路线图 §6 P2“策略表”。前置：P1-12（动作描述符使用 `recovery_allowed_actions` 的结果）。规模：S（2 个提交）。
> 纯重构：对外行为（动作列表、是否需要确认扣费）**逐字不变**，用 1508 个组合的等价测试证明。

## 1. 目标

1. 把 `recovery_allowed_actions` 中的 if 链改写为声明式规则表 `services/execution_policy.py`：`失败类别 → 用户可选动作、重试模式、是否需要确认扣费`。
2. `recovery_allowed_actions` 改为委托给策略表，签名与返回值不变。
3. 把“本地修复预算按授权（grant）计”的事实写成策略常量 `REPAIR_BUDGET_SCOPE`，并在 `report_budget.py` 的两个函数文档字符串中引用（不改逻辑）。

## 2. 背景

- `services/report_operation_close.py:438-473` `recovery_allowed_actions(*, failure_code, failure_data) -> (list[str], bool)`：按顺序检查 `EMPTY_SUPPORT_PACKET`、证据缺口四码、`BUDGET_EXHAUSTED`、输出合同类、`OPERATOR_REVIEW`、扣费未知，最后默认全部动作。
- `:123-128` `_ALL_ACTIONS`；`:178` `_issue_codes(failure_data)`；`unknown_charge_pending(failure_code=, failure_data=)` 在同文件。
- 唯一生产调用方：`services/report_progress.py:252-255`；测试：`tests/unit/test_report_sentence_recovery.py`。P1-12 的 `recovery_action_descriptors` 也基于它。
- 修复预算：`services/report_budget.py:278` `assert_issue_repair_allowed`、`:355` `section_repair_already_used`，都以 `_repair_scope`（operation_key, grant_id）为范围。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/execution_policy.py` | 规则表与 `decide()` |
| `apps/api/mo_api/services/report_operation_close.py` | `recovery_allowed_actions` 委托 |
| `apps/api/mo_api/services/report_budget.py` | 只改两个文档字符串 |
| 新建 `apps/api/mo_api/tests/unit/test_execution_policy.py` | 等价测试 |

## 4. 逐步修改

### 提交 1：规则表 + 等价测试（不接线）

`execution_policy.py`（已离线验证与现有函数在 1508 个组合上完全等价）：

```python
"""Declarative recovery policy. One ordered rule list; first match wins."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

FailureCategory = Literal[
    "empty_support", "evidence_gap", "budget_exhausted", "output_contract",
    "operator_review", "charge_unknown", "other",
]
RetryMode = Literal["none", "user_approved", "replan_only"]
RepairBudgetScope = Literal["per_grant"]

ALL_ACTIONS: tuple[str, ...] = ("approve_retry", "choose_bounded_report", "request_replan", "reject")


@dataclass(frozen=True)
class PolicyRule:
    category: FailureCategory
    codes: frozenset[str]            # failure_code values
    issue_codes: frozenset[str]      # failure_data["issue_codes"] values
    data_codes: frozenset[str]       # failure_data["code"] values
    user_actions: tuple[str, ...]
    retry_mode: RetryMode
    ack_from_charge: bool            # acknowledgement follows unknown_charge_pending
    ack_always: bool = False


_EVIDENCE_GAP = frozenset({
    "EVIDENCE_INSUFFICIENT", "RESEARCH_QUESTION_UNSATISFIED",
    "APPROVED_OBJECT_COVERAGE_GAP", "REQUIREMENT_UNSATISFIED",
})

RULES: tuple[PolicyRule, ...] = (
    PolicyRule("empty_support", frozenset({"EMPTY_SUPPORT_PACKET"}), frozenset({"EMPTY_SUPPORT_PACKET"}),
               frozenset(), ("request_replan", "reject"), "replan_only", False),
    PolicyRule("evidence_gap", _EVIDENCE_GAP, _EVIDENCE_GAP, frozenset(),
               ("choose_bounded_report", "request_replan", "reject"), "replan_only", False),
    PolicyRule("budget_exhausted", frozenset({"BUDGET_EXHAUSTED"}), frozenset({"BUDGET_EXHAUSTED"}),
               frozenset(), ("approve_retry", "request_replan", "reject"), "user_approved", True),
    PolicyRule("output_contract", frozenset({"MODEL_OUTPUT_CONTRACT_INVALID"}),
               frozenset({"SCHEMA_INVALID", "DUPLICATE_JSON_KEY", "BINDING_INVALID"}),
               frozenset({"MODEL_OUTPUT_CONTRACT_INVALID"}),
               ("approve_retry", "reject"), "user_approved", False),
    PolicyRule("operator_review", frozenset({"OPERATOR_REVIEW"}), frozenset({"OPERATOR_REVIEW"}),
               frozenset(), ("request_replan", "reject"), "replan_only", False),
)
_CHARGE_UNKNOWN_CODES = frozenset({"MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY"})

# Local repair budget: one repair per issue fingerprint per approved grant
# (see report_budget.assert_issue_repair_allowed / section_repair_already_used).
REPAIR_BUDGET_SCOPE: RepairBudgetScope = "per_grant"


@dataclass(frozen=True)
class PolicyDecision:
    category: FailureCategory
    user_actions: tuple[str, ...]
    retry_mode: RetryMode
    acknowledgement_required: bool


def decide(*, failure_code: str | None, issue_codes: set[str], data_code: object,
           charge_unknown: bool) -> PolicyDecision:
    code = failure_code or ""
    for rule in RULES:
        if code in rule.codes or issue_codes & rule.issue_codes or (
            isinstance(data_code, str) and data_code in rule.data_codes
        ):
            ack = rule.ack_always or (rule.ack_from_charge and charge_unknown)
            return PolicyDecision(rule.category, rule.user_actions, rule.retry_mode, ack)
    if charge_unknown or code in _CHARGE_UNKNOWN_CODES:
        return PolicyDecision("charge_unknown", ALL_ACTIONS, "user_approved", True)
    return PolicyDecision("other", ALL_ACTIONS, "user_approved", False)
```

规则顺序就是原 if 链的顺序，**不要调整顺序**（例如同时有 `EMPTY_SUPPORT_PACKET` 与 `BUDGET_EXHAUSTED` 时，前者优先）。

`tests/unit/test_execution_policy.py`：

```python
import itertools
import pytest
from mo_api.services.execution_policy import decide
from mo_api.services import report_operation_close as roc

CODES = [None, "", "EMPTY_SUPPORT_PACKET", "EVIDENCE_INSUFFICIENT", "RESEARCH_QUESTION_UNSATISFIED",
         "APPROVED_OBJECT_COVERAGE_GAP", "REQUIREMENT_UNSATISFIED", "BUDGET_EXHAUSTED",
         "MODEL_OUTPUT_CONTRACT_INVALID", "OPERATOR_REVIEW", "MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY", "OTHER"]
ISSUES = ["EMPTY_SUPPORT_PACKET", "EVIDENCE_INSUFFICIENT", "BUDGET_EXHAUSTED", "SCHEMA_INVALID",
          "BINDING_INVALID", "OPERATOR_REVIEW", "X"]
DATA_CODES = [None, "MODEL_OUTPUT_CONTRACT_INVALID"]

def _cases():
    for code in CODES:
        for n in (0, 1, 2):
            for issues in itertools.combinations(ISSUES, n):
                for dc in DATA_CODES:
                    for charge in (False, True):
                        yield code, list(issues), dc, charge

@pytest.mark.parametrize("code,issues,dc,charge", list(_cases()))
def test_equiv(monkeypatch, code, issues, dc, charge):
    monkeypatch.setattr(roc, "unknown_charge_pending", lambda **_: charge)
    data = {"issue_codes": issues}
    if dc: data["code"] = dc
    old = roc.recovery_allowed_actions(failure_code=code, failure_data=data)
    new = decide(failure_code=code, issue_codes=set(issues), data_code=data.get("code"), charge_unknown=charge)
    assert (list(new.user_actions), new.acknowledgement_required) == old
```

先在**未接线**状态下运行，1508 个用例应全部通过——此时它对比的是旧 if 链与新表。

### 提交 2：接线

`report_operation_close.py` 的 `recovery_allowed_actions` 函数体替换为：

```python
def recovery_allowed_actions(
    *,
    failure_code: str | None,
    failure_data: Mapping[str, object] | None,
) -> tuple[list[str], bool]:
    """One action list per failure, from execution_policy.RULES. Empty support is not insufficient evidence."""
    from .execution_policy import decide

    data = failure_data if isinstance(failure_data, Mapping) else {}
    decision = decide(
        failure_code=failure_code,
        issue_codes=set(_issue_codes(data)),
        data_code=data.get("code"),
        charge_unknown=unknown_charge_pending(failure_code=failure_code, failure_data=data),
    )
    return list(decision.user_actions), decision.acknowledgement_required
```

接线后，等价测试会变成“自己和自己比”。所以在接线**之前**，把等价测试的期望固化为黄金表：

```bash
cd apps/api && .venv/bin/python - <<'PY'
import itertools, json
from mo_api.tests.unit.test_execution_policy import _cases
from mo_api.services import report_operation_close as roc
rows = []
for code, issues, dc, charge in _cases():
    roc_unknown = roc.unknown_charge_pending
    roc.unknown_charge_pending = lambda **_: charge
    data = {"issue_codes": issues, **({"code": dc} if dc else {})}
    actions, ack = roc.recovery_allowed_actions(failure_code=code, failure_data=data)
    roc.unknown_charge_pending = roc_unknown
    rows.append({"code": code, "issues": issues, "data_code": dc, "charge": charge, "actions": actions, "ack": ack})
open("mo_api/tests/fixtures/execution_policy_golden.json", "w").write(json.dumps(rows, indent=0))
PY
```

（若 `tests/fixtures` 目录不存在，用 `rg --files apps/api/mo_api/tests | rg fixtures | head` 找现有固件目录。）再在测试文件中加一个读取黄金表、对 `recovery_allowed_actions` 逐条断言的用例。之后再做本提交的替换。

`_ALL_ACTIONS` 保留（其它地方可能引用：`rg -n "_ALL_ACTIONS" apps/api/mo_api`），可改为 `_ALL_ACTIONS = list(ALL_ACTIONS)` 从策略模块导入。

`report_budget.py` 两个函数的文档字符串末尾各加一句：`Scope is execution_policy.REPAIR_BUDGET_SCOPE ("per_grant").`

## 5. 不要改动

- 任何动作名、规则顺序、确认扣费的判定。
- `unknown_charge_pending`、`_issue_codes`。
- `report_budget.py` 的逻辑（只改文档字符串）。
- P1-12 的描述符代码（它调用的函数签名不变）。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_execution_policy.py apps/api/mo_api/tests/unit/test_report_sentence_recovery.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```

## 7. 验收清单

- [ ] 提交 1：1508 个等价用例通过。
- [ ] 黄金表已生成并纳入测试；提交 2 后黄金表测试通过。
- [ ] `recovery_allowed_actions` 中不再有 if 链。
- [ ] 全量后端离线测试通过。

## 8. 回滚

回退提交 2 即恢复 if 链；策略模块和测试可以保留。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P2-01：把 report_operation_close.recovery_allowed_actions 的 if 链改写为声明式策略表，行为逐字不变。
完整代码在 docs/maintenance/refactor-tasks/P2-01-execution-policy-table.md §4，请照抄。

第 1 步：新建 apps/api/mo_api/services/execution_policy.py（RULES、decide、REPAIR_BUDGET_SCOPE）和 tests/unit/test_execution_policy.py（参数化等价测试）。不接线，运行测试应 1508 个全部通过。提交。
第 2 步：先按文档生成黄金表 JSON 并加读取黄金表的测试；然后把 recovery_allowed_actions 函数体替换为委托 decide()；report_budget.py 两个函数只在文档字符串里加一句说明。提交。

约束：不改规则顺序、动作名、确认扣费逻辑；不改 report_budget.py 的代码逻辑。
每步运行：apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```
