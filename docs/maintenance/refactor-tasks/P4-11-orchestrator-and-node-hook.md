# P4-11 机制解读：编排器与 code_understanding 挂载（开关、离线跳过、计费）

> 对应：设计 §4、§6、§10。前置：P4-10。规模：M（2 个提交：1 编排器，2 挂载）。
> **开关默认关闭，所以合入后现有行为不变。**测试用假网关，不发起真实调用。

## 1. 目标
1. 新建 `services/mechanism/run.py`，提供 `run_mechanism_explainer(...)`。它串起 P4-02 到 P4-10 的各步，执行硬性调用上限，任何异常都不向外抛。
2. 在 `workflows/nodes/code_understanding.py` 的 v2 分支末尾调用它。开关关闭时直接返回，不读快照。

## 2. 背景
- 挂载点：`_v2_code_understanding(...)` 写完 `code_insights` 和证据之后、`return` 之前（用 `rg -n "async def _v2_code_understanding" -A160 ...` 定位到 return）。手里已有 `ctx`、`vector_store`、`task_id`、`goal`、`urls`。
- **为什么不新建图节点**：新建节点要同步改 `node_contract`、`plan_builder` 的步骤、`demo fixtures`、前端工作流图和恢复契约测试，改动面太大（设计 §2）。
- `ctx.plan_version`：plan 版本。没有时用 `vector_store.plan_version`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/mechanism/run.py` | 新建 |
| `apps/api/mo_api/workflows/nodes/code_understanding.py` | v2 分支末尾加 6～10 行调用；不改其他逻辑 |
| `apps/api/mo_api/tests/unit/test_mechanism_run.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_settings_consumption.py` | 删除 P4-01 加入的 11 条 `mechanism_*` 豁免（这时 run.py 已经读取了这些字段） |

## 4. 步骤

### 提交 1：编排器
```python
@dataclass
class CallBudget:
    max_calls: int
    used: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)
    def take(self) -> bool: ...          # used < max_calls 时 +1 返回 True

async def explain_repo(*, task_id, plan_version, url, topic, gateway, store, evidence_service, settings) -> RepoMechanism:
    """1 src=load_source → None: RepoMechanism(status="skipped", skip_reason="snapshot_missing")
       2 index=build_symbol_index(src, paths=[p for p in src.files if is_trace_candidate(p) or p.endswith('.swig')...])
       3 repo_map=build_repo_map(index, boost_paths=README 提到的文件, budget_tokens=settings.mechanism_signature_map_tokens)
       4 phases=choose_phases(topic, readme, settings.mechanism_max_paths)
       5 kind=detect_binding(src)；每个 phase：entry=pick_entry(...) or vector 兜底；无 → path 级 uncovered(binding_unresolved)
       6 plan=trace_path(...)（共享 TraceBudget）→ merge_small_steps → build_edges；间接调用补 indirect_candidates
       7 若 budget.take(): result=explain_path(...)；否则 result=None（全部模板，coverage.capped=True）
       8 path, failed = assemble_path(...)；failed 非空且 budget.take() → 修复轮（仅 failed 步骤，所有路径合并成 1 次）→ 再 assemble
       9 若有 confirmed 步骤且 budget.take(): summarize → validate_summary
      10 record_evidence → doc_evidence → status=ok（全部模板或有路径缺失 → partial）
       任一步抛异常：logger.exception("MECHANISM_FAILED ...")；返回 status="failed", skip_reason=type(exc).__name__。"""

async def run_mechanism_explainer(*, task_id, plan_version, urls, topic, ctx, store) -> list[RepoMechanism]:
    """settings.mechanism_explainer 为 False → 返回 []（不读快照）。
       urls[:mechanism_max_repos] 逐个 explain_repo（串行）；每仓独立 CallBudget(mechanism_max_calls)。
       计算 input_fingerprint 后 MechanismRepository.save；已存在同指纹 → 直接 latest() 返回，不再调用模型（重试不重复花钱）。
       日志一行：MECHANISM_DONE task=.. repo=.. status=.. calls=.. tokens=.. template_share=..（不打印源码与提示词）。"""
```
- 离线：模型网关报网络错误时，这一步按 `result=None` 处理（全部用模板），不重试。向量检索失败时同样跳过。
- 计费：`coverage.llm_calls`、`coverage.cost_tokens` 写进记录；P4-12 在报告的成本行里汇总。
- 进度：节点的 `publish_node_event` 日志里追加一行 `"mechanism: <repo> <status>"`，不新增事件类型。

### 提交 2：挂载
在 `_v2_code_understanding` 的 return 之前加入：
```python
    from ...services.mechanism.run import run_mechanism_explainer
    try:
        await run_mechanism_explainer(task_id=task_id, plan_version=getattr(vector_store, "plan_version", None) or ctx.plan_version,
                                      urls=urls, topic=goal, ctx=ctx, store=vector_store)
    except Exception:  # noqa: BLE001 —— 机制解读永不拖垮节点
        logger.exception("MECHANISM_HOOK_FAILED task=%s", task_id)
```
（如果 `code_understanding.py` 里没有 `logger`，按文件现有的写法补上 `logger = logging.getLogger(__name__)`。）`blocked_reason` 不为空时不调用。

## 5. 不要碰
- 不改 `execute_graph.py`、`node_contract.py`、`plan_builder.py`、`state.py`。
- 不改 `code_understanding` 的现有提示词、证据写法和返回值。

## 6. 测试（假网关 + 夹具 + 用 monkeypatch 替换 `load_source` / `MechanismRepository`）
- `test_switch_off_does_nothing`：`load_source` 没有被调用，网关也没有被调用。
- `test_hnsw_like_end_to_end_calls_bounded`：模型调用不超过 `2 路径 + 1 修复 + 1 总结 = 4` 次，结果 `status=="ok"`，至少有一步 confirmed，且每一步都有 locations。
- `test_cap_zero_all_template_no_calls`：`mechanism_max_calls=0` 时没有任何调用，全部是 template，`coverage.capped` 为 True。
- `test_network_error_degrades_to_template`
- `test_same_fingerprint_reuses_record_no_calls`
- `test_exception_returns_failed_not_raise`
- `test_hook_failure_does_not_break_node`：让 `run_mechanism_explainer` 抛异常，`code_understanding` 仍然正常返回。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_run.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests -k "code_understanding"
```

## 7. 验收
- [ ] 7 个用例通过；现有的 `code_understanding` 测试全绿；开关关闭时行为完全不变。

## 8. 回滚
删除挂载的那几行即可，编排器文件可以保留。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-11：机制解读编排器与挂载。读 docs/maintenance/refactor-tasks/P4-11-orchestrator-and-node-hook.md。
第 1 步：services/mechanism/run.py（硬调用上限、指纹复用、异常不外抛）及前 6 个测试，提交 "P4-11 (1): ..."。
第 2 步：在 code_understanding 的 v2 分支 return 前挂载（try/except 包住），加 hook 测试，删除 test_settings_consumption.py 中 P4-01 加的 mechanism_* 豁免，跑现有 code_understanding 测试，提交 "P4-11 (2): ..."。
开关默认关闭；不改 execute_graph/node_contract/plan_builder；不发起真实模型调用。
```
