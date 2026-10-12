# P1-06 Alembic 基线与版本检查

> 阶段：P1。对应：主文档 ARCH-015 P1-a。前置：P0-09（CI 必须先在，迁移改动要有回归保障）。规模：L（拆成 4 个小提交）。
> 后续迁移编号（2026-10-10 约定）：`0002_evidence_ledger`（P1-16）、`0003_publication_level`（P1-11）、`0004_run_aggregates`（P2-03）；实施时 `down_revision` 一律取当时的 head。
> 主文档 §7 把它列为“不建议本地单独实施”：完成后必须由项目负责人评审，并在一份**真实库的副本**上演练，不要直接对 `runtime/mo.db` 操作。

## 1. 目标

引入 Alembic 管理 SQLite schema：基线迁移等于当前 schema；新库用迁移建表；旧库先用现有就地升级逻辑带到最新，再 `stamp` 到基线；启动时检查版本，落后时按配置自动升级或拒绝启动。**本任务不改任何表结构**，也不删除 `storage/db.py` 中的就地升级函数（保留一个版本）。

## 2. 背景

- `init_db`（`apps/api/mo_api/storage/db.py:498-509`）：`create_all` 后依次调用 8 个 `upgrade_sqlite_*` 函数（`db.py:46-495`，`PRAGMA table_info` + `ALTER TABLE` / 建新表拷贝改名）。没有版本号。
- 引擎：`get_engine()`（`db.py:36-43`，`lru_cache`）。表模型注册：`db.py:18-21` 导入 `tables`、`agent_tables`、`repo_ingest_tables`。
- 启动：`main.py:59-61` 的 `lifespan` 调用 `init_db()`。
- 测试 fixture `engine`（`tests/conftest.py:45-55`）直接 `SQLModel.metadata.create_all`，不经过 `init_db`；本任务不改它。
- 依赖：当前未安装 Alembic；依赖锁规则见 `refactor-tasks/README.md` §3。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/requirements.txt`、`apps/api/constraints.txt` | 增加 `alembic`（及其依赖 `Mako`）精确版本 |
| 新建 `apps/api/mo_api/storage/alembic/env.py`、`script.py.mako`、`versions/0001_baseline.py` | 迁移环境与基线 |
| 新建 `apps/api/mo_api/storage/migrations.py` | 程序化 Config、`upgrade_to_head`、`stamp_baseline`、`current_revision`、`head_revision` |
| 新建 `apps/api/mo_api/storage/migrate.py` | CLI：`python -m mo_api.storage.migrate {upgrade,current,stamp-baseline}` |
| `apps/api/mo_api/storage/db.py` | `init_db` 改为版本感知 |
| `apps/api/mo_api/config.py` | `db_auto_upgrade: bool = True` |
| 新建 `apps/api/mo_api/tests/unit/test_migrations.py` | 见 §6 |
| `README.md`、`.env.example`、`docs/context/MO_Backend.md`、`MO_Tech.md` | 迁移说明 |

## 4. 逐步修改

### 提交 1：依赖

```bash
uv pip install --python apps/api/.venv/bin/python alembic
apps/api/.venv/bin/python -m pip freeze | grep -iE '^(alembic|mako)=='
```

把输出的两行加入 `apps/api/constraints.txt`（按字母序），`alembic==<同版本>` 加入 `apps/api/requirements.txt` 的“数据存储”附近。再用锁重新安装一次确认无冲突：

```bash
uv pip install --python apps/api/.venv/bin/python -r apps/api/requirements.txt -c apps/api/constraints.txt
```

### 提交 2：迁移环境与基线

1. `storage/migrations.py`：

```python
"""Programmatic Alembic helpers. No alembic.ini; the script dir ships inside the package."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine

BASELINE_REVISION = "0001_baseline"
_SCRIPT_DIR = Path(__file__).resolve().parent / "alembic"


def alembic_config(engine: Engine) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_SCRIPT_DIR))
    cfg.attributes["engine"] = engine
    return cfg


def head_revision(engine: Engine) -> str:
    return ScriptDirectory.from_config(alembic_config(engine)).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def upgrade_to_head(engine: Engine) -> None:
    command.upgrade(alembic_config(engine), "head")


def stamp_baseline(engine: Engine) -> None:
    command.stamp(alembic_config(engine), BASELINE_REVISION)
```

2. `storage/alembic/env.py`：

```python
from __future__ import annotations

from alembic import context
from sqlmodel import SQLModel

from mo_api.storage import agent_tables, repo_ingest_tables, tables  # noqa: F401  register models

target_metadata = SQLModel.metadata


def run_migrations_online() -> None:
    engine = context.config.attributes["engine"]
    with engine.begin() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,   # SQLite 需要 batch 模式做 ALTER
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
```

3. `storage/alembic/script.py.mako`：复制 Alembic 默认模板（`apps/api/.venv/lib/python3.13/site-packages/alembic/templates/generic/script.py.mako`），在导入区加一行 `import sqlmodel`（自动生成的代码会引用 `sqlmodel.sql.sqltypes.AutoString`）。

4. 生成基线（对**空的临时库**自动生成）：

```bash
cd apps/api
.venv/bin/python - <<'PY'
from sqlmodel import create_engine
from alembic import command
from mo_api.storage.migrations import alembic_config
engine = create_engine("sqlite:////tmp/mo-baseline.db")
cfg = alembic_config(engine)
command.revision(cfg, message="baseline", autogenerate=True, rev_id="0001_baseline")
PY
rm -f /tmp/mo-baseline.db
```

   打开生成的 `versions/0001_baseline.py` 检查：应包含所有表的 `op.create_table`、索引与唯一约束；`down_revision = None`。**不要手工改表定义**；如自动生成缺少某些约束，记录下来交给评审。

### 提交 3：版本感知的 `init_db` 与 CLI

1. `config.py` 增加：`db_auto_upgrade: bool = True`（注释：生产建议设为 false，并在发布流程中显式执行 `python -m mo_api.storage.migrate upgrade`）。
2. `db.py`：保留 8 个 `upgrade_sqlite_*` 函数，新增 `_legacy_upgrade(engine)` 包含原 `init_db` 的全部内容（`create_all` + 8 个调用）。改写 `init_db`：

```python
def init_db() -> None:
    """Bring the database to the Alembic head. Legacy databases are upgraded in place, then stamped."""
    from sqlalchemy import inspect

    from .migrations import current_revision, head_revision, stamp_baseline, upgrade_to_head

    engine = get_engine()
    existing = set(inspect(engine).get_table_names())
    if "alembic_version" not in existing:
        if existing:
            _legacy_upgrade(engine)   # 旧库：沿用就地升级，带到基线
            stamp_baseline(engine)
        else:
            upgrade_to_head(engine)   # 新库：迁移建表
            return
    current = current_revision(engine)
    head = head_revision(engine)
    if current == head:
        return
    if get_settings().db_auto_upgrade:
        upgrade_to_head(engine)
        return
    raise RuntimeError(
        f"database schema is at {current}, expected {head}; "
        "run: python -m mo_api.storage.migrate upgrade"
    )
```

3. `storage/migrate.py`：

```python
"""python -m mo_api.storage.migrate {upgrade,current,stamp-baseline}"""

from __future__ import annotations

import argparse

from .db import _legacy_upgrade, get_engine
from .migrations import current_revision, head_revision, stamp_baseline, upgrade_to_head


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mo_api.storage.migrate")
    parser.add_argument("action", choices=["upgrade", "current", "stamp-baseline"])
    args = parser.parse_args(argv)
    engine = get_engine()
    if args.action == "current":
        print(f"current={current_revision(engine)} head={head_revision(engine)}")
    elif args.action == "upgrade":
        upgrade_to_head(engine)
        print(f"upgraded to {head_revision(engine)}")
    else:
        _legacy_upgrade(engine)
        stamp_baseline(engine)
        print("stamped baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

   CLI 只打印版本号，不打印数据库路径以外的配置。

### 提交 4：文档

README“数据库”章节：说明新库自动建表、旧库首次启动自动 stamp、`DB_AUTO_UPGRADE=false` 时需要手动 `python -m mo_api.storage.migrate upgrade`；“新增或修改表必须新增迁移脚本（`command.revision(..., autogenerate=True)`），不要再往 `db.py` 加 `ALTER TABLE`”。`.env.example` 加 `DB_AUTO_UPGRADE=true`。`MO_Backend.md`/`MO_Tech.md` 存储章节同步。

## 5. 不要改动

- 任何表结构、字段、索引（基线必须等于现状）。
- 8 个 `upgrade_sqlite_*` 函数（下一版本再删）。
- 测试 fixture `engine` 的 `create_all`。
- 不对 `runtime/` 下真实库执行任何命令；演练只用副本：`cp runtime/mo.db /tmp/mo-copy.db` 后 `DATABASE_URL=sqlite:////tmp/mo-copy.db`。

## 6. 测试

`tests/unit/test_migrations.py`（每个测试用 `tmp_path` 建独立 SQLite，并 monkeypatch `mo_api.storage.db.get_engine` 返回它；注意 `get_engine` 有 `lru_cache`，直接替换模块属性）：

1. **空库**：`init_db()` 后 `current_revision == head_revision`；`compare_metadata` 无差异：

```python
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
with engine.connect() as conn:
    diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), SQLModel.metadata)
assert diff == []
```

   如出现 SQLite 类型比较的误报（如 JSON/VARCHAR），记录并在 `opts` 中关闭 `compare_type`，不要改模型。

2. **旧库**：先 `SQLModel.metadata.create_all(engine)`（模拟无版本表的旧库），插入一行任务，再 `init_db()`；断言 revision 为基线，数据仍在。
3. **落后且禁止自动升级**：构造 `alembic_version` 值为 `"0000_fake"` 的库（手动 `CREATE TABLE alembic_version(version_num VARCHAR(32) NOT NULL)` 并插入），monkeypatch `get_settings` 返回 `db_auto_upgrade=False` 的替身 → `init_db()` 抛 `RuntimeError`，消息含 `migrate upgrade`。
4. **CLI**：`main(["current"])` 返回 0，输出含 `head=0001_baseline`（用 `capsys`）。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_migrations.py
```

本任务改动建库路径，属于第 2 级触发条件：每一步只跑 `test_migrations.py` 等点名文件，提交前跑第 1 级 testmon（`-n 2`），整个任务结束时本地跑**一次**快速层（`apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4`）；**全量不在本地跑**，推送后看 CI `backend-full`，失败就在分支上修复；最后在真实库**副本**上演练：

```bash
cp runtime/mo.db /tmp/mo-copy.db
DATABASE_URL=sqlite:////tmp/mo-copy.db apps/api/.venv/bin/python -m mo_api.storage.migrate stamp-baseline
DATABASE_URL=sqlite:////tmp/mo-copy.db apps/api/.venv/bin/python -m mo_api.storage.migrate current
```

（在 `apps/api` 目录执行，或设置 `PYTHONPATH=apps/api`。）

## 7. 验收清单

- [x] 依赖以 `==` 锁定，`constraints.txt` 同步。
- [x] 新库经迁移建表，与模型无差异。
- [x] 旧库启动后被 stamp，数据不丢。
- [x] `DB_AUTO_UPGRADE=false` 且落后时拒绝启动并给出命令。
- [x] 真实库副本演练成功，结果记录在 `MO_Process.md`。
- [ ] 负责人评审通过。

### 7.1 评审后修复（2026-10-11，`P1-06-fix`）

S1 评审发现两个缺陷，已在 `refactor/p1` 修复：
1. `python -m mo_api.storage.migrate upgrade` 对未 stamp 的旧库（有业务表、无 `alembic_version`）直接跑基线建表，报 “table already exists”。
2. `init_db` 遇到 `alembic_version` 表存在但为空（stamp 中途中断）且有业务表时，同样误判为新库。

修复：`storage/db.py` 新增 `adopt_legacy_database(engine)`——有业务表且当前版本为空（无版本表或版本表为空）时执行 `_legacy_upgrade` 再 stamp 基线。`init_db` 与 `migrate upgrade` 都先调用它，再按版本升级到 head。新增 3 个测试：旧库 + `migrate upgrade`、空版本表 + 业务表、缺少旧迁移列的旧库（覆盖真实补列路径）。

## 8. 回滚

- 代码：回退 4 个提交。
- 数据：已被 stamp 的库只多了一张 `alembic_version` 表，旧代码忽略它，可安全回滚；如需清理：`DROP TABLE alembic_version;`（先备份）。

## 9. Grok Build 提示词

建议分 4 次粘贴，每次只做一个提交。

```text
你在仓库 MO。任务 P1-06（第 N 步，共 4 步）：引入 Alembic 基线迁移，不改任何表结构。详细说明在 docs/maintenance/refactor-tasks/P1-06-alembic-baseline.md。

第 1 步：用 uv 安装 alembic，pip freeze 取得 alembic 与 Mako 的精确版本，写入 apps/api/constraints.txt；alembic==同版本 写入 apps/api/requirements.txt。用 -r requirements.txt -c constraints.txt 重装确认。
第 2 步：新建 apps/api/mo_api/storage/migrations.py（程序化 Config，script_location 指向同目录 alembic/，engine 放在 cfg.attributes["engine"]），storage/alembic/env.py（导入三个表模块注册模型，render_as_batch=True），script.py.mako（复制 alembic 默认模板并加 import sqlmodel），然后对空的临时 SQLite 自动生成 rev_id="0001_baseline" 的基线迁移。不要手改生成的表定义。
第 3 步：config.py 增加 db_auto_upgrade: bool = True；db.py 把原 init_db 内容移到 _legacy_upgrade(engine)，新 init_db：无 alembic_version 表时，有旧表则 _legacy_upgrade + stamp 基线，空库则 upgrade head；有版本表时，落后则按 db_auto_upgrade 升级或抛 RuntimeError（提示 python -m mo_api.storage.migrate upgrade）。新建 storage/migrate.py CLI（upgrade/current/stamp-baseline）。新建 tests/unit/test_migrations.py 覆盖空库、旧库、落后拒绝、CLI 四种情况。
第 4 步：更新 README、.env.example（DB_AUTO_UPGRADE=true）、MO_Backend.md、MO_Tech.md。

约束：不改表结构，不删 upgrade_sqlite_* 函数，不改测试 fixture engine，不对 runtime/ 下真实库执行命令（只在 /tmp 副本上演练）。每步只运行 test_migrations.py 与点名测试；提交前第 1 级 testmon（-n 2）；任务结束时本地快速层一次（-n 4）；全量交给 CI backend-full，推送后检查。
```
