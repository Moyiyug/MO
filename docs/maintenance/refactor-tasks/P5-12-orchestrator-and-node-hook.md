# P5-12 编排器、证据登记与节点挂载（开关默认关闭）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §4、§7.8、R5、R9。前置：P5-11。规模：M（2 个提交）。**P5 后端阶段结束点：本任务完成后在本地跑一次后端全套。**
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
1. `services/papers/run.py` 的 `run_paper_scout(...)`：把 P5-02～P5-11 串起来，带预算、缓存、降级，产出 `PaperScoutResult` 并存库。
2. 登记证据（`EvidenceItem(PAPER)`）。
3. 在 `workflows/nodes/paper_research.py` 的末尾（写完 `paper_supplement` seed 之后、`return` 之前）调用它。`settings.paper_scout` 为 False 时**完全不执行**（不联网、不建客户端）。

## 2. 背景
- 编排写法照 `services/mechanism/run.py` 的 `run_mechanism_explainer` / `_run_one`：指纹缓存（同一任务同一输入不重复跑）、`CallBudget`、`_is_network`、`_repository_session`。
- 仓库列表：`RepoIngestRepository(db.get_engine()).list_by_task(task_id)` 里有 `canonical_source_uri` 和 `plan_version`；源码用 `services/mechanism/source.load_source`。
- 机制结果（给查询词和 P5-13 用）：`storage/mechanism_repository.py` 按 task 取最新。没有机制结果也照常跑（`step_terms=[]`）。
- 嵌入：照 `workflows/nodes/code_understanding.py` 获取本地嵌入器的方式（`rg -n "LocalRepoEmbedder" apps/api/mo_api`）；拿不到就传 `embed=None`。
- 节点里发进度：`publish_node_event(ctx, NODE_ID, NodeStatus.RUNNING, logs=[...])`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `services/papers/run.py` | 新建 |
| `services/papers/evidence.py` | 新建 |
| `workflows/nodes/paper_research.py` | 末尾加 6～10 行调用（try/except 包住，失败只 warning） |
| `tests/unit/test_paper_run.py`、`tests/unit/test_paper_evidence.py` | 新建 |
| `tests/unit/test_paper_research_node*.py`（已有的节点测试，`rg -l "paper_research" apps/api/mo_api/tests`） | 只**新增**一个用例：开关关闭时不调用 `run_paper_scout` |

## 4. 步骤
### 提交 1：编排器 + 证据
```python
async def run_paper_scout(*, task_id: str, plan_version: int | None, repo_urls: list[str], goal: str,
                          gateway, evidence_service, settings=None, http_transport=None,
                          embed=None, this_year: int | None = None) -> PaperScoutResult:
    # 0. settings.paper_scout False → status="skipped", skip_reason="未开启论文调研"（节点层面其实不会走到这里，双保险）
    # 1. 指纹 = sha256(repo_urls 排序 + goal + settings 里 paper_scout_* 的值 + SCHEMA_VERSION)[:16]；已有结果 → 直接返回
    # 2. SourceHttp + SourceRegistry.from_settings → probe_all(settings.paper_scout_probe_timeout_s)
    #    全部不可用 → status="skipped", skip_reason="论文来源暂不可用", source_status=..., 存库后返回
    # 3. 每仓（≤ max_repos）：load_source → extract_repo_citations → QueryContext（step_terms 来自机制结果）
    #    → collect_candidates → score_candidates
    # 4. select_papers
    # 5. 每篇入选论文（去重后 ≤ max_papers_total）：load_paper_text → select_excerpts
    #    → 缓存卡片（paper_key, CARD_VERSION, sha256(excerpts)[:16]）命中则用
    #    → 否则 budget.take() 成功才 extract_card，否则 draft=MODEL_ERROR → build_card
    #    → 非模板卡写缓存
    # 6. record_paper_evidence
    # 7. status：有卡片且所有来源 ok → "ok"；有卡片但有来源不可用或有模板卡 → "partial"；一张卡都没有 → "partial" 且 skip_reason="没有找到达标的论文"
    # 8. 存 paper_scout_results，返回
    # 任何未预期异常 → status="failed"，skip_reason="论文调研内部错误"（不带异常文本），logger.exception；不向外抛
    # finally: http.aclose()
```
- 进度日志（节点会转发）只写计数，如 `"papers: sources ok=3/4, candidates=37, picked=4, cards=4 (cached 1)"`。
- `evidence.py`：
```python
def record_paper_evidence(evidence_service, task_id, result: PaperScoutResult) -> PaperScoutResult:
    # 每张卡每个 verified 字段一条 EvidenceItem：source_type=PAPER，source_uri=card.url，locator=f"card#{field}"（key_numbers 为 card#number-{i}），
    # quote_or_summary=f"{text}\n> {quote}"[:2000]，strength=MEDIUM，material_type 见设计 §7.8
    # 把返回的 evidence id 写回一个 dict：result 增加字段 evidence_index: dict[str, str]（"<paper_key>#<locator>" -> evidence_id）——在 models/paper.py 给 PaperScoutResult 加这个字段，默认 {}
```

### 提交 2：节点挂载
```python
# paper_research.py，return 之前
from ...config import get_settings
if get_settings().paper_scout:
    try:
        from ...services.papers.run import run_paper_scout
        await publish_node_event(ctx, NODE_ID, NodeStatus.RUNNING, logs=["paper scout started"])
        result = await run_paper_scout(task_id=task_id, plan_version=state.get("plan_version"),
            repo_urls=repo_urls, goal=goal, gateway=ctx.model_gateway, evidence_service=ctx.evidence_service)
        await publish_node_event(ctx, NODE_ID, NodeStatus.RUNNING, logs=[f"paper scout {result.status}"])
    except Exception:  # noqa: BLE001
        logger.warning("PAPER_SCOUT_FAILED task=%s", task_id)
```
- `plan_version` 在 state 里的键名以实际为准（看 `code_understanding.py` 怎么取）。
- `evidence_items` 的收集要放在调用之后，这样新证据会进入返回值（把原来的 `evidence_items = [...]` 那几行挪到调用后面，或调用后重新取一次）。

## 5. 不要碰
不改 PaperQA / Tavily 逻辑；不改 `execute_graph.py`；不改 `paper_supplement` seed 的格式。

## 6. 测试
- `test_paper_run.py`（全部用内存假来源注册到一个测试用 registry，或 respx + 夹具；假网关；临时 SQLite）：
  - `test_disabled_returns_skipped_without_http`
  - `test_all_sources_down_skipped_label`（skip_reason == "论文来源暂不可用"）
  - `test_happy_path_hnswlib_fixture`：README 带 bibtex 的假仓库 → 原始论文入选、卡片 extracted、证据数正确
  - `test_call_budget_respected`（max_calls=1，3 篇论文 → 只调 1 次模型，其余模板卡）
  - `test_card_cache_hit_no_model_call`（同一任务跑两次，第二次 0 次模型调用、0 次 HTTP）
  - `test_unexpected_error_failed_status_no_raise`
- `test_paper_evidence.py`：只登记 verified 字段；locator 格式；material_type。
- 节点：`test_paper_scout_not_called_when_disabled`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_run.py apps/api/mo_api/tests/unit/test_paper_evidence.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -k paper_research apps/api/mo_api/tests
# 阶段结束：本地后端全套（约 25 分钟）
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider -n auto
```

## 7. 验收
- [ ] 相关测试通过；后端全套本地通过；开关默认关闭时现有行为完全不变。

## 8. 回滚
撤销两个提交（节点那几行是唯一接入点）。

## 9. Grok Build 提示词
```text
任务 P5-12：按 docs/maintenance/refactor-tasks/P5-12-orchestrator-and-node-hook.md 实现 services/papers/run.py（串起 P5-02~11，预算、缓存、降级，结果存库）、services/papers/evidence.py，并在 paper_research 节点末尾按开关调用。两个提交。完成后本地跑一次后端全套。提交 "P5-12 (n/2): ..."。
```
