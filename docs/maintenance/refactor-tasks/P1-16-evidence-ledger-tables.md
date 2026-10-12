# P1-16 证据账本数据表：`report_ledger_claims` 与 `report_ledger_links`

> 阶段：P1。对应：主文档 ARCH-001（证据账本，2026-10-10 决定）；调研与决定清单见 [2026-10-10 证据账本调研](../2026-10-10-evidence-ledger-research-and-decisions.md)。
> 前置：P1-06（Alembic 基线）。规模：M（2 个提交）。基线：`master` `0d74c8c`（行号以此为准；动手前用 `rg` 复核）。
> 本任务**只建表与仓储**，不写入任何数据、不改流水线、不调用模型。写入在 P1-17。

## 1. 目标

1. 新增两张表：
   - `report_ledger_claims`：每份叙事快照里，每个“需要证据”的句子一行（论断）。
   - `report_ledger_links`：论断 → 证据片段的链接，每行带立场 `stance` 与判定来源 `judge`。
2. Alembic 迁移 `0002_evidence_ledger`（`down_revision = "0001_baseline"`），可升可降。
3. 仓储 `ReportLedgerRepository`：`add_claims`、`add_links`、`list_claims`、`list_links`、`stance_counts`。

不存句子原文与证据原文（原文已在快照 `sections` 与 `evidence_items` 中），只存哈希与 id，避免重复和泄露面。

## 2. 背景

- 表定义集中在 `apps/api/mo_api/storage/tables.py`；风格：`SQLModel, table=True`、JSON 列用 `sa_column=Column(JSON)`、`created_at` 用 `_utcnow`（`tables.py:15-16`），**不使用外键**（全文件 0 处 `ForeignKey`），用索引列关联。
- 快照表：`ReportSnapshotTable`（`tables.py:184-212`），主键 `id` 即 `snapshot_id`。
- 仓储风格：`storage/report_v3_repository.py`（`ReportSnapshotRepository` 在 `:99`），构造函数收 `Session`，不自行提交。
- 迁移框架：由 P1-06 引入（`storage/migrations.py`、`storage/alembic/`、`python -m mo_api.storage.migrate`）。若 P1-06 尚未合入，**停止**，不要往 `storage/db.py` 加 `ALTER TABLE`/建表。
- 迁移编号：本任务 `0002_evidence_ledger`；P1-11 改为 `0003_publication_level`；P2-03 改为 `0004_run_aggregates`（这两份任务文件已同步）。若实施时 head 不是 `0001_baseline`，`down_revision` 用实际 head（`python -m mo_api.storage.migrate current`）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/storage/tables.py` | 新增 `ReportLedgerClaimTable`、`ReportLedgerLinkTable`（放在 `ReportSnapshotTable` 之后） |
| 新建 `apps/api/mo_api/storage/alembic/versions/0002_evidence_ledger.py` | 迁移 |
| 新建 `apps/api/mo_api/storage/report_ledger_repository.py` | 仓储 |
| 新建 `apps/api/mo_api/tests/unit/test_report_ledger_repository.py` | 仓储测试 |
| `apps/api/mo_api/tests/unit/test_migrations.py`（P1-06 新建） | 追加迁移升降测试 |
| `docs/context/MO_Backend.md` | 存储章节加两张表的一句话说明 |

## 4. 逐步修改

### 提交 1：表定义与迁移

`tables.py`，在 `ReportSnapshotTable` 类之后插入（已离线验证：内存 SQLite 建表、写入、读回 JSON 列均正常）：

```python
class ReportLedgerClaimTable(SQLModel, table=True):
    """One evidence-required report sentence (a claim) of a narrative snapshot."""

    __tablename__ = "report_ledger_claims"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "claim_key", name="uq_report_ledger_claim"),
    )

    id: str = Field(primary_key=True)
    snapshot_id: str = Field(index=True)
    task_id: str = Field(index=True)
    ledger_version: str = "ledger-v1"
    section_key: str
    claim_key: str                  # f"{section_key}:{sentence_id}"
    sentence_id: str                # P1-10 sentence_units()
    block_id: str
    ordinal: int
    text_hash: str                  # narrative_sentence_hash(text)
    kind: str                       # NarrativeSentenceKind value
    granularity: str = "sentence"   # D2：固定 sentence【待负责人确认 D2】
    criticality: str                # critical | non_critical【待负责人确认 D3】
    verdict: str                    # supported | contradicted | insufficient
    support_claim_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class ReportLedgerLinkTable(SQLModel, table=True):
    """Claim -> evidence fragment link with a stance judgment."""

    __tablename__ = "report_ledger_links"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "claim_key", "evidence_id", "support_claim_id",
            name="uq_report_ledger_link",
        ),
    )

    id: str = Field(primary_key=True)
    snapshot_id: str = Field(index=True)
    task_id: str = Field(index=True)
    claim_key: str
    evidence_id: str = Field(index=True)
    support_claim_id: str
    relationship: str               # support | contradiction（锚点原样）
    origin: str                     # model_anchor（P1-17）| server_retrieval（预留）
    stance: str                     # supports | refutes | neutral | unverified
    confidence: float | None = None
    judge: str | None = None        # grounding_review_v1 | llm:<profile_id>:<prompt_version> | nli:<model>
    created_at: datetime = Field(default_factory=_utcnow)
```

若 P1-07 已合入（时间列统一 UTC），确认新表的 `created_at` 被它的机制覆盖（`rg -n "apply_utc_datetime" apps/api/mo_api/storage`）；未合入则不用管。

迁移：先在**空的临时库**上用 autogenerate 生成，再对照下列内容核对（多出的与本任务无关的差异说明 P1-06 基线不完整，停下报告，不要顺手修）：

```python
"""evidence ledger claims and links"""

import sqlalchemy as sa
import sqlmodel  # noqa: F401
from alembic import op

revision = "0002_evidence_ledger"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_ledger_claims",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("snapshot_id", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("ledger_version", sa.String(), nullable=False),
        sa.Column("section_key", sa.String(), nullable=False),
        sa.Column("claim_key", sa.String(), nullable=False),
        sa.Column("sentence_id", sa.String(), nullable=False),
        sa.Column("block_id", sa.String(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text_hash", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("granularity", sa.String(), nullable=False),
        sa.Column("criticality", sa.String(), nullable=False),
        sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("support_claim_ids", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("snapshot_id", "claim_key", name="uq_report_ledger_claim"),
    )
    op.create_index("ix_report_ledger_claims_snapshot_id", "report_ledger_claims", ["snapshot_id"])
    op.create_index("ix_report_ledger_claims_task_id", "report_ledger_claims", ["task_id"])
    op.create_table(
        "report_ledger_links",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("snapshot_id", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("claim_key", sa.String(), nullable=False),
        sa.Column("evidence_id", sa.String(), nullable=False),
        sa.Column("support_claim_id", sa.String(), nullable=False),
        sa.Column("relationship", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("stance", sa.String(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("judge", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "snapshot_id", "claim_key", "evidence_id", "support_claim_id",
            name="uq_report_ledger_link",
        ),
    )
    op.create_index("ix_report_ledger_links_snapshot_id", "report_ledger_links", ["snapshot_id"])
    op.create_index("ix_report_ledger_links_task_id", "report_ledger_links", ["task_id"])
    op.create_index("ix_report_ledger_links_evidence_id", "report_ledger_links", ["evidence_id"])


def downgrade() -> None:
    op.drop_index("ix_report_ledger_links_evidence_id", "report_ledger_links")
    op.drop_index("ix_report_ledger_links_task_id", "report_ledger_links")
    op.drop_index("ix_report_ledger_links_snapshot_id", "report_ledger_links")
    op.drop_table("report_ledger_links")
    op.drop_index("ix_report_ledger_claims_task_id", "report_ledger_claims")
    op.drop_index("ix_report_ledger_claims_snapshot_id", "report_ledger_claims")
    op.drop_table("report_ledger_claims")
```

要点：

- 新表无回填（旧快照没有账本，读取方必须容忍“没有行”）。
- autogenerate 生成的列类型可能是 `sqlmodel.sql.sqltypes.AutoString()`，与上面的 `sa.String()` 等价，保留生成结果即可；`ledger_version`/`granularity` 有 Python 默认值但数据库层 `nullable=False` 无 server_default，这是有意的（只由代码写入）。
- `storage/alembic/env.py` 已导入 `tables` 模块（P1-06），新表自动被发现；不要新建表模块。

### 提交 2：仓储

新建 `storage/report_ledger_repository.py`：

```python
"""Evidence ledger persistence. Caller owns the transaction."""

from __future__ import annotations

from collections import Counter

from sqlmodel import Session, select

from .tables import ReportLedgerClaimTable, ReportLedgerLinkTable


class ReportLedgerRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_claims(self, rows: list[ReportLedgerClaimTable]) -> None:
        for row in rows:
            self.session.add(row)

    def add_links(self, rows: list[ReportLedgerLinkTable]) -> None:
        for row in rows:
            self.session.add(row)

    def list_claims(self, snapshot_id: str) -> list[ReportLedgerClaimTable]:
        statement = (
            select(ReportLedgerClaimTable)
            .where(ReportLedgerClaimTable.snapshot_id == snapshot_id)
            .order_by(
                ReportLedgerClaimTable.section_key,
                ReportLedgerClaimTable.block_id,
                ReportLedgerClaimTable.ordinal,
            )
        )
        return list(self.session.exec(statement))

    def list_links(self, snapshot_id: str) -> list[ReportLedgerLinkTable]:
        statement = (
            select(ReportLedgerLinkTable)
            .where(ReportLedgerLinkTable.snapshot_id == snapshot_id)
            .order_by(ReportLedgerLinkTable.claim_key, ReportLedgerLinkTable.evidence_id)
        )
        return list(self.session.exec(statement))

    def stance_counts(self, snapshot_id: str) -> Counter:
        return Counter(link.stance for link in self.list_links(snapshot_id))
```

## 5. 不要改动

- `ReportSnapshotTable` 的任何列（`publication_level` 在 P1-11）。
- `storage/db.py` 的旧就地升级函数。
- 流水线、模型、提示词、前端。
- 不写入任何数据；不对真实 `runtime/` 数据库执行迁移（只在临时库或副本上演练）。

## 6. 测试

1. `test_report_ledger_repository.py`（用 `conftest.py:45-56` 的 `engine` 夹具——每个用例独立临时 SQLite 且已 `create_all`；在用例里 `with Session(engine) as session:`）：
   - 写入 2 条论断 + 3 条链接后，`list_claims` 按 `section_key, block_id, ordinal` 排序；`list_links` 返回 3 条；`stance_counts` 例如 `{"supports": 2, "unverified": 1}`。
   - 同一 `(snapshot_id, claim_key)` 写两次 → `session.flush()` 抛 `sqlalchemy.exc.IntegrityError`。
   - 其他快照的行不会被 `list_*` 返回。
2. `test_migrations.py` 追加：在临时文件 SQLite 上 `upgrade head`，`sa.inspect(engine).get_table_names()` 含两张新表；`downgrade 0001_baseline` 后两张表消失；再次 `upgrade head` 成功。若 P1-06 的 `compare_metadata` 测试存在，它必须仍然无差异。

```bash
# 第 1 级（每次提交前，仓库根、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 0 级（每一步）：针对性
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_report_ledger_repository.py apps/api/mo_api/tests/unit/test_migrations.py
# 第 2 级（仅在触发条件满足时，每个任务一次；见 README §3）：快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```

（Windows 把 `apps/api/.venv/bin/python` 换成 `apps/api/.venv/Scripts/python.exe`。本任务改 `storage/tables.py` 与迁移，属第 2 级触发条件：任务结束时本地跑一次快速层；全量由 CI `backend-full` 负责。）

## 7. 验收清单

- [x] 迁移可升、可降、可再升；`compare_metadata` 无差异。
- [x] 仓储测试通过；唯一约束生效。
- [x] 没有任何流水线或 API 行为变化（`git diff --stat` 只含上表文件）。
- [x] `MO_Process.md` 追加记录。

## 8. 回滚

`python -m mo_api.storage.migrate` 降级到 `0001_baseline`（或 `alembic downgrade 0001_baseline`）后回退提交。新表无人读取，不降级也不影响旧代码。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-16（第 N 步，共 2 步）：新增证据账本两张表与仓储。只建表，不写数据，不改流水线。完整代码在 docs/maintenance/refactor-tasks/P1-16-evidence-ledger-tables.md §4，请照抄。前置 P1-06（Alembic）必须已合入；若 apps/api/mo_api/storage/alembic 不存在，停止并报告。

第 1 步：在 apps/api/mo_api/storage/tables.py 的 ReportSnapshotTable 之后加 ReportLedgerClaimTable 和 ReportLedgerLinkTable。在空的临时 SQLite 上 autogenerate 迁移，rev_id="0002_evidence_ledger"，down_revision 为当前 head（应为 0001_baseline），对照文档核对只包含两张表和 5 个索引，带 downgrade。在 tests/unit/test_migrations.py 加升/降/再升测试。提交。
第 2 步：新建 apps/api/mo_api/storage/report_ledger_repository.py（ReportLedgerRepository：add_claims、add_links、list_claims、list_links、stance_counts）。新建 tests/unit/test_report_ledger_repository.py 覆盖排序、唯一约束、快照隔离。docs/context/MO_Backend.md 存储章节加一句说明。提交。

约束：不改 ReportSnapshotTable、db.py、流水线、提示词、前端；不对 runtime/ 下真实数据库执行迁移；不跑 live_model 测试。
每次提交前运行：apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2；每一步只跑本任务点名的测试文件
仅在触发第 2 级时运行一次：apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```
