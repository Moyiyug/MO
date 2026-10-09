# P1-11 快照发布分级 publication_level 与句子单元表

> 阶段：P1。对应：主文档 ARCH-001 §4.1 数据模型表与第 4 步（P1-d）。前置：P1-06（Alembic）、P1-08（影子判定）、P1-10（sentence_id）。规模：L（4 个提交）。
> **需要产品负责人确认（PRD R-003 边界）**：本任务只做到“记录与展示分级”（A 部分）。真正“带缺口发布”的 B 部分在签字前不得实现，见 §4 末尾。

## 1. 目标

A 部分（本任务实现，不改变任何发布结论）：

1. `report_snapshots` 新增 `publication_level`、`gap_summary` 两列（Alembic 迁移 + 确定性回填）。
2. 新表 `report_sentence_units`：每份叙事快照的逐句判定（来自 P1-08 的 `grade_sentence`、P1-10 的 `sentence_units`）。
3. 新快照写入 `publication_level`（由现有门禁结论确定性映射）和 `gap_summary`（影子判定统计）。
4. API `ReportSnapshot` 增加可选字段；前端显示分级徽标与缺口统计。

## 2. 背景

- 表：`storage/tables.py:184-213` `ReportSnapshotTable`（已有 `status`、`reader_ready`、`narrative_workflow_version` 等）。
- 状态：`models/report_v3.py:55` `ReportSnapshotStatus = draft | blocked | confirmed`；`:91` `ReportSnapshot` API 模型。
- 读写转换：`storage/report_v3_repository.py:51` `_snapshot_to_row`、`:77` `_row_to_snapshot`。
- 叙事快照创建：`services/reader_report_pipeline.py:1704-1733`：质量门禁 `evaluation.is_blocked` 时 `status=BLOCKED`，然后 `ReportSnapshotRepository.create_next`。此处 `drafts`（`dict[str, NarrativeSectionDraft]`）在作用域内（`:1673`、`:1697`）。
- 旧版渲染器 `services/report_v3_renderer.py:493` 写 `reader_ready=False`（兼容快照）；叙事渲染器 `services/reader_report_renderer.py:496` 写 `reader_ready=True`。
- 前端：`apps/web/src/types/reportV3.ts:121` `reader_ready?: boolean`；`features/report/components/ReportArticle.tsx:29-32` 在 `reader_ready !== true` 时显示兼容/不完整提示；`features/report/ReportOverviewView.tsx:23-24`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/storage/alembic/versions/0002_publication_level.py` | 迁移 |
| `apps/api/mo_api/storage/tables.py` | 两列 + `ReportSentenceUnitTable` |
| `apps/api/mo_api/models/report_v3.py` | `PublicationLevel` 枚举、`GapSummary`、`ReportSnapshot` 新字段 |
| `apps/api/mo_api/storage/report_v3_repository.py` | 转换函数 + `ReportSentenceUnitRepository` |
| 新建 `apps/api/mo_api/services/report_publication.py` | `publication_level_for()`、`build_sentence_unit_rows()` |
| `apps/api/mo_api/services/reader_report_pipeline.py` | `:1713-1733` 写入新字段与句子单元 |
| `apps/web/src/types/reportV3.ts`、`ReportArticle.tsx` | 显示 |

## 4. 逐步修改

### 提交 1：迁移与表

`tables.py`：在 `ReportSnapshotTable` 末尾加：

```python
    publication_level: str | None = Field(default=None, index=True)
    gap_summary: dict | None = Field(default=None, sa_column=Column(JSON))
```

新表（放在 `ReportSnapshotTable` 之后；若 P1-07 已完成，`created_at` 会被 `apply_utc_datetime` 自动处理）：

```python
class ReportSentenceUnitTable(SQLModel, table=True):
    __tablename__ = "report_sentence_units"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "section_key", "sentence_id", name="uq_report_sentence_unit"),
    )

    id: str = Field(primary_key=True)
    snapshot_id: str = Field(index=True)
    task_id: str = Field(index=True)
    section_key: str
    sentence_id: str
    block_id: str
    ordinal: int
    text_hash: str
    kind: str | None = None
    verdict: str                      # supported | weak | unsupported | not_required
    support_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    degraded_from: str | None = None  # A 部分恒为 None
    issue_codes: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)
```

迁移（先 `python -m mo_api.storage.migrate current` 确认 head 是 `0001_baseline`；用 autogenerate 生成后对照下方修正）：

```python
"""publication level and sentence units"""

import sqlalchemy as sa
import sqlmodel  # noqa: F401
from alembic import op

revision = "0002_publication_level"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("report_snapshots") as batch:
        batch.add_column(sa.Column("publication_level", sa.String(), nullable=True))
        batch.add_column(sa.Column("gap_summary", sa.JSON(), nullable=True))
        batch.create_index("ix_report_snapshots_publication_level", ["publication_level"])
    op.execute(
        "UPDATE report_snapshots SET publication_level = CASE "
        "WHEN status = 'blocked' THEN 'blocked' "
        "WHEN reader_ready = 1 THEN 'reader_ready' "
        "ELSE 'legacy' END "
        "WHERE publication_level IS NULL"
    )
    op.create_table(
        "report_sentence_units",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("snapshot_id", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("section_key", sa.String(), nullable=False),
        sa.Column("sentence_id", sa.String(), nullable=False),
        sa.Column("block_id", sa.String(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text_hash", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=True),
        sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("support_ids", sa.JSON(), nullable=True),
        sa.Column("degraded_from", sa.String(), nullable=True),
        sa.Column("issue_codes", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("snapshot_id", "section_key", "sentence_id", name="uq_report_sentence_unit"),
    )
    op.create_index("ix_report_sentence_units_snapshot_id", "report_sentence_units", ["snapshot_id"])
    op.create_index("ix_report_sentence_units_task_id", "report_sentence_units", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_report_sentence_units_task_id", "report_sentence_units")
    op.drop_index("ix_report_sentence_units_snapshot_id", "report_sentence_units")
    op.drop_table("report_sentence_units")
    with op.batch_alter_table("report_snapshots") as batch:
        batch.drop_index("ix_report_snapshots_publication_level")
        batch.drop_column("gap_summary")
        batch.drop_column("publication_level")
```

说明：比主文档多一个取值 `legacy`，用于旧渲染器生成的兼容快照（`reader_ready=False` 但并非被门禁阻断），避免把它们误标成 `blocked`。

注意 P1-06 的 `_legacy_upgrade`：旧库先就地升级到基线再 `stamp 0001`，随后 `upgrade head` 会执行本迁移，**不要**在 `db.py` 的就地升级函数里再加这两列。

### 提交 2：API 模型与仓储

`models/report_v3.py`：

```python
class PublicationLevel(str, Enum):
    READER_READY = "reader_ready"
    READER_READY_WITH_GAPS = "reader_ready_with_gaps"
    BLOCKED = "blocked"
    LEGACY = "legacy"


class GapSummary(BaseModel):
    supported: int = Field(default=0, ge=0)
    weak: int = Field(default=0, ge=0)
    unsupported: int = Field(default=0, ge=0)
    not_required: int = Field(default=0, ge=0)
    shadow_level: PublicationLevel | None = None      # P1-08 影子判定结论，仅供观察
```

`ReportSnapshot` 末尾加：

```python
    publication_level: PublicationLevel | None = None
    gap_summary: GapSummary | None = None
```

`_snapshot_to_row` 加 `publication_level=(snapshot.publication_level.value if snapshot.publication_level else None)`、`gap_summary=data["gap_summary"]`；`_row_to_snapshot` 加 `"publication_level": row.publication_level, "gap_summary": row.gap_summary`。

新增仓储（同文件）：

```python
class ReportSentenceUnitRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_all(self, rows: list[ReportSentenceUnitTable]) -> None:
        for row in rows:
            self.session.add(row)

    def list_for_snapshot(self, snapshot_id: str) -> list[ReportSentenceUnitTable]:
        statement = (
            select(ReportSentenceUnitTable)
            .where(ReportSentenceUnitTable.snapshot_id == snapshot_id)
            .order_by(ReportSentenceUnitTable.section_key, ReportSentenceUnitTable.block_id, ReportSentenceUnitTable.ordinal)
        )
        return list(self.session.exec(statement))
```

### 提交 3：写入新快照

`services/report_publication.py`：

```python
"""Deterministic publication level and sentence-unit rows. Never changes a gate decision."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import uuid4

from ..models.reader_report import NarrativeSectionDraft
from ..models.report_v3 import GapSummary, PublicationLevel, ReportSnapshotStatus
from ..storage.tables import ReportSentenceUnitTable
from .reader_report_validation import narrative_sentence_hash
from .report_shadow_grading import ShadowGrade, grade_sentence
from .sentence_units import sentence_units


def publication_level_for(*, status: ReportSnapshotStatus, reader_ready: bool) -> PublicationLevel:
    if status is ReportSnapshotStatus.BLOCKED:
        return PublicationLevel.BLOCKED
    if reader_ready:
        return PublicationLevel.READER_READY
    return PublicationLevel.LEGACY


def gap_summary_for(shadow: ShadowGrade | None) -> GapSummary | None:
    if shadow is None:
        return None
    return GapSummary(
        supported=shadow.verdicts["supported"],
        weak=shadow.verdicts["weak"],
        unsupported=shadow.verdicts["unsupported"],
        not_required=shadow.verdicts["not_required"],
        shadow_level=PublicationLevel(shadow.level),
    )


def build_sentence_unit_rows(*, snapshot_id: str, task_id: str,
                             drafts: Mapping[str, NarrativeSectionDraft]) -> list[ReportSentenceUnitTable]:
    rows: list[ReportSentenceUnitTable] = []
    for section_key, draft in drafts.items():
        kinds = {s.location.model_dump_json(): s.kind for s in draft.sentence_annotations}
        anchors: dict[str, list] = {}
        for anchor in draft.claim_anchors:
            if anchor.location is not None:
                anchors.setdefault(anchor.location.model_dump_json(), []).append(anchor)
        for unit in sentence_units(draft):
            key = unit.location.model_dump_json()
            unit_anchors = anchors.get(key, [])
            kind = kinds.get(key)
            rows.append(ReportSentenceUnitTable(
                id=str(uuid4()), snapshot_id=snapshot_id, task_id=task_id,
                section_key=section_key, sentence_id=unit.sentence_id, block_id=unit.block_id,
                ordinal=unit.ordinal, text_hash=narrative_sentence_hash(unit.text),
                kind=getattr(kind, "value", kind),
                verdict=grade_sentence(kind, unit_anchors),
                support_ids=sorted({e for a in unit_anchors for e in a.evidence_ids}),
                issue_codes=[],
            ))
    return rows
```

动手前核对（不一致时以代码为准并调整上面的代码）：

- `draft.sentence_annotations` 的元素是否有 `.location` 和 `.kind`：`rg -n "class NarrativeSentence\b" -A10 apps/api/mo_api/models/reader_report.py`。
- P1-08 中 `grade_sentence(kind, anchors)` 与 `ShadowGrade` 字段名（`verdicts`、`level`）：`rg -n "def grade_sentence|class ShadowGrade" -A8 apps/api/mo_api/services/report_shadow_grading.py`。

`reader_report_pipeline.py:1713` 的 `snapshot.model_copy(update={...})` 中增加：

```python
                    "publication_level": publication_level_for(
                        status=(ReportSnapshotStatus.BLOCKED if evaluation.is_blocked else ReportSnapshotStatus.DRAFT),
                        reader_ready=snapshot.reader_ready,
                    ),
                    "gap_summary": gap_summary_for(shadow_grade),
```

其中 `shadow_grade` 在同一函数里、`model_copy` 之前计算（`validation_issues` 已在作用域内，见 `:1711`）：

```python
            try:
                shadow_grade = grade_drafts(drafts, [issue.code for issue in current_publish_blockers(validation_issues)])
            except Exception:  # observation only
                logger.warning("REPORT_SHADOW_GRADE_SKIPPED task=%s", task_id, exc_info=True)
                shadow_grade = None
```

（`grade_drafts` 来自 P1-08 的 `services/report_shadow_grading.py`；`current_publish_blockers` 在该文件已被使用，`rg -n "current_publish_blockers" apps/api/mo_api/services/reader_report_pipeline.py` 确认导入。若 `validation_issues` 元素没有 `.code`，按 P1-08 钩子的写法取码。）

`create_next(...)` 之后、`stage_repo.complete` 之前：

```python
            try:
                ReportSentenceUnitRepository(self.session).add_all(
                    build_sentence_unit_rows(snapshot_id=snapshot.id, task_id=task_id, drafts=drafts)
                )
            except Exception:  # observation only; must never block a snapshot
                logger.warning("REPORT_SENTENCE_UNITS_SKIPPED task=%s", task_id, exc_info=True)
```

注意：`add_all` 和快照在同一事务里；异常只可能来自构造阶段，`flush` 之前，所以不会污染会话。旧渲染器（`report_v3_orchestration.py:126`、`report_v3_regeneration.py:849`）创建快照时同样设置 `publication_level=publication_level_for(status=..., reader_ready=snapshot.reader_ready)`，不写句子单元。

### 提交 4：前端展示

`types/reportV3.ts`：

```ts
export type PublicationLevel = 'reader_ready' | 'reader_ready_with_gaps' | 'blocked' | 'legacy'
export interface GapSummary { supported: number; weak: number; unsupported: number; not_required: number; shadow_level?: PublicationLevel | null }
// ReportSnapshot 中：
  publication_level?: PublicationLevel | null
  gap_summary?: GapSummary | null
```

`ReportArticle.tsx`：在现有两个 `reader_ready !== true` 提示之前，当 `snapshot.publication_level === 'reader_ready_with_gaps'` 时渲染 `<section className="mo-report-gaps" role="status">`，列出 `weak`、`unsupported` 数量（A 部分实际不会出现该值，但组件要先支持）。**不要**改变 `reader_ready` 的现有判断。跑 `npm run test:contracts`，若 OpenAPI 合同检查报新字段，按仓库现有流程更新合同快照。

### B 部分（需产品签字后另开任务）

签字后才做：开关 `report_gap_publication_enabled=False`；门禁结论中只有 `DEGRADABLE_CODES` 时，把相关句子降级（改为 `pending` 标注或移除）、写 `degraded_from`、`publication_level=reader_ready_with_gaps`、`status=draft`；前端显示缺口清单与“补研究”入口；监控降级比例 > 20% 告警。

## 5. 不要改动

- 质量门禁、`evaluation.is_blocked`、`reader_ready` 与 `status` 的计算。
- `db.py` 中的旧就地升级函数。
- 已有快照的任何其它列；回填只写 `publication_level`。
- 前端 `hasCanonicalNarrative` 与 `reader_ready` 判断。

## 6. 测试

1. 迁移测试（放在 P1-06 的迁移测试文件旁）：在临时 SQLite 上 `upgrade` 到 `0001_baseline`，插入 3 行快照（`status='blocked'`；`reader_ready=1`；`reader_ready=0`），再 `upgrade head`，断言回填为 `blocked`、`reader_ready`、`legacy`；再 `downgrade 0001_baseline` 成功且两列消失。
2. `test_report_publication.py`：`publication_level_for` 三个分支；`build_sentence_unit_rows` 对 `test_reader_report_validation._draft("conclusion")` 生成的行数等于 `len(sentence_units(draft))`，`sentence_id` 唯一。
3. 仓储往返：`_snapshot_to_row` → `_row_to_snapshot` 保留新字段；新字段为 None 时旧数据仍可读。
4. 在现有叙事流水线集成测试中加断言：新快照 `publication_level == "reader_ready"`，且 `report_sentence_units` 有行；构造函数抛异常（monkeypatch）时快照仍创建。
5. 前端：`ReportArticle.test.tsx` 加 `reader_ready_with_gaps` 渲染用例。

```bash
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
export PATH=/home/box/tools/node24/bin:$PATH
cd apps/web && npm run test:contracts && npm test -- --run && npm run lint && npm run build
```

真实数据库只在副本上演练：`cp <运行时数据库，默认 ./runtime/mo.db，相对 API 启动目录> /tmp/mo-copy.db`，然后 `cd apps/api && DATABASE_URL=sqlite:////tmp/mo-copy.db .venv/bin/python -m mo_api.storage.migrate upgrade`（`config.py:46` 的 `database_url`，环境变量名 `DATABASE_URL`）。

## 7. 验收清单

- [ ] 迁移可升可降，回填结果确定。
- [ ] 所有现有测试结果不变；没有任何快照因本任务改变 `status`。
- [ ] 新叙事快照有 `publication_level`、`gap_summary`、句子单元行。
- [ ] 句子单元写入失败不影响快照创建。
- [ ] B 部分没有实现（开关不存在或默认关闭）。
- [ ] 产品负责人签字记录链接写入 PR 描述（B 部分前置）。

## 8. 回滚

回退代码提交后执行 `python -m mo_api.storage.migrate` 的降级（或 `alembic downgrade 0001_baseline`）；新列可空，旧代码在不降级时也能运行（忽略未知列）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-11 A 部分：给报告快照加 publication_level/gap_summary，并新增 report_sentence_units 表。只记录与展示，不改变任何门禁或发布结论。前置 P1-06、P1-08、P1-10 已完成。
完整代码在 docs/maintenance/refactor-tasks/P1-11-publication-level.md §4。

第 1 步：tables.py 加两列和 ReportSentenceUnitTable；新建 Alembic 迁移 0002_publication_level（down_revision=0001_baseline，回填 blocked/reader_ready/legacy，带 downgrade）。写迁移升降与回填测试。不要改 db.py 的旧升级函数。提交。
第 2 步：report_v3.py 加 PublicationLevel、GapSummary，ReportSnapshot 加两个可选字段；更新 _snapshot_to_row/_row_to_snapshot；加 ReportSentenceUnitRepository。写往返测试。提交。
第 3 步：新建 services/report_publication.py（publication_level_for、gap_summary_for、build_sentence_unit_rows）。先按文档核对 NarrativeSentence 字段和 P1-08 的函数签名。在 reader_report_pipeline.py 创建叙事快照时写入新字段，并在 try/except 中写句子单元（失败只记 warning）。旧渲染器路径只写 publication_level。提交。
第 4 步：前端类型加字段，ReportArticle 支持 reader_ready_with_gaps 提示，不改 reader_ready 现有判断。提交。

约束：不要实现“带缺口发布”（B 部分需要产品签字）；不改门禁；迁移只在临时库或副本上演练。
每步运行后端全量离线测试；第 4 步再跑前端 contracts/test/lint/build（命令见文档 §6）。
```
