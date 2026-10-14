# P5-05 论文缓存：迁移 0005 与仓储

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §2 迁移行、§7.6 缓存、§7.7。前置：P5-04。规模：M（1 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
新增三张表和对应仓储，让论文元数据、全文、卡片**跨任务复用**（同一篇论文第二次遇到时不再联网、不再调模型），并按任务保存调研结果。

## 2. 背景
- 表写法照 `storage/tables.py` 的 `MechanismExplainerTable`（约 519 行），仓储照 `storage/mechanism_repository.py`，迁移照 `storage/alembic/versions/0004_mechanism_explainers.py`（**先 `inspector.has_table` 再建**，因为旧启动流程会先 `create_all`）。
- 时间字段用 `mo_api.storage.types` 里的 UTC 类型（看 0004 怎么用）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `storage/tables.py` | 加 `PaperRecordTable`、`PaperCardTable`、`PaperScoutResultTable` |
| `storage/alembic/versions/0005_paper_cache.py` | 新建，`down_revision = "0004_mechanism_explainers"` |
| `storage/paper_repository.py` | 新建 |
| `tests/unit/test_paper_repository.py` | 新建 |
| 如有"迁移头唯一"之类的测试（`rg -n "0004_mechanism" apps/api/mo_api/tests`），按它的写法把 0005 加进去 | 改 |

## 4. 步骤（提交 1）
表结构：
```text
paper_records        主键 paper_key(str)；record_json(text)；fulltext_kind(str|null)；fulltext(text|null，≤ fulltext_chars)；
                     fetched_at；updated_at
paper_cards          主键 id；paper_key(index)；card_version；input_fingerprint(str，片段文本的 sha256 前 16 位)；
                     card_json；created_at；唯一约束 (paper_key, card_version, input_fingerprint)
paper_scout_results  主键 id；task_id(index)；plan_version(int|null)；fingerprint(str)；result_json；created_at；
                     唯一约束 (task_id, plan_version, fingerprint)
```
仓储：
```python
class PaperRepository:
    def __init__(self, engine): ...
    def get_record(self, paper_key) -> tuple[PaperRecord, str | None, str | None] | None   # (record, kind, fulltext)
    def upsert_record(self, record: PaperRecord, *, fulltext_kind=None, fulltext=None) -> None  # 全文为 None 时不覆盖已有全文
    def get_card(self, paper_key, card_version, input_fingerprint) -> PaperCard | None
    def save_card(self, card: PaperCard, input_fingerprint: str) -> None   # 已存在则忽略
    def latest_result(self, task_id, plan_version) -> PaperScoutResult | None
    def save_result(self, task_id, plan_version, fingerprint, result: PaperScoutResult) -> None
```
- 只缓存 `status != "template"` 的卡片（模板卡下次还要再试）。

## 5. 不要碰
不改 0001～0004；不碰 `runtime/` 下的真实数据库（测试用临时 SQLite，照 `test_mechanism_persistence.py` 的 fixture）。

## 6. 测试
- `test_record_roundtrip_and_fulltext_not_overwritten_by_none`
- `test_card_unique_and_template_not_cached`
- `test_result_latest_by_task_and_version`
- `test_migration_upgrade_idempotent`：照 P4 的迁移测试写法，空库 upgrade 到 head 成功；先 create_all 再 upgrade 也成功。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_repository.py apps/api/mo_api/tests/unit/test_mechanism_persistence.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -k "alembic or migration" apps/api/mo_api/tests
```

## 7. 验收
- [ ] 测试通过；`alembic heads` 只有一个头 `0005_paper_cache`。

## 8. 回滚
撤销提交（迁移有 downgrade：删三张表）。

## 9. Grok Build 提示词
```text
任务 P5-05：按 docs/maintenance/refactor-tasks/P5-05-paper-cache-tables.md 加三张表、迁移 0005（照 0004 先 has_table）、storage/paper_repository.py 和测试。不碰 runtime/ 数据库。提交 "P5-05: paper cache tables and repository"。
```
