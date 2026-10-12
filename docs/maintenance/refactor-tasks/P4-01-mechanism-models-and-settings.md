# P4-01 机制解读：数据模型与开关（纯代码，无行为变化）

> 阶段：P4（仓库工作流与机制解读）。对应：[设计](../2026-10-12-repo-workflow-explainer-design.md) §5、§6；决定 W1–W9。
> 前置：无。规模：S（1 个提交）。基线：`master`，提交到分支 `feature/p4-mechanism`。
> **本任务只新增模型和配置项，不接入流水线，不调用模型。**

## 1. 目标
1. 新建 `models/mechanism.py`，内容是设计 §5 中的全部 Pydantic 模型。
2. 在 `config.py` 新增设计 §6 中的 `mechanism_*` 配置项。默认关闭。

## 2. 背景
- 先例：`models/method_comparison.py`（P1-21），用 Literal 加 `model_validator` 的写法。
- 配置写法：`config.py` 中的 `report_slot_*` 一组（`rg -n "report_slot_max_calls" apps/api/mo_api/config.py`）。
- 配置"声明即消费"测试 `tests/unit/test_settings_consumption.py`（P1-01）：新字段在被生产代码读取之前，要先加进 `_EXEMPT`，理由写 `"P4 mechanism explainer; wired in P4-11"`。等到 P4-11，这 11 条都要删掉。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/models/mechanism.py` | 新建 |
| `apps/api/mo_api/config.py` | 新增 11 个字段 |
| `apps/api/mo_api/tests/unit/test_mechanism_models.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_settings_consumption.py` | `_EXEMPT` 追加 11 个 `mechanism_*` 条目 |

## 4. 步骤（提交 1）
新建 `apps/api/mo_api/models/mechanism.py`（照抄后按需补 docstring）：

```python
"""Repo workflow / mechanism explainer (P4). Pure models; server owns locations."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field, model_validator

SCHEMA_VERSION = "mechanism-v1"
Language = Literal["python", "cpp", "c", "other"]
Phase = Literal["build", "query", "train", "predict", "persist", "other"]
StepStatus = Literal["confirmed", "unconfirmed", "template"]
BindingKind = Literal["pybind11", "swig", "ctypes", "cython", "pure_python", "unknown"]
UncoveredReason = Literal["cap_files", "cap_functions", "side_branch", "parse_failed", "binding_unresolved"]
EdgeKind = Literal["call", "next", "loop", "branch"]


class CodeLocation(BaseModel):
    path: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    symbol: str | None = None
    language: Language = "other"

    @model_validator(mode="after")
    def _ordered(self) -> "CodeLocation":
        if self.end_line < self.start_line:
            raise ValueError("end_line < start_line")
        return self

    @property
    def locator(self) -> str:
        return f"{self.path}#L{self.start_line}-L{self.end_line}"


class UncoveredItem(BaseModel):
    what: str = Field(min_length=1, max_length=160)
    reason: UncoveredReason
    hint: CodeLocation | None = None


class MechanismStep(BaseModel):
    step_id: str
    order: int = Field(ge=1)
    phase: Phase
    title: str = Field(max_length=40)
    what: str = Field(max_length=240)
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    why: str = Field(default="", max_length=320)
    params: list[str] = Field(default_factory=list)
    locations: list[CodeLocation] = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    status: StepStatus
    note: str | None = Field(default=None, max_length=160)


class MechanismEdge(BaseModel):
    source: str
    target: str
    kind: EdgeKind = "next"
    label: str | None = Field(default=None, max_length=20)


class MechanismPath(BaseModel):
    path_id: str
    phase: Phase
    title: str = Field(max_length=60)
    entry: CodeLocation
    steps: list[MechanismStep] = Field(default_factory=list)
    edges: list[MechanismEdge] = Field(default_factory=list)
    analogy: str | None = Field(default=None, max_length=160)
    uncovered: list[UncoveredItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _edges_reference_steps(self) -> "MechanismPath":
        ids = {s.step_id for s in self.steps}
        for edge in self.edges:
            if edge.source not in ids or edge.target not in ids:
                raise ValueError(f"edge references unknown step: {edge.source}->{edge.target}")
        return self


class ParamCard(BaseModel):
    name: str
    meaning: str = Field(max_length=160)
    effect_up: str = Field(max_length=120)
    effect_down: str = Field(max_length=120)
    typical: str | None = Field(default=None, max_length=60)
    locations: list[CodeLocation] = Field(default_factory=list)
    status: StepStatus = "confirmed"


class Highlight(BaseModel):
    title: str = Field(max_length=40)
    explanation: str = Field(max_length=300)
    step_ids: list[str] = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class Misconception(BaseModel):
    wrong: str = Field(max_length=120)
    right: str = Field(max_length=200)
    step_ids: list[str] = Field(min_length=1)


class TokenUsage(BaseModel):
    prompt: int = 0
    completion: int = 0


class Coverage(BaseModel):
    files_read: int = 0
    functions_traced: int = 0
    llm_calls: int = 0
    cost_tokens: TokenUsage = Field(default_factory=TokenUsage)
    capped: bool = False


class RepoMechanism(BaseModel):
    source_uri: str
    repo_name: str
    snapshot_ref: str | None = None
    languages: list[str] = Field(default_factory=list)
    binding_kind: BindingKind = "unknown"
    one_line: str | None = Field(default=None, max_length=160)
    signature_map: str = ""
    paths: list[MechanismPath] = Field(default_factory=list)
    params: list[ParamCard] = Field(default_factory=list)
    highlights: list[Highlight] = Field(default_factory=list, max_length=3)
    misconceptions: list[Misconception] = Field(default_factory=list, max_length=4)
    coverage: Coverage = Field(default_factory=Coverage)
    status: Literal["ok", "partial", "skipped", "failed"] = "ok"
    skip_reason: str | None = None

    def step(self, step_id: str) -> MechanismStep | None:
        return next((s for p in self.paths for s in p.steps if s.step_id == step_id), None)


class PhaseAlignment(BaseModel):
    phase: Phase
    step_pairs: list[tuple[str | None, str | None]] = Field(default_factory=list)
    note: str | None = None


class MechanismExplainer(BaseModel):
    schema_version: Literal["mechanism-v1"] = SCHEMA_VERSION
    repos: list[RepoMechanism] = Field(default_factory=list, max_length=2)
    alignments: list[PhaseAlignment] = Field(default_factory=list)
    generated_at: str | None = None
```

在 `config.py` 里 `report_slot_benchmark_urls` 那一行之后加入以下字段：

```python
    # P4 仓库机制解读（默认关闭；见 docs/maintenance/2026-10-12-repo-workflow-explainer-design.md §6）
    mechanism_explainer: bool = False
    mechanism_max_repos: int = Field(default=2, ge=1, le=2)
    mechanism_max_paths: int = Field(default=2, ge=1, le=3)
    mechanism_max_files: int = Field(default=18, ge=1, le=40)
    mechanism_max_functions: int = Field(default=10, ge=1, le=24)
    mechanism_max_steps_per_path: int = Field(default=8, ge=2, le=12)
    mechanism_trace_depth: int = Field(default=4, ge=1, le=8)
    mechanism_max_calls: int = Field(default=6, ge=0, le=12)
    mechanism_signature_map_tokens: int = Field(default=2000, ge=200, le=4000)
    mechanism_snippet_chars: int = Field(default=2400, ge=400, le=6000)
    mechanism_entry_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)
```

测试 `tests/unit/test_mechanism_models.py`：

```python
import pytest
from mo_api.config import Settings
from mo_api.models.mechanism import CodeLocation, MechanismEdge, MechanismPath, MechanismStep

def _loc(a=1, b=3):
    return CodeLocation(path="hnswlib/hnswalg.h", start_line=a, end_line=b, symbol="addPoint", language="cpp")

def _step(i):
    return MechanismStep(step_id=f"r:build:{i}", order=i, phase="build", title="t", what="w", locations=[_loc()], status="confirmed")

def test_location_order_and_locator():
    assert _loc(10, 42).locator == "hnswlib/hnswalg.h#L10-L42"
    with pytest.raises(ValueError):
        _loc(5, 4)

def test_step_needs_location():
    with pytest.raises(ValueError):
        MechanismStep(step_id="x", order=1, phase="build", title="t", what="w", locations=[], status="confirmed")

def test_edges_must_reference_steps():
    MechanismPath(path_id="build", phase="build", title="t", entry=_loc(), steps=[_step(1), _step(2)],
                  edges=[MechanismEdge(source="r:build:1", target="r:build:2")])
    with pytest.raises(ValueError):
        MechanismPath(path_id="build", phase="build", title="t", entry=_loc(), steps=[_step(1)],
                      edges=[MechanismEdge(source="r:build:1", target="nope")])

def test_settings_default_off():
    s = Settings(_env_file=None)
    assert s.mechanism_explainer is False and s.mechanism_max_calls == 6 and s.mechanism_max_files == 18
```

（已在临时工作树实测：照抄后，这 4 个用例和 `test_settings_consumption.py` 都通过。）

## 5. 不要碰
- 不改 `models/report_v3.py`（P4-12 再改）、不改任何服务、不改前端。

## 6. 测试
```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_models.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_settings_consumption.py
```

## 7. 验收
- [ ] 4 个用例通过；设置消费测试通过；没有修改其它现有行为。

## 8. 回滚
删除新文件，撤回 `config.py` 新增的那几行。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-01：机制解读的数据模型与配置开关。完整代码在 docs/maintenance/refactor-tasks/P4-01-mechanism-models-and-settings.md §4，照抄。
新建 models/mechanism.py 和测试；在 config.py 加入 mechanism_* 字段；在 tests/unit/test_settings_consumption.py 的 _EXEMPT 里登记这 11 个字段（理由 "P4 mechanism explainer; wired in P4-11"）。
运行 §6 的测试，全绿后提交 "P4-01: mechanism models and settings"。不改其它文件，不调用模型。
```
