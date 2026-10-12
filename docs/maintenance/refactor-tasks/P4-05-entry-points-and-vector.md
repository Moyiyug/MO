# P4-05 机制解读：选路径与定位入口（规则 + 向量检索）

> 对应：设计 §7.3、决定 W8/W9。前置：P4-04。规模：M（2 个提交：1 规则，2 向量）。**不调用模型。**

## 1. 目标
新建 `services/mechanism/entries.py`：
1. 根据主题和 README 选出 1～2 条核心路径（`Phase`）；
2. 为每条路径找到一个公开的 Python 入口（`Definition`），找不到时退而求其次，记为未覆盖；
3. 提供"按机制术语查向量库"的辅助函数，供 P4-07 和 P4-10 复用。

## 2. 背景
- 向量检索：`TaskVectorStore.query_repo(source_uri, text, n)`（`storage/vector_store.py`），是 async 方法，失败时抛 `RepoVectorError`。返回 `RepoHit`，用 P4-02 的 `hit_to_location` 换算成行号。
- 取向量库：`ctx.vector_store_factory(task_id)`。`code_understanding` 节点里已经有一份实例，P4-11 会把它传进来。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/mechanism/entries.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_entries.py` | 新建 |

## 4. 步骤

```python
PHASE_VERBS: dict[Phase, tuple[str, ...]] = {
    "build": ("add_items", "add_with_ids", "add", "build", "index", "insert", "addPoint"),
    "query": ("knn_query", "search", "query", "range_search", "searchKnn"),
    "train": ("train", "fit", "update", "TrainOneIter"),
    "predict": ("predict", "inference", "transform", "Predict"),
}
TOPIC_PHASES = (
    (("检索", "索引", "近邻", "ann", "向量", "embedding", "hnsw", "faiss", "annoy"), ("build", "query")),
    (("训练", "boost", "gbdt", "模型", "分类", "回归", "xgboost", "lightgbm"), ("train", "predict")),
)
PHASE_TITLES = {"build": "建索引", "query": "查询", "train": "训练", "predict": "预测"}

@dataclass(frozen=True)
class EntryPoint:
    phase: Phase
    definition: Definition          # Python 层（或纯 C++ 仓库的公开函数）
    reason: Literal["override", "public_api", "readme_example", "vector", "fallback_rank"]

def choose_phases(topic: str, readme: str, max_paths: int) -> list[Phase]:
    """先按 TOPIC_PHASES 关键词（小写包含）；都不中时取 README 代码块里最早出现的两个 PHASE_VERBS 所属 phase；
    仍无则 ["build","query"][:max_paths]。"""

def public_api(src: RepoSource, index: SymbolIndex) -> set[str]:
    """返回公开名集合：__init__.py 里 import/`__all__` 的名字及其类的方法；绑定层 .def("name"；
    README/docs 代码块里的 `\.(\w+)\(` 调用名。"""

def pick_entry(phase: Phase, src, index, repo_map, *, overrides: dict[str, str] | None) -> EntryPoint | None:
    """顺序：overrides["phase"]="path::qualname" → PHASE_VERBS 与 public_api 的交集（按 PHASE_VERBS 顺序，
    同名多个取 repo_map.ranks 最高且优先 .py）→ README 示例名 → None。"""

async def vector_candidates(store, source_uri: str, src: RepoSource, index: SymbolIndex,
                            text: str, n: int = 8) -> list[Definition]:
    """query_repo → hit_to_location → index.enclosing_def；去重；RepoVectorError 时返回 []。
    只返回 is_trace_candidate 的定义。"""
```

提交 1：实现 `choose_phases`、`public_api`、`pick_entry`（不涉及向量）。
提交 2：实现 `vector_candidates`，并在 `pick_entry` 里加一个可选参数 `vector_hits: list[Definition] | None`。规则路径全部没有命中时，从 `vector_hits` 中取 `repo_map` 排名最高的那个，`reason="vector"`。

## 5. 不要碰
不改 `vector_store.py`，也不改 `code_understanding.py`（接线是 P4-11 的事）。

## 6. 测试（用夹具仓库：用字典模拟文件，模拟 hnswlib 的结构）
夹具 `tests/unit/fixtures_mechanism.py`（本任务新建，P4-06、P4-07、P4-15 复用），里面放三套迷你仓库，每套 5～8 个文件，**手写，不复制真实源码**：
- `HNSW_LIKE`：`python_bindings/bindings.cpp`（含 `.def("add_items", &Index<float>::addItems)`、`.def("knn_query", &Index<float>::knnQuery)`），`hnswlib/hnswalg.h`（含 `addPoint`、`searchKnn`、`searchBaseLayer`、`getRandomLevel`），以及 README 中的示例代码 `p.add_items(data)`。
- `FAISS_LIKE`：`faiss/python/swigfaiss.swig`（`%include "faiss/Index.h"`），`faiss/Index.h`（`virtual void add(...)=0; virtual void search(...)=0;`），`faiss/IndexFlat.cpp`、`faiss/IndexIVF.cpp`（各自的 `add`、`search` 实现），以及 `faiss/index_factory.cpp`。
- `LGBM_LIKE`：`python-package/lightgbm/basic.py`（`_LIB.LGBM_BoosterUpdateOneIter(...)`、`class Booster: def update(self)`），`src/c_api.cpp`（`int LGBM_BoosterUpdateOneIter(...) { booster->TrainOneIter(); }`），`src/boosting/gbdt.cpp`（`bool GBDT::TrainOneIter() {...}`）。

用例：
- `test_choose_phases_by_topic`：主题"hnswlib 对比 Annoy"得到 build+query；"LightGBM 对比 XGBoost"得到 train+predict；主题判断不出来时退回 README。
- `test_public_api_includes_binding_defs`
- `test_pick_entry_hnsw_like`：build 选中 `add_items`，query 选中 `knn_query`。
- `test_pick_entry_override`
- `test_vector_candidates_maps_hits`：用一个假 store，`query_repo` 返回夹具里的窗口文本。
- `test_vector_candidates_error_returns_empty`

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_entries.py
```

## 7. 验收
- [ ] 6 个用例通过；夹具文件可以被后续任务复用。

## 8. 回滚
删除新增的文件。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-05：机制解读的路径选择与入口定位。读 docs/maintenance/refactor-tasks/P4-05-entry-points-and-vector.md。
第 1 步：新建 tests/unit/fixtures_mechanism.py（三套手写迷你仓库）与 services/mechanism/entries.py 的规则部分及测试，提交 "P4-05 (1): ..."。
第 2 步：实现 vector_candidates 与 pick_entry 的向量兜底及测试（假 store，不连真实 Chroma），提交 "P4-05 (2): ..."。不调用模型。
```
