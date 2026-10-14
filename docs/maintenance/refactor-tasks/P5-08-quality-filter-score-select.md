# P5-08 质量关：硬性淘汰、打分、去重、选篇与理由（纯函数）

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.3、§7.4、§7.5、R7。前置：P5-07。规模：M（2 个提交）。
> **这是负责人最在意的一步（"一定要是强相关的，有解释性的，并且论文本身不是很差劲的"）。所有规则都要有测试，常量集中放一处方便调参。不联网，不调模型。**
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
1. `services/papers/quality.py`：硬性淘汰 H1～H8 和打分 S1～S5（公式、权重、门槛完全照设计 §7.3/§7.4）。
2. `services/papers/select.py`：角色分配、每仓选篇、全任务截断、**程序拼的中文入选理由**、`rejected_preview`。

## 2. 背景
- 思路来源：`repo_discovery_structure.is_engineering_repo`（硬规则先淘汰）、`repo_discovery._rerank`（分数退化时回退确定性排序）、`_is_protected_from_rerank_drop`（用户点名的不被删）。
- 嵌入：`adapters/embeddings/local_repo_embedding.py` 的 `LocalRepoEmbedder.embed_documents / embed_query`（离线 MiniLM）。**本模块不直接构造嵌入器**，而是接收一个可选的 `embed: Callable[[list[str]], list[list[float]]] | None`，由编排器（P5-12）注入；测试注入假函数。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `services/papers/quality.py` | 新建 |
| `services/papers/select.py` | 新建 |
| `tests/unit/test_paper_quality.py`、`tests/unit/test_paper_select.py` | 新建 |

## 4. 步骤
### 提交 1：`quality.py`
```python
# ---- 可调常量（集中放在文件顶部，带注释）----
W_REL, W_QUAL, W_EXPL, W_ROLE, W_SRC = 0.40, 0.20, 0.20, 0.10, 0.10
MIN_RELEVANCE = 0.35
PREDATORY_VENUE_PATTERNS = (r"international journal of advanced research in", r"\bijraset\b", r"\bijert\b",
    r"\bijsr\b", r"\bijcrt\b", r"\bjetir\b", r"\bijirt\b", r"\birjet\b")   # 负责人/验收时可扩充
NON_PAPER_TYPES = {"dataset","paratext","erratum","editorial","letter","peer-review","book"}
EXPLAIN_PATTERNS = (r"we show that", r"\bbecause\b", r"\bintuition", r"\binsight", r"we analy[sz]e",
    r"\bablation", r"\bwhy\b", r"trade-?off", r"\btheoretical", r"\bcomplexity\b", r"we prove", r"\bexplain")
SURVEY_PATTERNS = (r"\bsurvey\b", r"\breview\b", r"\boverview\b", r"\btutorial\b")
BENCH_PATTERNS = (r"\bbenchmark", r"empirical (study|evaluation)", r"\bcomparative\b", r"comparison of")
SOURCE_RELIABILITY = {"repo_citation": 1.0, "user_paper": 1.0, "citation_graph": 0.7, "keyword_search": 0.4}
REJECT_REASON_ZH = {"retracted": "已撤稿", "no_abstract_no_title": "缺标题或摘要", "off_topic": "和仓库主题无关",
    "low_quality_venue": "发表渠道质量存疑", "stale_preprint": "多年未正式发表且几乎无人引用",
    "non_paper": "不是研究论文", "too_short": "篇幅过短（摘要/海报）", "duplicate": "与已选论文重复",
    "weak_relevance": "相关性不够强", "low_score": "综合得分不够"}

def hard_reject(c: PaperCandidate, anchors: list[str], *, this_year: int) -> str | None: ...   # 返回原因码；受保护只查 H1/H2
def relevance(c, anchors, repo_text_vec: list[float] | None, cand_vec: list[float] | None) -> tuple[float, dict]: ...
def quality(c, *, this_year: int) -> float: ...
def explanatory(c, role: str) -> float: ...
def classify_role(c, method_names: list[str]) -> str: ...      # original/survey/benchmark/related，规则见设计 §7.4 S4
def score_candidates(cands, anchors, method_names, *, embed=None, repo_text: str, this_year: int,
                     min_score: float) -> list[PaperCandidate]:
    # 对每个候选：hard_reject → 若通过算 S1..S5 写进 c.signals 和 c.score；
    # 非受保护且 S1 < MIN_RELEVANCE → rejected="weak_relevance"；score < min_score → "low_score"
    # embed 为 None 或抛错 → 只用词法相关性（signals["emb"] 记为 -1）
```
- 去重 H8：在打分前用 `same_paper` 再过一遍；预印本与正式版合并时保留正式版 venue/年份，保留 arXiv 号，候选 `origin` 取更可靠的。
- 年均引用：`cited_by_count / max(1, this_year - year + 1)`；year 为 None 当作 this_year。
- **`this_year` 作为参数传入**，测试固定为 2026，不要在函数里取当前时间。

### 提交 2：`select.py`
```python
ROLE_ZH = {"original": "原始论文", "survey": "综述", "benchmark": "基准评测", "related": "相关工作"}

def build_reason(c: PaperCandidate, role: str, anchors_hit: list[str]) -> str:
    # "{角色}：{来源}；{相关性}；{质量}"，≤200 字。例：
    # "原始论文：仓库 README.md 第 12 行直接引用；标题含 HNSW；IEEE TPAMI 2018，年均被引 310 次"
    # 来源：repo_citation→"仓库 {path} 第 {line} 行直接引用"；citation_graph→"引用了仓库原始论文"/"被仓库原始论文引用"；keyword_search→"关键词搜索「{q}」命中"
    # 相关性：标题命中→"标题含 {词}"；否则"摘要提到 {前 3 个词}"
    # 质量：venue_type 预印本→"arXiv 预印本"；年均被引四舍五入为整数；有 influential≥10 时加 "，高影响引用 {n} 次"
def select_papers(scored_by_repo: dict[str, list[PaperCandidate]], *, per_repo: int, total: int
                 ) -> tuple[list[PaperPick], list[dict]]:
    # 每仓：original ≤1 → survey ≤1 → benchmark ≤1 → related 按分补满 per_repo；受保护的 original 必选
    # 同一 paper_key 跨仓只计 1 个"做卡片名额"，但每仓各出一条 PaperPick
    # 全局按 score 截到 total（受保护的优先保留）
    # 返回 (picks, rejected_preview)：rejected_preview = 被淘汰的前 10 个 {"title","reason_code","reason_zh"}，按 S1 从高到低（"差一点入选"的放前面）
    # 凑不到 3 篇不降门槛
```

## 5. 不要碰
不改 P5-07 的收集逻辑；常量只放在 `quality.py` 顶部。

## 6. 测试（候选全部手工构造 `PaperRecord`，`this_year=2026`，假 embed 返回固定向量）
`quality`：
- H1～H8 各一个用例：`test_reject_retracted`、`test_reject_missing_abstract`、`test_reject_off_topic`、`test_reject_predatory_venue`、`test_reject_stale_preprint`（2021 预印本、引用 2 → 淘汰；2025 预印本 → 不淘汰）、`test_reject_non_paper_type`、`test_reject_duplicate_preprint_merged_into_journal`、`test_protected_only_h1_h2`（仓库引用的 2019 预印本 0 引用也保留）。
- `test_relevance_title_hit_beats_abstract`、`test_relevance_without_embedding`、`test_weak_relevance_rejected`。
- `test_quality_citations_normalized_by_age`（2016 年 3000 引用 vs 2024 年 300 引用，后者年均更高）。
- `test_explanatory_patterns`、`test_classify_role_survey_benchmark_original`。
- `test_score_formula_exact`：一个手算用例，断言 `score` 到小数点后 3 位。

`select`：
- `test_roles_order_and_caps`、`test_shared_paper_counted_once`、`test_protected_original_always_kept`、`test_no_threshold_lowering_when_few`、`test_reason_text_examples`（三种来源各一条，断言完整字符串）、`test_rejected_preview_sorted_by_relevance`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_quality.py apps/api/mo_api/tests/unit/test_paper_select.py
```

## 7. 验收
- [ ] 测试通过；改任何权重/门槛只需动 `quality.py` 顶部常量。

## 8. 回滚
撤销两个提交。

## 9. Grok Build 提示词
```text
任务 P5-08：按 docs/maintenance/refactor-tasks/P5-08-quality-filter-score-select.md 实现 services/papers/quality.py（H1-H8 硬淘汰、S1-S5 打分，常量放顶部）和 select.py（角色、选篇、中文理由、rejected_preview），两个提交。纯函数，this_year 作参数，测试断言精确数值和理由字符串。提交 "P5-08 (n/2): ..."。
```
