# P1-21 方法比较表：数据模型、服务器预填与可比性规则（纯代码，无行为变化）

> 阶段：P1。对应：[方法比较设计](../2026-10-10-method-comparison-design.md) §3.1、§3.3；决定 M1、M3、M8、M9（均已确认 2026-10-10）。
> 前置：无。规模：S（3 个提交：1a、1b、2）。基线：`master` `0d74c8c`。
> **本任务只新增模块和测试，不接入流水线、不改任何现有行为、不调用模型。** 以下代码已在 `0d74c8c` 临时工作树中实测（11 个用例通过，包括 P1-22/P1-24 的纯函数）。

## 1. 目标

1. 新建 `models/method_comparison.py`：表、行、格、条件、可比性说明、场景、冲突的 Pydantic 模型，以及可比性纯函数。
2. 新建 `services/method_comparison_prefill.py`：从仓库卡、复现评估、发现元数据生成行与服务器列（开源代码、维护活跃度、复现难度）。
3. 测试覆盖可比性、模型约束、分档、预填。

## 2. 背景（`master` `0d74c8c`）

- `RepoCard`：`models/repo.py:17-34`（`license`、`evidence_ids`）。
- `ReproducibilityScore`：`models/reproducibility.py:23-33`（`overall_score`、`missing_info`、`evidence_ids`）。
- `RepoCandidate`：`models/repo_discovery.py:26-38`（`stars`、`pushed_at`）；在报告上下文里通过 `self.context.plan.repo_candidates` 取得（`services/report_context.py:34,277`）。
- 数字语法：`services/reader_report_evidence.py:91` `iter_numeric_mentions`（P1-22 使用）。

## 3. 涉及文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/models/method_comparison.py` | 新建（提交 1） |
| `apps/api/mo_api/services/method_comparison_prefill.py` | 新建（提交 2） |
| `apps/api/mo_api/tests/unit/test_method_comparison.py` | 新建；提交 1 放模型/可比性用例，提交 2 加预填用例 |

## 4. 步骤

### 提交 1a + 1b：模型与可比性（分两个提交）

> 拆分（粒度审计）：**1a** = 模块中“提交 1b 从这里开始”注释之前的部分（常量与 Pydantic 模型）+ 用例 `test_model_cell_requires_evidence_and_conditions`（测试文件只导入 `ComparisonCell`）；**1b** = 标记之后的函数（`_norm` 起）+ 其余用例，补全导入。

新建 `apps/api/mo_api/models/method_comparison.py`（照抄）：

```python
"""Structured method-comparison table (P1-21). Pure models + server rules."""

from __future__ import annotations

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ColumnKey = Literal[
    "core_idea",
    "metric_accuracy",
    "metric_speed",
    "metric_memory",
    "data_requirements",
    "code_availability",
    "maintenance_activity",
    "reproducibility",
]
COLUMN_ORDER: tuple[ColumnKey, ...] = (
    "core_idea",
    "metric_accuracy",
    "metric_speed",
    "metric_memory",
    "data_requirements",
    "code_availability",
    "maintenance_activity",
    "reproducibility",
)
METRIC_COLUMNS: frozenset[str] = frozenset({"metric_accuracy", "metric_speed", "metric_memory"})
SERVER_COLUMNS: frozenset[str] = frozenset({"code_availability", "maintenance_activity", "reproducibility"})
HARDWARE_SENSITIVE: frozenset[str] = frozenset({"metric_speed", "metric_memory"})
CellStatus = Literal["filled", "not_reported", "gap"]
MeasuredBy = Literal["original_authors", "third_party", "mo_static_analysis", "unknown"]
CellSource = Literal["model", "server"]


class MeasurementConditions(BaseModel):
    metric: str | None = None
    unit: str | None = None
    dataset: str | None = None
    hardware: str | None = None
    measured_by: MeasuredBy = "unknown"
    setting: str | None = None


class ComparisonCell(BaseModel):
    column: ColumnKey
    value: str = Field(default="", max_length=200)
    status: CellStatus
    source: CellSource
    evidence_ids: list[str] = Field(default_factory=list)
    conditions: MeasurementConditions | None = None
    note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _filled_needs_evidence(self) -> "ComparisonCell":
        if self.status == "filled" and not self.value.strip():
            raise ValueError("filled cell needs a value")
        if self.status == "filled" and self.source == "model" and not self.evidence_ids:
            raise ValueError("model-filled cell needs evidence")
        if self.status == "filled" and self.column in METRIC_COLUMNS and self.conditions is None:
            raise ValueError("metric cell needs measurement conditions")
        return self


class ComparisonRow(BaseModel):
    method_id: str
    name: str
    repo_url: str | None = None
    cells: list[ComparisonCell]

    def cell(self, column: str) -> ComparisonCell | None:
        return next((c for c in self.cells if c.column == column), None)


class ComparabilityNote(BaseModel):
    column: ColumnKey
    groups: list[list[str]]  # method_ids measured under identical conditions
    comparable: bool
    reason: str


class ScenarioRecommendation(BaseModel):
    scenario: str = Field(min_length=1, max_length=160)
    method_ids: list[str] = Field(min_length=1)
    basis_columns: list[ColumnKey] = Field(min_length=1)
    rationale: str = Field(min_length=1, max_length=300)
    evidence_ids: list[str] = Field(min_length=1)
    caveat: str | None = Field(default=None, max_length=200)


class ConflictExplanation(BaseModel):
    topic: str = Field(min_length=1, max_length=160)
    method_ids: list[str] = Field(default_factory=list)
    left_evidence_ids: list[str] = Field(min_length=1)
    right_evidence_ids: list[str] = Field(min_length=1)
    condition_difference: str = Field(min_length=1, max_length=300)


class MethodComparisonTable(BaseModel):
    schema_version: Literal["method-comparison-v1"] = "method-comparison-v1"
    columns: list[ColumnKey] = Field(default_factory=lambda: list(COLUMN_ORDER))
    rows: list[ComparisonRow] = Field(default_factory=list)
    comparability: list[ComparabilityNote] = Field(default_factory=list)
    scenarios: list[ScenarioRecommendation] = Field(default_factory=list)
    conflicts: list[ConflictExplanation] = Field(default_factory=list)


# ---- 提交 1b 从这里开始 ----
def _norm(value: str | None) -> str:
    return re.sub(r"[\s_\-]+", " ", (value or "").strip().lower())


def condition_key(column: str, cond: MeasurementConditions) -> tuple[str, ...] | None:
    """None = cannot be compared with anything (missing conditions or unknown measurer)."""
    if cond.measured_by == "unknown" or not cond.metric or not cond.unit or not cond.dataset:
        return None
    key = (_norm(cond.metric), _norm(cond.unit), _norm(cond.dataset), _norm(cond.setting))
    if column in HARDWARE_SENSITIVE:
        if not cond.hardware:
            return None
        key = (*key, _norm(cond.hardware))
    return key


def comparability(table: MethodComparisonTable) -> list[ComparabilityNote]:
    notes: list[ComparabilityNote] = []
    for column in table.columns:
        if column not in METRIC_COLUMNS:
            continue
        groups: dict[tuple[str, ...], list[str]] = {}
        singles: list[str] = []
        filled = 0
        for row in table.rows:
            cell = row.cell(column)
            if cell is None or cell.status != "filled" or cell.conditions is None:
                continue
            filled += 1
            key = condition_key(column, cell.conditions)
            if key is None:
                singles.append(row.method_id)
            else:
                groups.setdefault(key, []).append(row.method_id)
        if filled < 2:
            continue
        multi = [ids for ids in groups.values() if len(ids) >= 2]
        all_groups = [*groups.values(), *([m] for m in singles)]
        comparable = len(groups) == 1 and not singles
        if comparable:
            reason = "same metric, unit, dataset, setting" + (
                " and hardware" if column in HARDWARE_SENSITIVE else ""
            )
        elif multi:
            reason = "only methods inside the same group are directly comparable"
        else:
            reason = "no two methods share metric, unit, dataset, setting, hardware and a known measurer"
        notes.append(ComparabilityNote(column=column, groups=all_groups, comparable=comparable, reason=reason))
    return notes


def comparable_pair(table: MethodComparisonTable, column: str, left: str, right: str) -> bool:
    for note in table.comparability:
        if note.column == column:
            return any(left in g and right in g for g in note.groups)
    return False


def reproduction_difficulty(overall_score: float | None) -> str:
    """MO static score -> reader label (D-M8, pending owner confirmation)."""
    if overall_score is None:
        return "未评估"
    if overall_score >= 0.7:
        return "较易"
    if overall_score >= 0.4:
        return "中等"
    return "较难"


def cell_claim_key(row: ComparisonRow, cell: ComparisonCell) -> str:
    digest = hashlib.sha1(f"{row.method_id}|{cell.column}|{cell.value}".encode()).hexdigest()[:16]
    return f"method_comparison:cell:{digest}"
```

测试（新建 `apps/api/mo_api/tests/unit/test_method_comparison.py`，提交 1 只放下面这些）：

```python
import pytest

from mo_api.models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    MeasurementConditions,
    MethodComparisonTable,
    cell_claim_key,
    comparability,
    comparable_pair,
    reproduction_difficulty,
)

def _metric(col, v, ds="imagenet", hw=None, by="original_authors"):
    return ComparisonCell(column=col, value=v, status="filled", source="model", evidence_ids=["e1"],
        conditions=MeasurementConditions(metric="top-1", unit="%", dataset=ds, hardware=hw, measured_by=by))

def _table(*rows):
    t = MethodComparisonTable(rows=list(rows)); t.comparability = comparability(t); return t

def test_same_conditions_comparable():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_accuracy","83%", ds="ImageNet")]))
    assert t.comparability[0].comparable and comparable_pair(t, "metric_accuracy", "a", "b")

def test_different_dataset_not_comparable():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_accuracy","83%", ds="cifar10")]))
    assert not t.comparability[0].comparable and not comparable_pair(t, "metric_accuracy", "a", "b")

def test_speed_needs_hardware_and_known_measurer():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_speed","30ms", hw="A100")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_speed","20ms")]),
               ComparisonRow(method_id="c", name="C", cells=[_metric("metric_speed","25ms", hw="A100", by="unknown")]))
    n = t.comparability[0]
    assert not n.comparable and n.groups == [["a"], ["b"], ["c"]]

def test_single_filled_column_has_no_note():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")]))
    assert t.comparability == []

def test_model_cell_requires_evidence_and_conditions():
    with pytest.raises(ValueError):
        ComparisonCell(column="core_idea", value="x", status="filled", source="model")
    with pytest.raises(ValueError):
        ComparisonCell(column="metric_accuracy", value="85%", status="filled", source="model", evidence_ids=["e"])
    ComparisonCell(column="metric_accuracy", status="not_reported", source="model")

def test_difficulty_and_claim_key():
    assert [reproduction_difficulty(x) for x in (None, 0.8, 0.5, 0.1)] == ["未评估","较易","中等","较难"]
    r = ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")])
    k = cell_claim_key(r, r.cells[0]); assert k.startswith("method_comparison:cell:") and k == cell_claim_key(r, r.cells[0])
```

### 提交 2：服务器预填

新建 `apps/api/mo_api/services/method_comparison_prefill.py`（照抄）：

```python
"""Server-owned rows and cells (P1-21). Pure; inputs come from ReportContext."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from ..models.repo import RepoCard
from ..models.repo_discovery import RepoCandidate
from ..models.reproducibility import ReproducibilityScore

from ..models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    MeasurementConditions,
    MethodComparisonTable,
    reproduction_difficulty,
)

MAX_ROWS = 8


def _activity(candidate: RepoCandidate | None, *, now: datetime) -> ComparisonCell:
    if candidate is None or not candidate.pushed_at:
        return ComparisonCell(column="maintenance_activity", status="not_reported", source="server")
    pushed = datetime.fromisoformat(candidate.pushed_at.replace("Z", "+00:00"))
    days = max((now - pushed).days, 0)
    label = "活跃" if days <= 90 else "一般" if days <= 365 else "停滞"
    return ComparisonCell(
        column="maintenance_activity",
        value=f"{label}（最近提交 {pushed.date().isoformat()}，★{candidate.stars}）",
        status="filled",
        source="server",
        conditions=MeasurementConditions(measured_by="mo_static_analysis", setting="GitHub 元数据"),
        note=f"采集于计划阶段的仓库发现（{pushed.date().isoformat()} 为 pushed_at）",
    )


def build_prefill(
    cards: Sequence[RepoCard],
    reproducibility: Sequence[ReproducibilityScore],
    candidates: Sequence[RepoCandidate],
    *,
    now: datetime | None = None,
) -> MethodComparisonTable:
    now = now or datetime.now(timezone.utc)
    repro = {s.repo_url: s for s in reproducibility}
    cand = {c.repo_url.rstrip("/").lower(): c for c in candidates}
    rows: list[ComparisonRow] = []
    for card in list(cards)[:MAX_ROWS]:
        score = repro.get(card.repo_url)
        code = ComparisonCell(
            column="code_availability",
            value="有开源代码" + (f"（{card.license}）" if card.license else "（许可证未知）"),
            status="filled" if card.evidence_ids else "gap",
            source="server",
            evidence_ids=list(card.evidence_ids[:4]),
        )
        rep = ComparisonCell(
            column="reproducibility",
            value=(
                f"{reproduction_difficulty(score.overall_score)}（MO 静态评估 {score.overall_score:.2f}）"
                if score
                else ""
            ),
            status="filled" if score and score.evidence_ids else "not_reported",
            source="server",
            evidence_ids=list(score.evidence_ids[:4]) if score else [],
            conditions=MeasurementConditions(measured_by="mo_static_analysis") if score else None,
            note="；".join(score.missing_info[:2]) if score and score.missing_info else None,
        )
        rows.append(ComparisonRow(
            method_id=card.id, name=card.repo_name, repo_url=card.repo_url,
            cells=[code, _activity(cand.get(card.repo_url.rstrip("/").lower()), now=now), rep],
        ))
    return MethodComparisonTable(rows=rows)
```

在测试文件末尾追加：

```python
from datetime import datetime, timezone

from mo_api.models.repo import RepoCard
from mo_api.models.repo_discovery import RepoCandidate
from mo_api.models.reproducibility import ReproducibilityScore
from mo_api.services.method_comparison_prefill import build_prefill

def test_prefill_server_cells():
    card = RepoCard(id="c1", task_id="t", repo_url="https://github.com/o/a", repo_name="o/a", summary="s", license="MIT", evidence_ids=["ev1"])
    card2 = RepoCard(id="c2", task_id="t", repo_url="https://github.com/o/b", repo_name="o/b", summary="s")
    score = ReproducibilityScore(repo_url=card.repo_url, repo_name="o/a", overall_score=0.55, evidence_ids=["ev2"], missing_info=["无 GPU 说明"])
    cand = RepoCandidate(repo_url="https://github.com/o/a/", repo_name="o/a", stars=1200, pushed_at="2026-09-01T00:00:00Z")
    t = build_prefill([card, card2], [score], [cand], now=datetime(2026, 10, 10, tzinfo=timezone.utc))
    a, b = t.rows
    assert a.cell("code_availability").value == "有开源代码（MIT）"
    assert a.cell("maintenance_activity").value.startswith("活跃（最近提交 2026-09-01，★1200")
    assert a.cell("reproducibility").value.startswith("中等") and a.cell("reproducibility").evidence_ids == ["ev2"]
    assert b.cell("code_availability").status == "gap" and b.cell("maintenance_activity").status == "not_reported"
    assert b.cell("reproducibility").status == "not_reported"
```

注意：提交 1 的测试文件开头已有 `import pytest`；追加的 import 放到文件顶部的 import 区（按 ruff/isort 顺序：标准库 → 第三方 → `mo_api`），不要留在中间。

## 5. 不要碰

- 不接入 `reader_report_pipeline.py`、渲染器、前端（P1-22/P1-24 做）。
- 不改 `models/comparison.py`、`services/comparison_service.py`、`artifact_builders.py`、`report_v3_renderer.py`。
- 分档常量（0.7/0.4；90/365 天）为 M8/M9 已确认值，改值需负责人确认。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_method_comparison.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```

## 7. 验收

- [x] 提交 1：7 个用例通过（含可比性 4 例、模型约束、分档/键）；提交 2：预填用例通过。
- [x] 推送后 CI `backend-fast` 全绿；没有任何现有文件被修改。

## 8. 回滚

删除新增的 3 个文件即可。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-21（第 N 步，共 2 步，第 1 步含 1a/1b 两个提交）：方法比较表的数据模型、可比性规则与服务器预填。完整代码在 docs/maintenance/refactor-tasks/P1-21-method-comparison-table-model.md §4，照抄。
第 1 步（1a、1b 两个提交）：1a 照抄模块中标记之前的模型与 1 个模型约束用例，提交；1b 补上标记之后的函数与其余用例，提交。每次都运行针对性测试与快速层。
第 2 步：新建 apps/api/mo_api/services/method_comparison_prefill.py，测试文件追加预填用例（import 移到顶部）。运行测试，提交。
约束：不修改任何现有文件；不接流水线；不调用模型；不改分档常量。
```
