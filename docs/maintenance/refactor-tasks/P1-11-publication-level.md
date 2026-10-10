# P1-11 快照发布分级 `publication_level` 与缺口统计 `gap_summary`（来自证据账本）

> 阶段：P1。对应：主文档 ARCH-001 §4.1 数据模型表与第 4 步（P1-d）。
> 前置：P1-06（Alembic）、P1-16（账本表）、P1-17（账本落库）。P1-08 已取消。规模：M（4 个提交）。基线：`master` `0d74c8c`。
> **2026-10-10 修订（证据账本决定）**：原计划的 `report_sentence_units` 表**取消**，由 P1-16 的 `report_ledger_claims`/`report_ledger_links` 取代（同样以服务器 `sentence_id` 为键，且多了逐证据立场）；`gap_summary` 改为来自账本汇总，而不是 P1-08 的句子分级。迁移编号改为 `0003_publication_level`。
> **需要产品负责人确认（PRD R-003 边界，决定清单 D6）**：本任务只做到“记录与展示分级”。真正“带缺口发布”在 P1-19，签字前不得启用。

## 1. 目标（不改变任何发布结论）

1. `report_snapshots` 新增 `publication_level`、`gap_summary` 两列（Alembic 迁移 + 确定性回填）。
2. 新叙事快照写入 `publication_level`（由现有门禁结论确定性映射）与 `gap_summary`（P1-17 账本汇总：各结论计数、关键论断未获支持数、影子档位）。
3. API `ReportSnapshot` 增加可选字段；前端显示分级徽标与缺口统计。

## 2. 背景（`0d74c8c`）

- 表：`storage/tables.py:184-212` `ReportSnapshotTable`（已有 `status`、`reader_ready`、`narrative_workflow_version` 等）。
- 状态：`models/report_v3.py:55` `ReportSnapshotStatus = draft | blocked | confirmed`；`:91` `ReportSnapshot` API 模型。
- 读写转换：`storage/report_v3_repository.py:52` `_snapshot_to_row`、`:77` `_row_to_snapshot`。`create_next`（`:103-122`）保留候选快照的 `id`，只改 `version`/`supersedes_id`。
- 叙事快照创建：`services/reader_report_pipeline.py:1688-1734`：`renderer.render` 生成带 `id` 的快照 → 质量门禁 → `snapshot.model_copy(update={...})`（`:1714`）→ `create_next`（`:1730-1733`）。P1-17 的 `_record_evidence_ledger` 在 `create_next` 之后调用。
- 旧版渲染器 `services/report_v3_renderer.py:493` 写 `reader_ready=False`（兼容快照）；叙事渲染器 `services/reader_report_renderer.py:496` 写 `reader_ready=True`。旧渲染器创建快照：`services/report_v3_orchestration.py:120-126`、`services/report_v3_regeneration.py:845-849`。
- 前端：`apps/web/src/types/reportV3.ts:121` `reader_ready?: boolean`；`features/report/components/ReportArticle.tsx:29-32` 在 `reader_ready !== true` 时显示兼容/不完整提示；`features/report/ReportOverviewView.tsx:23-24`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/storage/alembic/versions/0003_publication_level.py` | 迁移 |
| `apps/api/mo_api/storage/tables.py` | `ReportSnapshotTable` 两列 |
| `apps/api/mo_api/models/report_v3.py` | `PublicationLevel`、`GapSummary`、`ReportSnapshot` 新字段 |
| `apps/api/mo_api/storage/report_v3_repository.py` | 转换函数 |
| 新建 `apps/api/mo_api/services/report_publication.py` | `publication_level_for()`、`gap_summary_from_ledger()` |
| `apps/api/mo_api/services/reader_report_pipeline.py` | 账本计算移到 `model_copy` 之前，写入新字段；行仍在 `create_next` 之后落库 |
| `report_v3_orchestration.py`、`report_v3_regeneration.py` | 旧渲染器路径只写 `publication_level` |
| `apps/web/src/types/reportV3.ts`、`ReportArticle.tsx` | 显示 |

## 4. 逐步修改

### 提交 1：迁移与列

`tables.py`：在 `ReportSnapshotTable` 末尾加：

```python
    publication_level: str | None = Field(default=None, index=True)
    gap_summary: dict | None = Field(default=None, sa_column=Column(JSON))
```

迁移（先 `python -m mo_api.storage.migrate current` 确认 head 是 `0002_evidence_ledger`；用 autogenerate 生成后对照下方修正）：

```python
"""publication level and gap summary"""

import sqlalchemy as sa
import sqlmodel  # noqa: F401
from alembic import op

revision = "0003_publication_level"
down_revision = "0002_evidence_ledger"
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


def downgrade() -> None:
    with op.batch_alter_table("report_snapshots") as batch:
        batch.drop_index("ix_report_snapshots_publication_level")
        batch.drop_column("gap_summary")
        batch.drop_column("publication_level")
```

说明：比主文档多一个取值 `legacy`，用于旧渲染器生成的兼容快照（`reader_ready=False` 但并非被门禁阻断），避免误标成 `blocked`。旧快照的 `gap_summary` 保持 `NULL`（没有账本数据，不伪造）。

注意 P1-06 的 `_legacy_upgrade`：旧库先就地升级到基线再 `stamp 0001`，随后 `upgrade head` 依次执行 `0002`、`0003`；**不要**在 `db.py` 的就地升级函数里再加这两列。

### 提交 2：API 模型与仓储转换

`models/report_v3.py`：

```python
class PublicationLevel(str, Enum):
    READER_READY = "reader_ready"
    READER_READY_WITH_GAPS = "reader_ready_with_gaps"
    BLOCKED = "blocked"
    LEGACY = "legacy"


class GapSummary(BaseModel):
    """Evidence-ledger counts for one snapshot (P1-17). Observation only."""

    ledger_version: str = "ledger-v1"
    claims: int = Field(default=0, ge=0)
    supported: int = Field(default=0, ge=0)
    contradicted: int = Field(default=0, ge=0)
    insufficient: int = Field(default=0, ge=0)
    critical_not_supported: int = Field(default=0, ge=0)
    unverified_links: int = Field(default=0, ge=0)
    ledger_level: PublicationLevel | None = None   # 账本判定档位；P1-19 enforce 后即实际发布档位
```

`ReportSnapshot` 末尾加：

```python
    publication_level: PublicationLevel | None = None
    gap_summary: GapSummary | None = None
```

`_snapshot_to_row` 加 `publication_level=(snapshot.publication_level.value if snapshot.publication_level else None)`、`gap_summary=data["gap_summary"]`（`data` 为该函数里已有的 `snapshot.model_dump(mode="json")` 结果；若变量名不同按实际调整）；`_row_to_snapshot` 加 `"publication_level": row.publication_level, "gap_summary": row.gap_summary`。

### 提交 3：写入新快照

新建 `services/report_publication.py`：

```python
"""Deterministic publication level and ledger gap summary. Never changes a gate decision."""

from __future__ import annotations

from ..models.report_v3 import GapSummary, PublicationLevel, ReportSnapshotStatus
from .evidence_ledger import LEDGER_VERSION, LedgerSummary


def publication_level_for(*, status: ReportSnapshotStatus, reader_ready: bool) -> PublicationLevel:
    if status is ReportSnapshotStatus.BLOCKED:
        return PublicationLevel.BLOCKED
    if reader_ready:
        return PublicationLevel.READER_READY
    return PublicationLevel.LEGACY


def gap_summary_from_ledger(summary: LedgerSummary | None, *, claims: int) -> GapSummary | None:
    if summary is None:
        return None
    return GapSummary(
        ledger_version=LEDGER_VERSION,
        claims=claims,
        supported=summary.verdicts["supported"],
        contradicted=summary.verdicts["contradicted"],
        insufficient=summary.verdicts["insufficient"],
        critical_not_supported=(
            summary.critical_verdicts["contradicted"] + summary.critical_verdicts["insufficient"]
        ),
        unverified_links=summary.unverified_links,
        ledger_level=PublicationLevel(summary.level),
    )
```

`reader_report_pipeline.py`：把 P1-17 的 `_record_evidence_ledger` 拆成“计算”和“落库”两步（日志不变）：

1. 新方法 `_build_evidence_ledger(...) -> tuple[list, list, LedgerSummary, int] | None`：内容为原方法 `try` 块中从 `critical_ids = ...` 到 `ledger_rows(...)` 的部分，返回 `(claim_rows, link_rows, summary, len(claims))`；模式为 `off` 或异常时返回 `None`（异常仍记 `REPORT_EVIDENCE_LEDGER_SKIPPED`）。`snapshot_id` 用渲染器生成的 `snapshot.id`（`create_next` 不改 id）。
2. 在 `snapshot.model_copy(update={...})`（`:1714`）**之前**调用：`ledger = self._build_evidence_ledger(task_id=task_id, snapshot_id=snapshot.id, outline=outline, drafts=drafts, reviews=reviews)`。
3. `model_copy` 的 `update` 中增加：

```python
                    "publication_level": publication_level_for(
                        status=(ReportSnapshotStatus.BLOCKED if evaluation.is_blocked else ReportSnapshotStatus.DRAFT),
                        reader_ready=snapshot.reader_ready,
                    ),
                    "gap_summary": gap_summary_from_ledger(
                        ledger[2] if ledger else None, claims=ledger[3] if ledger else 0,
                    ),
```

4. `create_next(...)` 之后（原 `_record_evidence_ledger` 调用处）改为：

```python
            if ledger is not None:
                try:
                    repository = ReportLedgerRepository(self.session)
                    repository.add_claims(ledger[0])
                    repository.add_links(ledger[1])
                except Exception:  # observation only; must never block a snapshot
                    logger.warning("REPORT_EVIDENCE_LEDGER_SKIPPED task=%s", task_id, exc_info=True)
```

   并把 `REPORT_EVIDENCE_LEDGER` 日志移到这里（内容不变）。P1-17 的 3 个挂钩测试必须仍然通过（只调整其中被 monkeypatch 的函数名，如有）。
5. 旧渲染器（`report_v3_orchestration.py:120-126`、`report_v3_regeneration.py:845-849`）创建快照时同样设置 `publication_level=publication_level_for(status=..., reader_ready=snapshot.reader_ready)`，不写账本、`gap_summary=None`。

动手前核对（不一致时以代码为准）：`rg -n "def _record_evidence_ledger" -A60 apps/api/mo_api/services/reader_report_pipeline.py`；`rg -n "class LedgerSummary" -A6 apps/api/mo_api/services/evidence_ledger.py`。

### 提交 4：前端展示

`types/reportV3.ts`：

```ts
export type PublicationLevel = 'reader_ready' | 'reader_ready_with_gaps' | 'blocked' | 'legacy'
export interface GapSummary {
  ledger_version: string
  claims: number
  supported: number
  contradicted: number
  insufficient: number
  critical_not_supported: number
  unverified_links: number
  ledger_level?: PublicationLevel | null
}
// ReportSnapshot 中：
  publication_level?: PublicationLevel | null
  gap_summary?: GapSummary | null
```

`ReportArticle.tsx`：在现有两个 `reader_ready !== true` 提示之前，当 `snapshot.publication_level === 'reader_ready_with_gaps'` 时渲染 `<section className="mo-report-gaps" role="status">`，列出 `contradicted`、`insufficient` 数量（本任务实际不会出现该值，P1-19 签字后才会；组件先支持）。**不要**改变 `reader_ready` 的现有判断。跑 `npm run test:contracts`，若 OpenAPI 合同检查报新字段，按仓库现有流程更新合同快照。

## 5. 不要改动

- 质量门禁、`evaluation.is_blocked`、`reader_ready` 与 `status` 的计算。
- `db.py` 中的旧就地升级函数。
- 已有快照的任何其它列；回填只写 `publication_level`。
- 前端 `hasCanonicalNarrative` 与 `reader_ready` 判断。
- 账本判定常量（D3/D4）。

## 6. 测试

1. 迁移测试（P1-06 的 `test_migrations.py`）：临时 SQLite 上 `upgrade` 到 `0002_evidence_ledger`，插入 3 行快照（`status='blocked'`；`reader_ready=1`；`reader_ready=0`），再 `upgrade head`，断言回填为 `blocked`、`reader_ready`、`legacy`；`downgrade 0002_evidence_ledger` 成功且两列消失。
2. `test_report_publication.py`：`publication_level_for` 三个分支；`gap_summary_from_ledger(None, claims=0) is None`；用 `evidence_ledger.summarize` 的结果构造时计数一致。
3. 仓储往返：`_snapshot_to_row` → `_row_to_snapshot` 保留新字段；新字段为 None 时旧数据仍可读。
4. 叙事流水线（`test_reader_report_pipeline.py`）：新快照 `publication_level == "reader_ready"`、`gap_summary.claims > 0`；账本构造异常（monkeypatch `evidence_ledger.extract_claims` 抛错）时快照仍创建且 `gap_summary is None`。
5. 前端：`ReportArticle.test.tsx` 加 `reader_ready_with_gaps` 渲染用例。

```bash
# 第 1 级（每次提交前，仓库根、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 2 级（仅在触发条件满足时，每个任务一次；见 README §3）：快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
# 前端（apps/web；Windows 用 npm.cmd）
cd apps/web && npm run test:contracts && npm run test:unit && npm run lint && npm run build
```

真实数据库只在副本上演练：`cp <运行时数据库，默认 ./runtime/mo.db，相对 API 启动目录> /tmp/mo-copy.db`，然后 `cd apps/api && DATABASE_URL=sqlite:////tmp/mo-copy.db .venv/bin/python -m mo_api.storage.migrate upgrade`（`config.py:46` 的 `database_url`，环境变量名 `DATABASE_URL`）。

## 7. 验收清单

- [ ] 迁移可升可降，回填结果确定。
- [ ] 所有现有测试结果不变；没有任何快照因本任务改变 `status`。
- [ ] 新叙事快照有 `publication_level`、`gap_summary`，账本行仍写入。
- [ ] 账本失败不影响快照创建。
- [ ] 带缺口发布没有实现（P1-19，需签字）。

## 8. 回滚

回退代码提交后执行 `python -m mo_api.storage.migrate` 的降级（或 `alembic downgrade 0002_evidence_ledger`）；新列可空，旧代码在不降级时也能运行（忽略未知列）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-11（第 N 步，共 4 步）：给报告快照加 publication_level/gap_summary（gap_summary 来自证据账本）。只记录与展示，不改变任何门禁或发布结论。前置 P1-06、P1-16、P1-17 必须已合入，否则停止。不要新建 report_sentence_units 表（已被 P1-16 的账本表取代）。
完整代码在 docs/maintenance/refactor-tasks/P1-11-publication-level.md §4。

第 1 步：tables.py 给 ReportSnapshotTable 加两列；新建 Alembic 迁移 0003_publication_level（down_revision=0002_evidence_ledger，回填 blocked/reader_ready/legacy，带 downgrade）。写迁移测试。不要改 db.py。提交。
第 2 步：report_v3.py 加 PublicationLevel、GapSummary，ReportSnapshot 加两个可选字段；更新 _snapshot_to_row/_row_to_snapshot。写往返测试。提交。
第 3 步：新建 services/report_publication.py；把 _record_evidence_ledger 拆成 _build_evidence_ledger（model_copy 之前）与落库（create_next 之后）；model_copy 写入两个新字段；旧渲染器路径只写 publication_level。加流水线断言。提交。
第 4 步：前端类型加字段，ReportArticle 支持 reader_ready_with_gaps 提示，不改 reader_ready 现有判断。提交。

约束：不实现带缺口发布；不改门禁；迁移只在临时库或副本上演练；不跑 live_model。
每次提交前运行：apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2；每一步只跑本任务点名的测试文件
仅在触发第 2 级时运行一次：apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2；第 4 步再跑前端四条命令。
```
