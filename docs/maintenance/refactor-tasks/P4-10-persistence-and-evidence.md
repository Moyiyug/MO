# P4-10 机制解读：落库（迁移 0004）与证据

> 对应：设计 §7.7、§8（账本）。前置：P4-09。规模：M（2 个提交：1 表与迁移，2 证据）。
> 这个任务改到了数据库和迁移，属于第 2 级测试范围（见 P1-MASTER-PROMPT 的测试分级）。

## 1. 目标
1. 新增表 `mechanism_explainers`、Alembic 迁移 `0004_mechanism_explainers`，以及仓储 `MechanismRepository`。
2. 新建 `services/mechanism/evidence.py`：给每个 `CodeLocation` 写一条 `EvidenceItem`，并把步骤的 `evidence_ids` 回填上。

## 2. 背景
- 迁移先例：`storage/alembic/versions/0002_evidence_ledger.py`、`0003_publication_level.py`。表定义放在 `storage/tables.py`，仓储写法参照 `storage/report_ledger_repository.py`。
- 迁移版本检查（P1-06）：head 由 Alembic 动态读取。`tests/unit/test_migrations.py` 里有 5 处写死了 `"0003_publication_level"`，要改成 `"0004_mechanism_explainers"`（`revision` 必须正好是这个字符串，`down_revision="0003_publication_level"`）。
- 证据：`EvidenceService.add(EvidenceItem) -> id`，按 `task_id + source_uri + locator` 去重。`SourceType.REPO_FILE`、`EvidenceStrength` 定义在 `models/enums.py`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/storage/tables.py` | 加 `MechanismExplainerTable` |
| `apps/api/mo_api/storage/alembic/versions/0004_mechanism_explainers.py` | 新建 |
| `apps/api/mo_api/storage/mechanism_repository.py` | 新建 |
| `apps/api/mo_api/services/mechanism/evidence.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_persistence.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_migrations.py` | 只把 5 处 `0003_publication_level` 改为 `0004_mechanism_explainers`（不放宽其他断言） |

## 4. 步骤

### 提交 1：表 + 迁移 + 仓储
```python
class MechanismExplainerTable(SQLModel, table=True):
    __tablename__ = "mechanism_explainers"
    id: str = Field(primary_key=True)                 # uuid4 hex
    task_id: str = Field(index=True)
    plan_version: int | None = Field(default=None, index=True)
    source_uri: str                                   # 规范 URI
    snapshot_ref: str | None = None
    schema_version: str = "mechanism-v1"
    input_fingerprint: str                            # sha256(snapshot_ref|topic|caps|prompt版本)
    status: str                                       # ok/partial/skipped/failed
    payload: str                                      # RepoMechanism.model_dump_json()
    created_at: datetime                              # UTC aware（遵守 P1-07）
# 唯一约束 (task_id, plan_version, source_uri, input_fingerprint)
```
仓储接口：
- `save(task_id, plan_version, repo: RepoMechanism, fingerprint) -> str`：同指纹已存在时直接返回已有 id，不覆盖。
- `latest(task_id, plan_version, source_uri) -> RepoMechanism | None`
- `list_for_task(task_id, plan_version) -> list[RepoMechanism]`：每个 source_uri 取最新一条。

### 提交 2：证据
```python
def record_evidence(evidence_service, task_id: str, repo: RepoMechanism, src: RepoSource) -> RepoMechanism:
    """对每个 step.locations：EvidenceItem(id=uuid, task_id, source_type=REPO_FILE, source_uri=repo.source_uri,
    locator=loc.locator, quote_or_summary=excerpt(src, loc, 600), strength=STRONG（step.status=="unconfirmed" 时 MEDIUM）,
    material_type=None, used_by=["mechanism_explainer"], created_at=utcnow) → add → 写回 step.evidence_ids。
    ParamCard.locations 同样处理但不回填 evidence 字段（ParamCard 无该字段）。Highlight.evidence_ids = 其 step_ids 的证据并集。
    返回新的 RepoMechanism（model_copy），不原地改。"""

async def doc_evidence(store, evidence_service, task_id, repo: RepoMechanism, src) -> None:
    """每个 confirmed 步骤：query_repo(f"{step.title} {step.locations[0].symbol}", n=3)，取第一个 locator 以 .md/.rst/.txt 结尾的命中，
    写 EvidenceItem(source_type=REPO_FILE, strength=MEDIUM, locator=f"{path}#L{s}-L{e}") 并追加到 step.evidence_ids 末尾。
    RepoVectorError → 跳过。"""
```

## 5. 不要碰
不改 `report_ledger_*`、`evidence_ledger.py`（账本在 P4-12 处理）。迁移只能新增，不能修改 0001～0003。

## 6. 测试
- `test_migration_0004_upgrade_downgrade`：在临时 sqlite 上执行 upgrade head、downgrade -1、再 upgrade head，写法参照现有迁移测试。
- `test_repository_save_idempotent_and_latest`
- `test_record_evidence_locators_and_strength`：用假的 EvidenceService 记录调用，检查 locator 形如 `path#Lx-Ly`、unconfirmed 步骤的 strength 为 MEDIUM。
- `test_doc_evidence_only_docs_and_tolerates_vector_error`

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_persistence.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2   # 第 2 级，一次
```

## 7. 验收
- [ ] 4 个用例通过，第 2 级测试全绿，迁移 head 为 0004。
- [ ] **不对 `runtime/` 下的真实数据库执行任何命令。**

## 8. 回滚
执行 `alembic downgrade` 回到 0003，然后删除新增的文件、撤回 `tables.py` 的改动。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-10：机制解读落库与证据。读 docs/maintenance/refactor-tasks/P4-10-persistence-and-evidence.md。
第 1 步：tables.py 加表、迁移 0004、把 test_migrations.py 的 0003 断言改为 0004、新建 mechanism_repository.py 及测试，提交 "P4-10 (1): ..."。
第 2 步：services/mechanism/evidence.py 及测试，跑一次第 2 级测试，提交 "P4-10 (2): ..."。
不改 0001~0003；不碰 runtime/ 真实数据库；不调用模型。
```
