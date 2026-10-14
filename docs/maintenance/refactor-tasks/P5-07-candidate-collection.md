# P5-07 收集候选：种子解析、引用图 1 跳、关键词兜底

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.2、R6。前置：P5-06。规模：M（2 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
新建 `services/papers/collect.py`，按"仓库引用 → 引用图 → 关键词"三层收集 `PaperCandidate`，并新建 `services/papers/queries.py` 由程序生成搜索词（可选 1 次模型补漏）。**本任务不打分、不淘汰**（P5-08 做）。

## 2. 背景
- 可参考的现有逻辑：`workflows/nodes/repo_discovery_brief.py` 的 `sanitize_fill_in_query`（去掉限定词）和一次 JSON 调用产出 `fill_in_queries` 的做法；`adapters/paper_research/benchmark_search.py` 的 `method_names_from_repos`。
- 来源调用一律通过 `SourceRegistry.first(...)` / 遍历 `available()`，单来源失败不影响整体（P5-02）。
- 合并用 `merge_records` / `same_paper`（P5-04）；缓存用 `PaperRepository`（P5-05）：**先查缓存，命中就不联网。**

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `services/papers/queries.py` | 新建 |
| `services/papers/collect.py` | 新建 |
| `adapters/model_gateway/recipes.py` | 加 recipe `paper.query_fill`（FAST、thinking OFF、json_mode、max_tokens=512），写法照 `mechanism.summarize` |
| `prompts/papers/query_fill.md` | 新建（照 `prompts/mechanism/` 的加载方式） |
| `tests/unit/test_paper_queries.py`、`tests/unit/test_paper_collect.py` | 新建 |

## 4. 步骤
### 提交 1：查询生成（`queries.py`）
```python
@dataclass
class QueryContext:
    repo_url: str
    repo_name: str                 # URL 尾段
    readme_title: str | None       # README 第一个 "# " 标题，去掉 official implementation of / pytorch implementation of / code for 等前缀
    goal: str
    step_terms: list[str]          # 来自 P4：机制步骤标题 + 符号拆词（驼峰/下划线拆开，小写，长度≥4，去停用词），最多 8 个
    other_repo_name: str | None

def split_identifier(name: str) -> list[str]: ...          # "searchBaseLayer" -> ["search","base","layer"]；"add_point" -> ["add","point"]
def anchor_terms(ctx: QueryContext) -> list[str]: ...      # 给 P5-08 用：repo_name、readme_title 里的方法词、step_terms、goal 英文词；小写去重
def build_queries(ctx: QueryContext, max_queries: int = 6) -> list[str]:
    # 顺序：'"<方法名>"'、'<方法名> survey'、'<方法名> benchmark'、（有对手）'<A> <B> comparison'、'<step_terms 前 3 个拼接>'
    # 方法名 = readme_title 的核心词（≤5 个词）或 repo_name
async def fill_queries(gateway, ctx, budget: CallBudget) -> list[str]:
    # 预算不足或 settings 关闭时返回 []；严格 JSON {"queries":[str,str,str]}；每条用 sanitize_fill_in_query 清洗、≤80 字符；失败返回 []
```
- `CallBudget`：复用 `services/mechanism/run.py` 的同名类（如果它不方便 import，就在 `services/papers/budget.py` 写一个同样接口的，**不要改 P4 文件**）。

### 提交 2：收集（`collect.py`）
```python
async def resolve_citation(reg, repo_cache, cit: RepoCitation) -> PaperRecord | None:
    # 有 ids：缓存 → 各可用来源 get_by_ids，结果 merge；只有 title：available 来源 search(title, 3)，取 same_paper 标题匹配的那篇
async def collect_candidates(reg, repo_cache, *, repo_url, citations, query_ctx, settings,
                             gateway=None, budget=None) -> list[PaperCandidate]:
    # 1) 仓库引用 → origin="repo_citation", protected=True, origin_detail=f"{path}#L{line}"
    # 2) 对 protected 且 resolved 的前 3 个种子：references + citations（limit=settings.paper_scout_citation_fanout）
    #    → origin="citation_graph", origin_detail="cites <seed key>" / "cited by <seed key>"
    # 3) 若 1)+2) 里"粗筛通过"的少于 3 个：keyword 层 → build_queries + fill_queries；每条 query 对 available 来源 search(limit=10)
    #    → origin="keyword_search", origin_detail=f"query: {q}"
    # 粗筛（只用于决定要不要走第 3 层）：标题或摘要命中任一 anchor_terms
    # 全部候选按 same_paper 合并（protected/origin 取可靠度更高的那个：repo_citation > citation_graph > keyword_search）
    # 每个 resolve 出的 record 都 upsert 进缓存（不含全文）
```
- 捕获 `SourceBudgetExceeded`：停止收集，返回已有候选，并在返回值旁带一个标记（返回 `tuple[list[PaperCandidate], list[str]]`，第二项是诊断码，如 `"REQUEST_BUDGET_EXCEEDED"`）。

## 5. 不要碰
不改 `repo_discovery*.py`（只 import `sanitize_fill_in_query`）。不改 P4 文件。

## 6. 测试（假来源：实现 `PaperSource` 的内存类，不用 HTTP；假网关照 `tests/unit/test_mechanism_llm.py` 里的 `complete_recipe_structured` 写法）
- 查询：`test_split_identifier`、`test_readme_title_prefix_stripped`、`test_build_queries_order_and_cap`、`test_fill_queries_sanitized_and_budgeted`（预算为 0 时不调网关）、`test_fill_queries_bad_json_returns_empty`。
- 收集：`test_cache_hit_skips_sources`、`test_title_only_citation_resolved_by_search`、`test_citation_graph_origin_detail`、`test_keyword_layer_skipped_when_enough`、`test_keyword_layer_used_when_few`、`test_merge_keeps_most_reliable_origin`、`test_unavailable_source_skipped`、`test_request_budget_exceeded_returns_partial`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_queries.py apps/api/mo_api/tests/unit/test_paper_collect.py
```

## 7. 验收
- [ ] 测试通过；收集过程中模型最多调用 1 次。

## 8. 回滚
撤销两个提交。

## 9. Grok Build 提示词
```text
任务 P5-07：按 docs/maintenance/refactor-tasks/P5-07-candidate-collection.md 实现 services/papers/queries.py（程序生成查询 + 最多 1 次模型补漏）和 services/papers/collect.py（仓库引用→引用图 1 跳→关键词兜底，先查缓存），两个提交，测试用内存假来源和假网关。不打分不淘汰。提交 "P5-07 (n/2): ..."。
```
