# LENS-01 类型、偏好持久化与 API

> 前置：无。依据：[设计 §3](../2026-10-21-notebook-lens-design.md#3-数据与兼容契约)。PRD：F-016、P-008、P-010。规模 M，建议 1a/1b 两次提交。**尚未实施。** 后端路径均相对 `apps/api/mo_api/`。

## 1. 目标

提供可并发安全保存的笔记本设置和全局创建默认。旧数据读作均衡；GET 零写入；新客户端只更新本次修改字段。

## 2. 背景

`NotebookSettingsTable` 只有 JSON 和 updated_at；`NotebookService.update_settings` 整对象写入。NotebookLayout 的 guided 开关和设置表单可能互相覆盖。当前 Alembic head 为 0008，设置页没有全局偏好接口。

## 3. 涉及文件

| 文件 | 职责 |
|---|---|
| `models/notebook.py` | lens/读响应/PATCH schema；不把 revision 混入领域设置 |
| 新 `models/learning_preferences.py` | Lens、LensSnapshot、全局读写模型 |
| `storage/agent_tables.py`；新迁移 `storage/alembic/versions/0009_lens_preferences.py` | 单例表、notebook revision、Guided 快照列 |
| 新 `storage/learning_preferences_repository.py` | 单例读取/原子 CAS |
| 新 `services/learning_preferences.py` | 有效默认和偏好校验 |
| `services/notebook_service.py` | 字段 PATCH/CAS；兼容旧 PUT |
| `routers/notebooks.py`；新 `routers/learning_preferences.py`；`main.py` | 注册、typed 错误、本机写入策略 |
| `tests/unit/test_learning_preferences.py`、`test_notebook_service.py`、`test_migrations.py`；新 `tests/integration/test_learning_preferences_api.py`；`integration/test_notebooks_api.py` | 行为/迁移/API |

## 4. 步骤与提交

- [ ] 1a：写 enum/default/missing-field/迁移测试，运行确认缺能力；加入 schema 与迁移。全局表固定 `global`；notebook revision 旧行为 0；Guided 独立 preference_snapshot JSON 旧行为 `{}`。
- [ ] 在临时空库及 0008 旧库副本 upgrade；核实旧设置、已有 session/笔记和 mastery 不丢。不要读写业务 DB。
- [ ] 1b：先写 HTTP 测试再加服务与 routes。GET 全局 engineering/0、旧笔记本 balanced/0；两者均通过 SQL 计数/行数验证零写入。
- [ ] 新 PATCH 必填 expected_revision，未知字段/null/空更新 422；用 `model_fields_set`/exclude_unset 区分缺省。只有有效字段变更才增加 revision；匹配的 no-op 零写入。
- [ ] CAS 用条件 UPDATE/唯一键插入竞争；两个独立会话同 revision 只允许一个更改成功；另一方 409。DB 约束失败正确 rollback，不掩盖其他错误为 conflict。
- [ ] PUT 保留旧六字段语义；缺 lens 保留当前有效值，服务端用读取的 revision 条件合并，竞争则 409。显式含 lens 必须带 expected_revision，否则 422。新增客户端不使用 PUT。归档写保护、404/409/422 与公开错误契约齐全。
- [ ] 全局写 route 复用现有 settings 的本机限制，不开放新远程权限。保存不触发模型或检索。
- [ ] 相关测试、testmon、一次快速层通过并审阅，分别提交 `LENS-01: preference schema and migration` / `LENS-01: versioned preference APIs`。

请求示例（与设计一致，不以示例替代完整校验）：

```json
{"lens":"implementation","expected_revision":3}
```

成功返回完整笔记本设置并带 revision 4；旧六字段不变。并发 stale revision 不自动重试，返回 SETTINGS_CONFLICT。

## 5. 不要碰

不新增 env/model/provider 配置，不迁移其他全局偏好；不批量回填旧 JSON/turn/note；不修改已发布迁移，不在 GET 修库；不实现用户系统、其他三项新功能。

## 6. 测试

最少覆盖：三值/非法值，old missing→balanced，global missing→engineering，GET 零写，PATCH 未提供字段保持不变，no-op，CAS 单赢家，缺行并发，事务回滚，PUT 省略 lens 保留/与 PATCH 竞争、显式 lens 缺 revision 拒绝，404，归档只读，响应不泄露信息，迁移升降级副本。

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_learning_preferences.py apps/api/mo_api/tests/unit/test_notebook_service.py apps/api/mo_api/tests/unit/test_migrations.py apps/api/mo_api/tests/integration/test_learning_preferences_api.py apps/api/mo_api/tests/integration/test_notebooks_api.py
```

之后按 [索引 §4](LENS-INDEX.md#4-本地命令入口) 运行 testmon 和迁移触发的快速层。小集合串行；已知依赖收集失败精确 ignore 并披露。

## 7. 验收

- [ ] 设计 §3 的所有输入、默认、状态码和 revision 语义有本次测试证据。
- [ ] UI 暂未接入仍不影响旧客户端；服务重启偏好保持；GET 无写入。
- [ ] 迁移仅在副本演练，未触及业务数据；没有 await 持有连接。

## 8. 回滚

先停止服务再回退本任务代码；保留新增数据。删除列/表只在临时副本演练，不对业务库自动 downgrade；已写偏好不丢弃。

## 9. Grok Build 提示词

```text
实施 LENS-01，完整读取本任务和关注视角设计 §3。先写行为测试，按 1a/1b 实现迁移与 API；第一方后续将用 PATCH，旧 PUT 缺 lens 必须保留。运行 §6 和当前分级本地门禁，审阅后本地提交，不安装、不推送、不访问业务 DB。完成后继续 INDEX 下一项。
```
