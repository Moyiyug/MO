# P4-15 机制解读：离线端到端回归与前端夹具快照

> 对应：设计 §10，决定 W7（先跑通）。前置：P4-14。规模：S（1 个提交）。**不调用模型，不联网。**

## 1. 目标
1. 后端：对三套夹具仓库（P4-05）各跑一遍完整的 `explain_repo`，模型用"录制回放"的假网关，结果写成金样 JSON。以后改动时，测试会检查调用次数、步骤数、模板比例和定位的正确性。
2. 流程图回归：对每套夹具的“好回答”结果跑 `build_figures`，生成的 SVG 与 `tests/fixtures/mechanism/figures/e2e_<name>.svg` 金样逐字节比较（更新金样需 `MO_UPDATE_FIGURE_SNAPSHOTS=1`）；“坏回答”下 template 步骤在 SVG 中为灰框（`data-status="template"`）。
3. 前端：在 `apps/web/src/test/fixtures/mechanism.ts` 里导出一个两仓库的 `MechanismExplainer` 夹具，P4-14 截图和组件测试都用它。

## 2. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/tests/unit/test_mechanism_regression.py` | 新建 |
| `apps/api/mo_api/tests/fixtures/mechanism/*.json` | 新建：每个夹具一份假网关回放和一份期望摘要 |
| `apps/web/src/test/fixtures/mechanism.ts` | 新建（含 `mechanism_figures`，由后端金样同一输入导出） |
| `apps/api/mo_api/tests/fixtures/mechanism/figures/e2e_*.svg` | 新建：端到端 SVG 金样 |

## 3. 步骤
- 假网关根据 `recipe_id` 和步骤 id 返回预先写好的 JSON。每套夹具要准备两类回放：
  - 一份"好回答"；
  - 一份"坏回答"：其中 1 步写了不存在的标识符，1 步写了编造的数字。
- 期望摘要（不比较整段文本，只比较结构）：
```json
{"paths": ["build", "query"], "min_steps": 3, "max_calls": 4, "template_share_max": 0.34,
 "must_locate": ["hnswlib/hnswalg.h"], "unconfirmed_min": 0}
```
- 断言：
  - "好回答"下 `template_share == 0`；
  - "坏回答"下恰好 2 步是 template，其余步骤不受影响；
  - FAISS_LIKE 至少有 1 步 unconfirmed；
  - LGBM_LIKE 的路径能追到 `src/boosting/gbdt.cpp`；
  - 所有 locations 都能通过 `verify_location`；
  - 每套夹具的 SVG 能被 `ElementTree` 解析，`.mo-fig-step` 数量 = 步骤数（截断到 16），且不含 `mermaid` 字样。

## 4. 测试
```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_regression.py
cd apps/web && npx vitest run src/features/report/mechanism
```

## 5. 验收
- [ ] 3 套夹具 × 2 种回答，共 6 个参数化用例 + 3 个 SVG 金样用例通过；CI 的 backend-fast 和 frontend 都是绿的。

## 6. 回滚
删除新增的文件。

## 7. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-15：机制解读离线回归。读 docs/maintenance/refactor-tasks/P4-15-offline-regression-fixtures.md。
写录制回放假网关、三套夹具的期望摘要与 6 个参数化用例；前端导出两仓夹具快照。不调用模型、不联网。全绿后提交 "P4-15: mechanism offline regression"。
```
