# P5-16 离线回归：三个仓库的端到端金样与前端夹具

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §12。前置：P5-15。规模：S（1～2 个提交）。**P5 开发阶段结束点：本任务完成后本地跑后端 + 前端全套。**
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
用手写的来源响应夹具，离线端到端跑 `run_paper_scout` 三个场景，把结果存成金样 JSON，同时给前端用；保证以后调参或重构时，选篇结果和理由变化能一眼看出来。

## 2. 背景
- 照 P4-15：`tests/unit/test_mechanism_regression.py` 和 `fixtures_mechanism.py` 的结构；金样更新开关照它的写法（如环境变量 `UPDATE_GOLDEN=1`）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `tests/fixtures/papers/scenarios/{hnswlib,faiss_vs_hnswlib,offline}/` | 新建：每个场景一个假仓库 README（+ 可选 CITATION.cff/bib）、各来源的响应 JSON/XML、全文 HTML 片段、假网关的卡片回复 |
| `tests/unit/test_paper_regression.py` | 新建 |
| `tests/fixtures/papers/golden/*.json` | 生成 |
| `apps/web/src/features/report/papers/fixtures.ts` | 改为从金样导入（或复制金样内容），并更新 P5-15 的测试 |

## 4. 场景
1. **hnswlib**：README 里 bibtex 引用 arXiv 1603.09320；引用图里有一篇 ANN 综述、一篇 ann-benchmarks 论文（1807.05614）、一篇掠夺性期刊论文、一篇撤稿论文、一篇无关论文（如图像分类）。期望：原始 + 综述 + 基准入选，后三篇分别以 `low_quality_venue`、`retracted`、`off_topic` 进 `rejected_preview`。
2. **faiss vs hnswlib**：两个仓库共享 ann-benchmarks 论文 → 只做 1 张卡、2 条 pick；FAISS 的 README 引用 1702.08734。
3. **offline**：所有来源 probe 失败 → `status="skipped"`、`skip_reason="论文来源暂不可用"`，报告 markdown 只有一行。
- 每个场景同时断言：模型调用次数 ≤ `paper_scout_max_calls`；HTTP 请求数 ≤ `paper_scout_max_requests`；所有 `verified=True` 的 quote 都在夹具全文里。

## 5. 不要碰
不为了让金样通过去改 P5-08 的常量；金样变化必须在提交信息里说明原因。

## 6. 测试命令
```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_regression.py
# 阶段结束：全套
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider -n auto
cd apps/web && npm run test:contracts && npm run test:unit && npm run lint && npm run build
```

## 7. 验收
- [ ] 三个场景通过；后端、前端全套本地通过。

## 8. 回滚
删除夹具和测试。

## 9. Grok Build 提示词
```text
任务 P5-16：按 docs/maintenance/refactor-tasks/P5-16-offline-regression-fixtures.md 做三个离线端到端场景（hnswlib、faiss vs hnswlib、全部来源不可用）和金样，前端夹具改用金样。完成后本地跑后端和前端全套。提交 "P5-16: offline paper scout regression"。
```
