# P5-14 报告集成："论文怎么说"一章（快照字段 + markdown 渲染）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §8、§7.8、R3。前置：P5-13。规模：M（2 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
1. 生成报告快照时，把该任务最新的 `PaperScoutResult` 放进 `ReportSnapshot.papers`（照 P4 `_mechanism_for_snapshot` 的方式）。
2. 新建 `services/paper_render.py` 的 `render_papers_markdown(result, safe)`，在 `reader_report_renderer.py` 里插到第 3 章"研究现状"之后、P4 机制章之前（导出和纯文本视图用；页面由前端 P5-15 渲染）。

## 2. 背景
- `services/reader_report_pipeline.py`：`_mechanism_for_snapshot`（约 872 行）、`_stored_mechanism`（单章重生成时沿用旧快照）、在约 3756 行 `self._mechanism = ...`，约 2335 行把 `mechanism=` 传给快照。照这几处加 `papers`。
- `services/reader_report_renderer.py`：约 475 行 `if key == "research_landscape" and mechanism is not None: mechanism_markdown = render_mechanism_markdown(...)`，约 543 行插入 markdown。论文章插在 mechanism_markdown **之前**。
- `safe` 参数的含义照 `mechanism_render.render_mechanism_markdown`（转义用户可控文本）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `services/reader_report_pipeline.py` | 加 `_papers_for_snapshot` / `_stored_papers` 并传给快照 |
| `services/paper_render.py` | 新建 |
| `services/reader_report_renderer.py` | 加 `papers` 参数并插入 |
| `tests/unit/test_paper_report.py` | 新建 |

## 4. 步骤
### 提交 1：快照
```python
def _papers_for_snapshot(self, task_id):
    if self.target_section is not None: return self._stored_papers(task_id)
    if not get_settings().paper_scout: return None
    return PaperRepository(engine).latest_result(task_id, self.context.plan_version)   # status=="skipped" 且 skip_reason=="未开启论文调研" → None
```
### 提交 2：渲染（全部由程序拼句子，不调模型）
章节 markdown（标题级别与机制章一致）：
```text
### 论文怎么说
本次找到 N 篇达标论文（原始论文 x 篇、综述 y 篇、基准评测 z 篇）。[若有来源不可用] 论文来源暂不可用：Semantic Scholar。[若 N<3] 只找到 N 篇达标论文，没有为了凑数放宽标准。

#### [原始论文] Efficient and robust approximate nearest neighbor search using HNSW graphs（2018，IEEE TPAMI）
- 为什么选它：{pick.reason}
- 解决什么问题：{problem.text}
- 方法：{method.text}
- 为什么这样设计：{rationale.text}
- 实验条件：{setup.text}
- 局限：{limitations.text}

| 指标 | 数值 | 条件 |
|---|---|---|
| recall@10 | 0.95 | SIFT1M, M=16 |

> 原文："{rationale.quote}"（{rationale.section}）

#### 论文和代码对得上的地方
- hnswlib · 第 3 步「逐层贪心搜索」 ← 论文：“...quote...”

<details><summary>没选的论文和原因（10）</summary>
- 标题 — 原因
</details>
```
- 未核对（`verified=False`）字段：显示 "（未核对，未写入正文）"，不显示其 text。
- 模板卡：在标题后加"（只提取到摘要原文）"。
- `fulltext_kind == "abstract_only"`：加"（只读到摘要）"。
- `status == "skipped"`：整章只有一行 "论文来源暂不可用，本次未做论文调研。"；开关关闭 → 不渲染。
- 每个字段行末追加证据角标，格式照现有渲染器的证据引用写法（`rg -n "evidence" services/mechanism_render.py`），id 来自 `result.evidence_index`。

## 5. 不要碰
不新增 canonical 章；不改 slot 流程和账本。

## 6. 测试
- `test_snapshot_includes_papers_when_enabled`、`test_snapshot_none_when_disabled`、`test_single_section_regen_keeps_previous_papers`。
- `test_render_full_card`（断言关键行）、`test_render_unverified_hidden`、`test_render_skipped_one_line`、`test_render_order_before_mechanism`、`test_render_escapes_when_safe`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_report.py apps/api/mo_api/tests/unit/test_mechanism_report.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -k "reader_report_renderer or report_v3" apps/api/mo_api/tests
```

## 7. 验收
- [ ] 测试通过；开关关闭时，现有报告快照和 markdown 与改动前逐字一致（加一个对比测试）。

## 8. 回滚
撤销两个提交。

## 9. Grok Build 提示词
```text
任务 P5-14：按 docs/maintenance/refactor-tasks/P5-14-report-integration.md 把 PaperScoutResult 放进 ReportSnapshot.papers（照 P4 _mechanism_for_snapshot），新建 services/paper_render.py 渲染"论文怎么说"，插在机制章之前。句子全由程序拼。两个提交。提交 "P5-14 (n/2): ..."。
```
