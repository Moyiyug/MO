# LENS-04 引导学习全阶段快照

> 前置：LENS-01、02 公共快照接口。依据：[设计 §4](../2026-10-21-notebook-lens-design.md#4-三类运行快照)。PRD F-016/F-017/P-010。规模 M，4a/4b。路径相对 `apps/api/mo_api/`。

## 1. 目标

路线及教/测/评等阶段使用同一冻结视角，材料和真实依赖不变；当前路线不因设置改变重排，重新规划采用新值且保留 mastery。

## 2. 背景

`notebook_guided.py` 的 state 会在推进/教学/完成时整体重置。快照必须放 01 已建的 session.preference_snapshot 独立列。HTTP 与 `agent_research_facade._learning` 都可启动/推进。

## 3. 涉及文件

`services/notebook_guided.py`、`services/agent_research_facade.py`（仅统一入口）、`services/notebook_lens.py`、`models/notebook.py` 中 Guided 只读响应、`routers/notebooks.py`（必要投影）；`tests/unit/test_notebook_guided.py`、`test_agent_domain_tools.py`、`integration/test_notebooks_api.py`。

## 4. 步骤与提交

- [ ] 4a 写 start/restart/旧 session/multi-step/重启测试；session 创建时 snapshot schema 1 + 有效 notebook lens。retry 沿原 session；restart 显式新 session，并保留独立概念掌握度。未知 schema/非法非空快照停止生成且零模型调用，missing/空对象运行兼容 balanced。
- [ ] guided GET/事件投影展示 session 的实际视角；旧 session 无字段用兼容值，不从当前设置补历史。
- [ ] 4b 所有模型阶段 PLAN、TEACH、CHECK、GRADE、HINT、REVEAL、ASIDE 均从 session snapshot 取值，经统一 `_ask` 或阶段尾块追加；禁止少数分支仍读当前设置。
- [ ] 同一来源集合建立路线；工程视角可以先解释问题和边界，实现视角可以突出数据流/函数，但不能颠倒真实先修关系或降低评分标准。固定有依赖 fixture 检验“先修约束优先”。
- [ ] 进行中切 lens，当前步骤和后续阶段保持旧值；新建/重新规划才用新值。失败重试与进程重启仍沿原 session，busy/lease/event 语义不变。
- [ ] 检查每个 await 前的 session 释放，沿用现有短事务；不新增跨模型持有的连接。
- [ ] 运行 §6/testmon，审阅，本地提交 `LENS-04: persist guided lens` / `LENS-04: use lens across guided phases`。

## 5. 不要碰

不清 mastery、不自动 restart、不重排旧 steps；不改来源召回、状态机、busy/幂等机制和模型评分真值，不引入知识图重构。

## 6. 测试

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_notebook_guided.py apps/api/mo_api/tests/unit/test_agent_domain_tools.py apps/api/mo_api/tests/integration/test_notebooks_api.py
```

必须验证所有七个阶段、至少两次推进后的快照、重试/重启、restart 后新 lens 与 mastery 保留、旧 session 兼容、依赖不倒置、HTTP/Agent 两入口一致；工具层测试不能只 mock 掉 GuidedService 后断言传参。

## 7. 验收

- [ ] 全阶段有行为证据，state 被重置后快照仍在。
- [ ] 旧路线原样，restart 明确新建且 mastery 不清；连接释放无回归。

## 8. 回滚

回退阶段 prompt 调用但保留新列、session 和 events。不能删路线/掌握度或在业务库自动降级。

## 9. Grok Build 提示词

```text
实施 LENS-04，注意 state 整块重置陷阱，使用独立 session.preference_snapshot。覆盖 HTTP 和 AgentFacade，所有七阶段尾块一致；restart 用新视角且保留 mastery。按 §6 本地验证、testmon、审阅提交，继续 INDEX。
```
