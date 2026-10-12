# P4-04 机制解读：仓库地图（文件图 + PageRank + 签名地图）

> 对应：设计 §3（Aider repo map）、§7.2。前置：P4-03。规模：S（1 个提交）。**不调用模型。**

## 1. 目标
新建 `services/mechanism/repo_map.py`，实现三件事：
- 根据 `SymbolIndex` 构建文件引用图；
- 用个性化 PageRank 给文件排序；
- 生成不超过 token 预算的签名地图文本。

## 2. 背景
Aider 的做法：如果文件 A 引用了文件 B 中定义的名字，就连一条 A→B 的边，然后用 PageRank 排序，最后按预算输出签名（https://aider.chat/docs/repomap.html）。MO 自己实现 PageRank 的幂迭代，**不引入 networkx**。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/mechanism/repo_map.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_repo_map.py` | 新建 |

## 4. 步骤
```python
COMMON_NAMES = frozenset({"size", "get", "set", "init", "begin", "end", "data", "push_back", "resize",
    "append", "len", "print", "assert", "malloc", "free", "memcpy", "min", "max", "str", "int", "float"})

@dataclass
class RepoMap:
    ranks: dict[str, float]            # path -> score，和为 1
    edges: dict[str, dict[str, int]]   # src -> {dst: weight}
    text: str                          # 签名地图
    files_in_map: list[str]

def file_graph(index: SymbolIndex) -> dict[str, dict[str, int]]:
    """Reference.name 命中 by_name（排除 COMMON_NAMES、长度<3 的名字），对每个定义文件 dst != ref.path 加 1。
    一个名字定义在 >8 个文件里时视为噪音跳过。"""

def pagerank(edges, nodes, personalization: dict[str, float] | None = None,
             damping: float = 0.85, iters: int = 20) -> dict[str, float]:
    """标准幂迭代；悬挂节点的质量按 personalization 分配；personalization 缺省为均匀。"""

def estimate_tokens(text: str) -> int:   # len(text) // 4 + 中文字符数 // 2（粗估）

def build_repo_map(index: SymbolIndex, *, boost_paths: Iterable[str] = (), budget_tokens: int = 2000) -> RepoMap:
    """boost_paths 权重 ×10。按分数降序逐文件输出：
         path:
           ⋮ signature   （每文件最多 12 个定义，按 start_line）
       超预算立即停止（不截半行）。"""
```

## 5. 不要碰
只新增文件。

## 6. 测试
- `test_pagerank_sums_to_one_and_hub_wins`：A→C、B→C 时，C 的分数最高，所有分数之和约等于 1。
- `test_personalization_boost`：被 boost 的孤立文件分数会上升。
- `test_common_names_ignored`：只有 `size()` 调用时，图里没有边。
- `test_map_respects_budget`：`budget_tokens=50` 时，`estimate_tokens(text) <= 50`，而且只包含排名靠前的文件。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_repo_map.py
```

## 7. 验收
- [ ] 4 个用例通过。

## 8. 回滚
删除新增的文件。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-04：机制解读的仓库地图。按 docs/maintenance/refactor-tasks/P4-04-repo-map-ranking.md §4 实现 services/mechanism/repo_map.py（自写 PageRank，不引入 networkx），写 §6 的 4 个测试，全绿后提交 "P4-04: mechanism repo map"。
```
