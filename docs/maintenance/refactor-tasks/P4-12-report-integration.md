# P4-12 机制解读：报告集成（快照字段、两仓对齐、markdown 导出；流程图见 P4-12A、账本规则）

> 对应：设计 §8。前置：P4-11。规模：M（3 个提交：1 快照与对齐，2 渲染，3 流水线接入）。**不调用模型。**

## 1. 目标
1. `ReportSnapshot.mechanism: MechanismExplainer | None = None`（只新增字段）。
2. `services/mechanism/align.py`：`align_phases(repos) -> list[PhaseAlignment]`。
3. `services/mechanism_render.py`：`render_mechanism_markdown(...)`。章节放在第 3 章之后。**本任务不画流程图**：在章节引言之后、各仓库小节之前，按 phase 顺序逐个调用一个 `figure_md: Callable[[Phase], str] | None = None` 钩子，P4-12A 用它插入 SVG 图和图注。mermaid 生成函数 `_mermaid_for_path` 照写但只在 `settings.mechanism_export_mermaid=True` 时调用（P4-12A 加开关，本任务先按 False 处理）。
4. `_generate_slot` 读取已落库的机制解读，写进快照和 markdown。

## 2. 背景
- 快照模型：`models/report_v3.py` 中的 `class ReportSnapshot`。
- 渲染：`services/reader_report_renderer.py` 按章节循环拼接 markdown，对比表也是在这里插入的（`rg -n "render_comparison_markdown" apps/api/mo_api/services/reader_report_renderer.py`）。
- slot 流程：`services/reader_report_pipeline.py::_generate_slot`，快照在末尾组装（`rg -n "ReportSnapshot\(" apps/api/mo_api/services/reader_report_pipeline.py`）。
- 前端类型生成：如果 `npm run test:contracts` 会对比后端 schema，就要同步 `apps/web/src/types/reportV3.ts`。本任务先只加后端，类型留到 P4-13，但要确认 contracts 测试不会因此变红（必要时把类型提前到这里加上）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/models/report_v3.py` | `ReportSnapshot` 加 `mechanism` 字段 |
| `apps/api/mo_api/services/mechanism/align.py` | 新建 |
| `apps/api/mo_api/services/mechanism_render.py` | 新建 |
| `apps/api/mo_api/services/reader_report_renderer.py` | 在第 3 章之后插入渲染结果（新增一个可选参数，默认 None） |
| `apps/api/mo_api/services/reader_report_pipeline.py` | `_generate_slot`：加载机制解读，传给渲染器和快照 |
| `apps/api/mo_api/tests/unit/test_mechanism_report.py` | 新建 |

## 4. 步骤

### 提交 1：快照字段 + 对齐
```python
def align_phases(repos: list[RepoMechanism]) -> list[PhaseAlignment]:
    """对两个仓库都有的 phase：按 step 的 order 归一化位置（order/len）做贪心配对——
    对左侧每步，在右侧找归一化位置差 ≤0.25 且未配对的最近者；剩余各自配 None。
    只有一个仓库时：每步 (step_id, None)。note: 两仓 binding_kind 不同 → "实现语言/绑定方式不同，步骤粒度可能不一致"。"""
```

### 提交 2：渲染
```python
def render_mechanism_markdown(m: MechanismExplainer, *, safe: Callable[[str], str]) -> str | None:
    """无 repos 或全部 skipped/failed → None。结构：
    ## 它内部怎么运作
    > 由程序沿代码追踪核心路径，每一步都标出代码位置。标“未确认”的步骤是按名称推断的。
    {figure_md(phase) for phase in phases}   ← P4-12A 插入图片 + 图注（两仓同一阶段一张）；钩子为 None 时不插
    ### <repo_name>：<one_line>
    #### <path.title>
    | 步骤 | 做什么 | 为什么这样设计 | 代码位置 |
    （status=unconfirmed 的标题后加“（未确认）”；template 的 why 列为“—”）
    **关键参数**：- `M`：含义；调大…；调小…
    **突破点** / **常见误区**（❌ … → ✅ …）
    <details><summary>未覆盖（n 项）</summary> - what（原因中文）：path:Ls </details>
    """
```
- （仅兜底用）`_mermaid_for_path` 的节点文本要转义：去掉 `"[]{}<>|`，长度不超过 20 字。节点 id 用 `s{order}`，每个仓库、每条路径各自独立编号。
- 原因码的中文对照：`cap_files` 为"超出文件上限"，`cap_functions` 为"超出函数上限"，`side_branch` 为"旁支，暂不展开"，`parse_failed` 为"解析失败"，`binding_unresolved` 为"未能从 Python 追到实现"。
- 渲染器：在 `key == "research_landscape"` 那一章的 `section_parts` 拼好之后，**单独**生成一段 markdown，插进总 markdown 里。**不新增 `ReportSectionV3`，也不改 `CANONICAL_SECTION_KEYS`。**

### 提交 3：流水线接入
在 `_generate_slot` 里，大纲生成之后、写快照之前：
```python
    mechanism = None
    if settings.mechanism_explainer:
        from ..storage.mechanism_repository import MechanismRepository
        from .mechanism.align import align_phases
        repos = MechanismRepository(db.get_engine()).list_for_task(task_id, self._plan_version_for_mechanism())
        repos = [r for r in repos if r.status in {"ok", "partial"}]
        if repos:
            mechanism = MechanismExplainer(repos=repos[:2], alignments=align_phases(repos[:2]), generated_at=utc_now_iso())
```
- `_plan_version_for_mechanism()` 复用流水线里现有的 plan_version 来源，用 `rg -n "plan_version" services/reader_report_pipeline.py | head` 找到后照用；找不到就传 None，`list_for_task` 会取最新版本。
- `ReportSnapshot(..., mechanism=mechanism)`，并把它传给渲染器。
- 账本：机制步骤**不**进入 `_slot_stance`，也不计入支持率和缺口率，因为它们不在 slot 的句子里。所以账本不用改，只在 `provenance` 里追加 `mechanism_calls`（调用次数总和），用于成本展示。
- 单章重生成（`target_section`）时，沿用上一版快照的 `mechanism`，不重新读取。

## 5. 不要碰
- `CANONICAL_SECTION_KEYS`、大纲、slot 计划、立场检查、发布档位。
- 不调用 `run_mechanism_explainer`（报告阶段只读）。

## 6. 测试
- `test_align_pairs_by_relative_position`
- `test_align_single_repo`
- `test_render_none_when_all_skipped`
- `test_render_contains_locations`：输出包含 `hnswlib/hnswalg.h:L` 和"（未确认）"，且**不含** ```mermaid（默认）。
- `test_render_calls_figure_hook`：传入假钩子，返回文本按 phase 顺序出现在引言之后、第一个仓库小节之前。
- `test_mermaid_labels_escaped`（直接测 `_mermaid_for_path`）
- `test_snapshot_old_payload_still_loads`：没有 mechanism 字段的旧 JSON 也能 `model_validate`。
- `test_slot_pipeline_includes_mechanism_when_enabled`：在 `tests/unit/test_slot_pipeline.py` 现有的假网关夹具上，把开关打开，并 monkeypatch `MechanismRepository.list_for_task` 返回夹具结果。断言 `snapshot.mechanism` 不为空，markdown 里"它内部怎么运作"出现在第 3 章和第 4 章标题之间，而且**报告的模型调用次数和不开开关时相同**。
- `test_slot_pipeline_unchanged_when_disabled`

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_report.py apps/api/mo_api/tests/unit/test_slot_pipeline.py apps/api/mo_api/tests/unit/test_slot_report.py
cd apps/web && npm run test:contracts
```

## 7. 验收
- [ ] 9 个用例通过；现有 slot 测试全绿；contracts 测试通过。

## 8. 回滚
撤回 3 个提交即可。快照字段是可选的，旧数据不受影响。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-12：机制解读接入报告。读 docs/maintenance/refactor-tasks/P4-12-report-integration.md。
第 1 步：ReportSnapshot.mechanism 字段 + services/mechanism/align.py + 测试，提交 "P4-12 (1): ..."。
第 2 步：services/mechanism_render.py（figure_md 钩子；mermaid 仅兜底函数）+ 渲染器在第 3 章后插入 + 测试，提交 "P4-12 (2): ..."。
第 3 步：_generate_slot 读取已落库结果写入快照（只读，不调用模型），加 slot 流水线测试，跑 contracts，提交 "P4-12 (3): ..."。
不改 CANONICAL_SECTION_KEYS、大纲、立场检查与发布档位。
```
