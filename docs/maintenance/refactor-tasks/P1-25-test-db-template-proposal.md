# P1-25（提议）：测试数据库模板化，降低本地磁盘写入与耗时

> 状态：**提议，未排期，不要实施**。需要负责人决定是否排期；不在 [P1 总目标提示词](P1-MASTER-PROMPT.md) 的执行顺序内。
> 基线：`refactor/p1` @ `ede111d`（2026-10-10）。规模：S。前置：无（若与 P1-06/P1-16 同期，见 §6）。

## 1. 问题

`apps/api/mo_api/tests/conftest.py:46-56`：

```python
@pytest.fixture
def engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(eng)
    ...
```

函数级 fixture：**每个用到 `engine` 的用例**都在 `tmp_path` 新建一个 SQLite 文件，并对全部表执行 `create_all`（每张表、每个索引一条 DDL，每条都要落盘提交）。xdist 下每个 worker 各做一遍。另有 `plan_graph`/`execute_graph`（`conftest.py:59`、`:75`）每例新建 checkpoint 库。这是本地测试写盘多、慢的主因；P1-16/P1-11 加表后会更重。

## 2. 方案（草图，实施时核对）

1. 新增会话级 fixture `_schema_template(tmp_path_factory)`：在 `tmp_path_factory.mktemp("db-template") / "template.db"` 建一次库，`create_all` 后 `dispose()`。xdist 下每个 worker 一份（`tmp_path_factory` 天然按 worker 隔离）。
2. `engine` 改为：`shutil.copyfile(template, tmp_path / "test.db")` 后 `create_engine` 指向副本；不再 `create_all`。复制一个小文件远比几十条 DDL 便宜。
3. 保持 `engine` 的名字、作用域（function）与返回类型不变，所有用例无需改动。
4. 可选：`SQLModel.metadata` 在导入后若被测试动态修改（rg `metadata.create_all|Table(` 于 tests/ 核对），这些用例继续自己建库。
5. 不选内存库（`sqlite://` + `StaticPool`）：部分用例按文件路径打开第二个连接或检查 WAL，行为会变。

## 3. 不要改动

- 生产建库路径（`storage/` 下 `create_db_and_tables`、`upgrade_sqlite_*`、P1-06 的迁移）。
- 任何用例的断言；`plan_graph`/`execute_graph` 先不动（第二步再评估）。

## 4. 测试

- 第 0 级：`apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_plan_service.py`（或任一使用 `engine` 的文件，实施时用 `rg -l "def test_.*\bengine\b" apps/api/mo_api/tests` 选 2–3 个）。
- 改的是 `conftest.py`，属第 2 级触发条件：任务结束本地跑一次快速层（`-n 4`）；全量看 CI。
- 记录改动前后快速层耗时与 `tmp` 写入量（例如 `du -sh` 测试临时目录），写进 MO_Process.md。

## 5. 验收

- [ ] 用例数与结果和改动前一致；CI 三个后端/前端作业通过。
- [ ] 快速层本地耗时下降（附数字）。

## 6. 风险与回滚

- 若模板在 P1-16 等加表任务之前生成：模板每次会话重新生成，无陈旧问题。
- 回滚：还原 `conftest.py` 一个提交即可。
