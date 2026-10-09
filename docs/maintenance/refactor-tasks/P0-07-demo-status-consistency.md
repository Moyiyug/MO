# P0-07 Demo 种子状态与报告快照一致

> 阶段：P0。对应：主文档 ARCH-006 的 P0 切片。前置：无。规模：S。**需要产品确认**（见 §4 第 0 步）。

## 1. 目标

Demo 任务不再同时宣称“已完成（`DONE`）”和“报告不能阅读（`draft`）”。先加一致性测试，再用最小改动让 Demo 停在 `REPORT_DRAFT`（方案 B）。“走 confirm 流程得到 `DONE`”（方案 A）留给后续任务，因为它要求 Demo 报告先达到 `reader_ready`。

## 2. 背景

- 种子直接把任务写成 `DONE`：`apps/api/mo_api/demo/fixtures/demo_task_data.py:359`。
- `DemoService.seed_demo_task`（`apps/api/mo_api/services/demo_service.py:27-67`）每次启动覆盖任务行（`:32-40`），再调用 `generate_for_workflow` 生成 `draft` 快照（`:62-65`），返回 `TaskStatus.DONE`（`:67`）。
- 快照状态枚举：`ReportSnapshotStatus.DRAFT/CONFIRMED`（`apps/api/mo_api/models/report_v3.py:55-58`）。任务状态 `REPORT_DRAFT`、`DONE`：`apps/api/mo_api/models/enums.py:22-24`。
- 现有测试 `apps/api/mo_api/tests/integration/test_demo_fixtures.py:21-62` 断言 `DONE`（`:25-29`）。
- 前端仅 `apps/web/src/api/demo.ts:7-12` 调用种子接口，不依赖 `DONE`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/demo/fixtures/demo_task_data.py` | `:359` 改为 `TaskStatus.REPORT_DRAFT.value` |
| `apps/api/mo_api/services/demo_service.py` | `:67` 返回 `TaskStatus.REPORT_DRAFT` |
| `apps/api/mo_api/tests/integration/test_demo_fixtures.py` | 更新断言；新增一致性测试 |
| `docs/context/MO_Process.md` | 追加完成记录（AGENTS.md 规则） |

## 4. 逐步修改

0. **先确认**：向项目负责人确认“Demo 显示为报告草稿（REPORT_DRAFT）”可以接受。若负责人要求方案 A（DONE + 已确认快照），**停止本任务**，在 `docs/context/MO_Process.md` 记录决定，另开任务。
1. 先写一致性测试（此时应失败，证明问题存在）：

```python
@pytest.mark.asyncio
async def test_demo_status_matches_snapshot(client, engine) -> None:
    with Session(engine) as session:
        await DemoService(session).seed_demo_task()
    task = (await client.get(f"/api/tasks/{DEMO_TASK_ID}")).json()
    versions = (await client.get(f"/api/tasks/{DEMO_TASK_ID}/report/versions")).json()
    statuses = {item["status"] for item in versions}
    if task["status"] == "DONE":
        assert "confirmed" in statuses
    else:
        assert task["status"] == "REPORT_DRAFT"
        assert statuses == {"draft"}
```

2. 修改 fixture：`demo_task_data.py:359` → `"status": TaskStatus.REPORT_DRAFT.value,`。
3. 修改 `demo_service.py:67` → `return TaskCreateResponse(task_id=DEMO_TASK_ID, status=TaskStatus.REPORT_DRAFT)`。
4. 更新 `test_demo_fixtures.py:25-29`：`resp.status is TaskStatus.REPORT_DRAFT`，`r.json()["status"] == "REPORT_DRAFT"`。
5. 检查是否还有其他地方假设 Demo 为 `DONE`：

```bash
rg -n "DEMO_TASK_ID|demo_mo_task_001" apps/api/mo_api apps/web/src
```

   只允许修改测试断言；如果业务代码有依赖，停止并报告。

## 5. 不要改动

- 种子覆盖任务行的方式、`generate_for_workflow` 调用、`allow_legacy_reader_fallback=True`。
- 仓储层状态不变量（属于后续任务，可能大面积影响测试）。
- `POST /api/demo/seed` 的参数（`reset` 参数属于后续任务）。
- Demo 报告内容与证据数据。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_demo_fixtures.py
```

再跑全量后端离线回归、前端 `npm run test:unit`。

## 7. 验收清单

- [ ] 第 1 步的测试在改动前失败、改动后通过。
- [ ] `GET /api/tasks/demo_mo_task_001` 返回 `REPORT_DRAFT`，版本列表只有 `draft`。
- [ ] 无其他业务代码依赖 Demo 为 `DONE`。
- [ ] 产品确认已记录在 `MO_Process.md`。
- [ ] 全量回归通过。

## 8. 回滚

回退提交即可。已有本地库下次启动时种子会覆盖任务行，状态自动跟随代码。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-07：Demo 任务状态是 DONE，但它唯一的报告快照是 draft，互相矛盾。本任务采用方案 B：Demo 停在 REPORT_DRAFT。（项目负责人已确认方案 B；如果没有确认，请先停下询问。）

1. 在 apps/api/mo_api/tests/integration/test_demo_fixtures.py 新增 test_demo_status_matches_snapshot：种子后读取 /api/tasks/{DEMO_TASK_ID} 与 /report/versions；若任务 DONE 则版本中必须有 confirmed，否则任务必须为 REPORT_DRAFT 且版本状态集合为 {"draft"}。先运行确认它失败。
2. apps/api/mo_api/demo/fixtures/demo_task_data.py 第 359 行附近把 "status": TaskStatus.DONE.value 改为 TaskStatus.REPORT_DRAFT.value。
3. apps/api/mo_api/services/demo_service.py 最后的 return 改为 status=TaskStatus.REPORT_DRAFT。
4. 更新同一测试文件里 test_seed_demo_offline_readable 对 DONE 的两处断言为 REPORT_DRAFT。
5. 用 rg -n "DEMO_TASK_ID|demo_mo_task_001" apps/api/mo_api apps/web/src 检查其他依赖；业务代码有依赖则停止并报告。
6. 不要修改种子流程、generate_for_workflow 调用、仓储层或 Demo 数据内容。
7. 运行 apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_demo_fixtures.py，再跑全量后端离线测试与前端 npm run test:unit。在 docs/context/MO_Process.md 追加一条完成记录（含产品决定）。
```
