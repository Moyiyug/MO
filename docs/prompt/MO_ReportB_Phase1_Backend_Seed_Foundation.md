# MO Report B Phase 1 — 后端章节种子基础设施计划

> 目标：为最终的“节点阶段先写章节种子，最后统一润色拼接”的 B 方案打地基。本阶段只增加数据模型、持久化、Repository、Context 聚合与测试，不改变最终报告生成结果，不接入 LLM 润色，不改前端展示。

---

## 0. 给 Claude Code / DeepSeek 的执行约束

你在 MO 仓库根目录工作。请先阅读：

- `AGENTS.md`
- `docs/context/MO_PRD.md`
- `docs/context/MO_Tech.md`
- `docs/context/MO_Backend.md`
- `docs/context/MO_Backend_Testing.md`
- `apps/api/mo_api/models/report.py`
- `apps/api/mo_api/services/report_context.py`
- `apps/api/mo_api/services/report_service.py`
- `apps/api/mo_api/services/report_evidence.py`
- `apps/api/mo_api/storage/tables.py`
- `apps/api/mo_api/storage/repositories.py`
- `apps/api/mo_api/tests/unit/test_report_service.py`
- `apps/api/mo_api/tests/integration/test_report_generation.py`

正式改代码前输出：

```text
I have checked MO context.
This phase implements ReportSectionSeed persistence only.
I will not change report generation output yet.
I will not bypass PlanMode, ExecuteMode, approval gates, waiting_user, evidence labels, or GET /report read-only semantics.
```

本阶段禁止：

- 不重写 `ReportService.generate_async` 的主体生成逻辑。
- 不让 LLM 改 claim / evidence / score / ranking。
- 不改前端。
- 不改 API contract。
- 不新增外部依赖。
- 不引入迁移框架；沿用当前 SQLModel 表定义与测试初始化方式。

---

## 1. 当前代码事实

当前仓库已经有这些基础：

1. `ReportContextService.build(task_id)` 已经聚合：`task / plan / events / repo_cards / evidence_items / comparison / reproducibility`。
2. `Report` 已经有 v2 可选字段：`executive_summary / key_findings / recommendation_summary / evidence_appendix_groups / report_version`。
3. `ReportSection` 已经有 v2 可选字段：`summary / evidence_ids / metadata`。
4. `ReportService.generate_async` 当前仍以 section builder 为中心，最后构造 `Report` 并 `upsert_by_task`。
5. 执行节点目前只写业务结构化数据和 evidence；没有持久化“章节叙事种子”。
6. `report_writer` 节点仍是轻量占位；真正报告预生成在 `ExecutionService._complete_task()` 调用 `ReportService.generate_async(... advance_status=False)`。

因此，本阶段只补“章节种子”这条线，后续 Phase 2 再把节点接上。

---

## 2. 新增业务概念：ReportSectionSeed

### 2.1 设计目的

`ReportSectionSeed` 是每个执行节点在“上下文最完整的时刻”写下的章节素材。它不是最终报告，也不是 claim。它是后续章节润色和总编的输入。

它必须做到：

- 记录本节点对某个报告章节的叙事草稿。
- 保留结构化数据快照，供数据视图展示和排错。
- 保留 evidence_ids，但不生成新的 evidence 事实。
- 允许同一章节由多个节点补充 seed。
- 同一 `task_id + section_key + node` 幂等 upsert，避免重复执行导致爆炸增长。

### 2.2 新增模型文件

新增文件：

```text
apps/api/mo_api/models/report_seed.py
```

建议代码：

```python
"""报告章节种子模型：执行节点写入，ReportService 读取。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ReportSectionSeed(BaseModel):
    """执行节点产出的章节叙事种子。

    不是最终报告，不直接展示给用户；ReportService 会读取它生成 SectionDraft。
    """

    id: str
    task_id: str
    section_key: str
    node: str
    title: str
    narrative_seed: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime | None = None
```

### 2.3 字段规范

- `section_key` 必须对应 `REPORT_SECTION_KEYS` 中的 key。
- `node` 使用工作流节点名，例如 `repo_ingest`、`code_understanding`、`paper_research`、`reproducibility`、`comparison_builder`、`report_writer`。
- `narrative_seed` 是面向后续润色的自然语言素材，允许是短段落或 bullet list。
- `structured_data` 保存本节点输出快照，必须 JSON 可序列化。
- `evidence_ids` 只能引用已存在 evidence，不得虚构。
- `warnings` 保存本节点发现的不确定性、失败、缺失信息。

---

## 3. 新增数据库表

修改：

```text
apps/api/mo_api/storage/tables.py
```

新增 SQLModel 表，风格参考现有 `ReportTable / ComparisonTable / ReproducibilityTable`。

建议代码：

```python
class ReportSectionSeedTable(SQLModel, table=True):
    """报告章节种子持久化表。"""

    __tablename__ = "report_section_seeds"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    section_key: str = Field(index=True)
    node: str = Field(index=True)
    seed_data: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime | None = None
```

如果当前 `tables.py` 中已有 datetime import / Column / JSON import，请复用，不要重复冲突。

### 3.1 不使用唯一约束的原因

当前项目没有迁移框架，SQLite 测试环境下直接加复合唯一约束可能引入兼容问题。先通过 Repository 层实现 `task_id + section_key + node` 幂等 upsert。

---

## 4. 新增 Repository

修改：

```text
apps/api/mo_api/storage/repositories.py
```

新增 import：

```python
from ..models.report_seed import ReportSectionSeed
from .tables import ReportSectionSeedTable
```

新增转换函数：

```python
def _row_to_report_seed(row: ReportSectionSeedTable) -> ReportSectionSeed:
    data = dict(row.seed_data or {})
    data.setdefault("id", row.id)
    data.setdefault("task_id", row.task_id)
    data.setdefault("section_key", row.section_key)
    data.setdefault("node", row.node)
    data.setdefault("created_at", row.created_at)
    data.setdefault("updated_at", row.updated_at)
    return ReportSectionSeed.model_validate(data)
```

新增 Repository：

```python
class ReportSectionSeedRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_by_task(self, task_id: str) -> list[ReportSectionSeed]:
        rows = self.session.exec(
            select(ReportSectionSeedTable)
            .where(ReportSectionSeedTable.task_id == task_id)
            .order_by(ReportSectionSeedTable.created_at.asc())
        ).all()
        return [_row_to_report_seed(r) for r in rows]

    def list_by_task_and_section(self, task_id: str, section_key: str) -> list[ReportSectionSeed]:
        rows = self.session.exec(
            select(ReportSectionSeedTable)
            .where(ReportSectionSeedTable.task_id == task_id)
            .where(ReportSectionSeedTable.section_key == section_key)
            .order_by(ReportSectionSeedTable.created_at.asc())
        ).all()
        return [_row_to_report_seed(r) for r in rows]

    def upsert(self, seed: ReportSectionSeed) -> ReportSectionSeed:
        existing = self.session.exec(
            select(ReportSectionSeedTable)
            .where(ReportSectionSeedTable.task_id == seed.task_id)
            .where(ReportSectionSeedTable.section_key == seed.section_key)
            .where(ReportSectionSeedTable.node == seed.node)
        ).first()

        payload = seed.model_dump(mode="json")
        if existing is None:
            row = ReportSectionSeedTable(
                id=seed.id,
                task_id=seed.task_id,
                section_key=seed.section_key,
                node=seed.node,
                seed_data=payload,
                created_at=seed.created_at,
                updated_at=seed.updated_at,
            )
            self.session.add(row)
            self.session.commit()
            self.session.refresh(row)
            return _row_to_report_seed(row)

        payload["id"] = existing.id
        payload["created_at"] = existing.created_at.isoformat() if hasattr(existing.created_at, "isoformat") else existing.created_at
        payload["updated_at"] = seed.updated_at.isoformat() if seed.updated_at and hasattr(seed.updated_at, "isoformat") else seed.updated_at
        existing.seed_data = payload
        existing.updated_at = seed.updated_at
        self.session.add(existing)
        self.session.commit()
        self.session.refresh(existing)
        return _row_to_report_seed(existing)

    def delete_by_task(self, task_id: str) -> None:
        rows = self.session.exec(
            select(ReportSectionSeedTable).where(ReportSectionSeedTable.task_id == task_id)
        ).all()
        for row in rows:
            self.session.delete(row)
        self.session.commit()
```

### 4.1 删除任务时清理 seed

在 `TaskRepository.delete_bundle` 的 `table_types` 中加入 `ReportSectionSeedTable`。位置建议在 `ReportTable` 附近：

```python
table_types = (
    NodeEventTable,
    ReportTable,
    ReportSectionSeedTable,
    ComparisonTable,
    ...
)
```

---

## 5. 扩展 ReportContext

修改：

```text
apps/api/mo_api/services/report_context.py
```

新增 import：

```python
from ..models.report_seed import ReportSectionSeed
from ..storage.repositories import ReportSectionSeedRepository
```

扩展模型：

```python
class ReportContext(BaseModel):
    task: TaskResponse
    plan: Plan | None = None
    events: list[NodeEvent] = Field(default_factory=list)
    repo_cards: list[RepoCard] = Field(default_factory=list)
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    comparison: ComparisonMatrix | None = None
    reproducibility: ReproducibilityReport | None = None
    report_seeds: list[ReportSectionSeed] = Field(default_factory=list)
```

扩展 build：

```python
return ReportContext(
    task=task,
    plan=PlanRepository(self.session).get_latest_by_task(task_id),
    events=EventRepository(self.session).list_since(task_id, 0),
    repo_cards=RepoCardRepository(self.session).list_by_task(task_id),
    evidence_items=EvidenceRepository(self.session).list_by_task(task_id),
    comparison=ComparisonRepository(self.session).get_by_task(task_id),
    reproducibility=ReproducibilityRepository(self.session).get_by_task(task_id),
    report_seeds=ReportSectionSeedRepository(self.session).list_by_task(task_id),
)
```

### 5.1 暂不改变 ReportService 行为

本阶段只是让 `context.report_seeds` 可用。不要让 `ReportService` 依赖它生成文本。

---

## 6. 新增帮助服务：ReportSeedService

新增文件：

```text
apps/api/mo_api/services/report_seed_service.py
```

目的：后续节点写 seed 时避免每个节点重复 Repository 代码。

建议代码：

```python
"""写入 ReportSectionSeed 的轻量服务。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session

from ..models.report import REPORT_SECTION_KEYS, REPORT_SECTION_TITLES
from ..models.report_seed import ReportSectionSeed
from ..storage.repositories import ReportSectionSeedRepository


class ReportSeedService:
    def __init__(self, session: Session) -> None:
        self.repo = ReportSectionSeedRepository(session)

    def upsert_seed(
        self,
        *,
        task_id: str,
        section_key: str,
        node: str,
        narrative_seed: str,
        title: str | None = None,
        structured_data: dict[str, Any] | None = None,
        evidence_ids: list[str] | None = None,
        warnings: list[str] | None = None,
    ) -> ReportSectionSeed:
        if section_key not in REPORT_SECTION_KEYS:
            raise ValueError(f"unknown report section key: {section_key}")
        now = datetime.now(timezone.utc)
        seed = ReportSectionSeed(
            id=uuid.uuid4().hex,
            task_id=task_id,
            section_key=section_key,
            node=node,
            title=title or REPORT_SECTION_TITLES.get(section_key, section_key),
            narrative_seed=(narrative_seed or "").strip()[:8000],
            structured_data=structured_data or {},
            evidence_ids=list(dict.fromkeys(evidence_ids or [])),
            warnings=list(dict.fromkeys(warnings or [])),
            created_at=now,
            updated_at=now,
        )
        return self.repo.upsert(seed)
```

后续节点可以使用：

```python
with Session(db.get_engine()) as session:
    ReportSeedService(session).upsert_seed(...)
```

---

## 7. 单元测试计划

新增文件：

```text
apps/api/mo_api/tests/unit/test_report_seed_repository.py
apps/api/mo_api/tests/unit/test_report_context_seed.py
```

### 7.1 Repository 测试

测试点：

1. 可以 upsert seed。
2. 同一 `task_id + section_key + node` 第二次 upsert 不新增行，只更新内容。
3. `list_by_task` 按创建时间返回。
4. `list_by_task_and_section` 只返回指定章节。
5. `delete_by_task` 删除所有 seed。

示例：

```python
from datetime import datetime, timezone

from sqlmodel import Session

from mo_api.models.report_seed import ReportSectionSeed
from mo_api.storage.repositories import ReportSectionSeedRepository


def _seed(task_id="t1", section_key="repo_overview", node="repo_ingest", text="seed"):
    return ReportSectionSeed(
        id="s1",
        task_id=task_id,
        section_key=section_key,
        node=node,
        title="仓库概览",
        narrative_seed=text,
        structured_data={"a": 1},
        evidence_ids=["e1"],
        warnings=[],
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_report_seed_upsert_is_idempotent(engine):
    with Session(engine) as session:
        repo = ReportSectionSeedRepository(session)
        first = repo.upsert(_seed(text="first"))
        second = repo.upsert(_seed(text="second"))
        items = repo.list_by_task("t1")

    assert len(items) == 1
    assert items[0].narrative_seed == "second"
    assert first.id == second.id
```

### 7.2 Context 测试

测试 `ReportContextService.build(task_id)` 返回 `report_seeds`。

示例：

```python
def test_report_context_includes_report_seeds(engine):
    task_id = "t-seed"
    with Session(engine) as session:
        _seed_reportable_task(session, task_id)  # 可复用 test_report_service 中的 helper，或本文件内复制一个最小 TaskTable
        ReportSectionSeedRepository(session).upsert(_seed(task_id=task_id))
        ctx = ReportContextService(session).build(task_id)

    assert len(ctx.report_seeds) == 1
    assert ctx.report_seeds[0].section_key == "repo_overview"
```

---

## 8. 集成与回归测试

运行：

```bash
cd apps/api
pytest mo_api/tests/unit/test_report_seed_repository.py -q
pytest mo_api/tests/unit/test_report_context_seed.py -q
pytest mo_api/tests/unit/test_report_service.py -q
pytest mo_api/tests/integration/test_report_generation.py -q
```

验收标准：

- 现有报告生成测试仍通过。
- `GET /report` 行为不变，仍只读。
- `generate-report / regenerate-report / export / confirm-report` 行为不变。
- 新增 seed 表不影响删除任务。
- `ReportContextService.build()` 能返回 `report_seeds`。

---

## 9. 本阶段完成后的交付说明

最终回复必须包含：

1. 新增了哪些模型 / 表 / Repository / 服务。
2. 哪些现有代码被修改。
3. 哪些测试已新增。
4. 哪些命令已运行及结果。
5. 明确说明：本阶段没有改变 ReportService 最终报告生成逻辑。
