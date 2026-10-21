# LENS-09 本地最终回归、独立审阅与交接

> 前置：LENS-01～08。规模 S～M。PRD F-016/F-017/P-008/P-010，R-001～R-004。依据：[索引 Goal 完成条件](LENS-INDEX.md#5-goal-完成条件)。CI 分钟耗尽，所有门禁本地执行。

## 1. 目标

把“已实现”变成有证据的“已验收”：完成最终版本测试、当前文档同步、独立审查和可继续的交接，再标记 Grok Goal 完成。

## 2. 背景

历史模板包含旧通过数、CI 假设和不安全的回滚写法，不能照搬。当前有精确的存量失败，本功能不得扩大失败也不能通过删断言掩盖。

## 3. 涉及文件

仅前序任务的必要修复；`docs/context/{MO_PRD,MO_Tech,MO_Backend,MO_Frontend,MO_Backend_Testing}.md`、`docs/MO_待办清单.md`、`docs/MO_操作指南.md`、`docs/README.md`、本任务包与 08 的 acceptance。只有配置变化才动根 README/.env.example；本设计不要求新增 env。

## 4. 步骤与提交

- [x] 记录当前 git diff/status、实际 migration head、任务/提交列表，确认没有修改用户 `docs/prompt/素材/` 或其他范围外文件。
- [x] 在最终代码版本跑 §6。先定位新增失败，修复后重复受影响测试；只有新变更影响全局才重跑相应广层，避免机械反复全量。
- [x] 独立审查者从创建/保存/接收/恢复/API/UI/最终请求路径复核，核对 07/08 原始本地证据与报告一致；不仅检查复选框。修复必需项，复验。
- [x] 更新当前 context 的真实实现：类型/API/默认/创建事务/三类快照/尾部/检索边界/前端交互/迁移与测试入口；PRD 标为本轮扩展，不能降低既有要求。
- [x] 待办只移除本功能已通过项；全局水平/长度/导师模式、另三项新功能和存量问题继续保留。真实验收失败不得标完成。
- [x] acceptance 写出基线、最终提交、命令、通过/失败/跳过范围、截图摘要、评分、缓存/检索不变量、存量失败、限制和回滚说明。测试数仅用本次输出。
- [x] 最终审查差异中无 .env/key/token/DB/runtime/日志；docs 链接有效。仅本地提交 `LENS-09: document verified notebook lenses`，不自动 push/merge/master。
- [x] 仅当 INDEX 全部完成条件满足且独立证据复核通过，调用 Grok 的 Goal complete；缺权限/服务或核心质量未过则报告真实缺口，Goal 保持未完成。

## 5. 不要碰

不降低测试门禁、不删除存量失败用例、不改 CI 或 dependency lock 规避问题；不改研究参考文档为开发规范；不自动业务 DB downgrade、force push 或 master 合并。

## 6. 最终本地命令

仓库根（已有可选依赖缺失精确 ignore）：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2 --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4 --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider -n auto --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
```

本计划明确要求最终一次完整离线回归；本地资源不足时可减 worker 但记录实际命令。testmon 首次运行可能全量，不能删缓存伪造选择。真实 lens eval 与离线命令分账。

前端在 `apps/web` 依次单独执行：

```powershell
npm.cmd run test:contracts
npm.cmd run test:unit
npm.cmd run lint
npm.cmd run build
```

存量单列：

1. `test_research_worker.py::test_isolated_switch_calls_the_client_and_skips_the_env_swap`；若仍失败，定位与本次 diff 无关的证据，不能只因名字在清单里就豁免新回归。
2. `test_gpt_researcher_adapter.py` 缺 `langchain_classic` 收集失败，上述 ignore 的范围明确披露，不安装依赖。
3. `AgentComposer.tsx:286` effect setState lint error、TaskListView 两 warning；行号可能漂移。若本次触碰相关行为，证明未新增问题或最小修复本次引入部分，不能用 disable 放行。

## 7. 验收

- [x] 最终门禁及独立审查有当前证据，无新增失败。
- [x] 当前规范与功能一致，任务包/待办状态准确，完整交接可被另一人复核。
- [x] Goal 是否完成与证据一致；未 push/merge，用户素材与业务数据保持安全。

## 8. 回滚

保留分支和提交；按需要 revert 本功能提交，不 reset/清工作树。业务数据保留，只有负责人批准后才考虑生产降级；本次只提供副本验证记录。

## 9. Grok Build 提示词

```text
实施 LENS-09，在最终代码运行本地门禁（含本计划要求的一次完整离线回归），已知失败精确列账。独立审查创建/快照/缓存/检索/UI及真实效果证据，修复后复验，更新当前文档并本地提交。INDEX 全部条件满足才标 Goal complete；不推送、不合并、不虚报。
```
