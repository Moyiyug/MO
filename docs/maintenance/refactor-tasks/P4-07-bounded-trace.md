# P4-07 机制解读：有界调用追踪与步骤计划（TracePlan）

> 对应：设计 §7.5、§6（上限）。前置：P4-06。规模：M（2 个提交：1 BFS 与上限，2 步骤合并与间接调用）。**不调用模型。**

## 1. 目标
新建 `services/mechanism/trace.py`。它从入口出发，经过绑定桥进入原生实现，做有界的广度优先搜索（BFS），最后产出 `TracePlan`：一组按顺序排列的步骤草稿（含代码位置、代码摘录、被调函数、候选参数），再加上一份未覆盖清单。

## 2. 背景
上限都来自 P4-01 的配置。BFS 的思路参考 Agentless 的分层定位（https://arxiv.org/abs/2407.01489），但每一层由程序决定读什么，不交给模型。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/mechanism/trace.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_trace.py` | 新建 |

## 4. 步骤
```python
NOISE_CALLS = frozenset({"assert", "printf", "fprintf", "throw", "malloc", "free", "memcpy", "memset",
    "lock", "unlock", "lock_guard", "unique_lock", "emplace_back", "push_back", "size", "resize", "reserve",
    "len", "isinstance", "print", "logging", "warn", "LOG", "CHECK", "Log", "FAISS_THROW_IF_NOT", "FAISS_THROW_MSG"})

@dataclass
class StepDraft:
    step_id: str                 # f"{repo_slug}:{phase}:{order}"
    order: int
    phase: Phase
    qualname: str
    locations: list[CodeLocation]
    excerpt: str                 # P4-02 excerpt()，≤ snippet_chars
    callees: list[str]           # 已解析进计划的下游 qualname
    params_candidates: list[str] # 函数形参名 + 成员名(this->x_ / self.x) + bridge.py_args
    status: Literal["confirmed", "unconfirmed"]
    candidates: list[str]        # 间接调用时的候选 qualname（≤3），否则空
    loop: bool                   # 该步骤在调用方的 for/while 循环体内被调用

@dataclass
class TracePlan:
    repo_slug: str
    phase: Phase
    entry: CodeLocation
    steps: list[StepDraft]
    edges: list[MechanismEdge]
    uncovered: list[UncoveredItem]
    files_read: set[str]
    functions_traced: int

@dataclass(frozen=True)
class TraceCaps:
    max_files: int; max_functions: int; max_depth: int; max_steps: int; snippet_chars: int

def resolve_call(ref: Reference, caller: Definition, index: SymbolIndex, ranks: dict[str, float]) -> list[Definition]:
    """同文件 → 同目录 → 全局按 ranks 降序；排除 NOISE_CALLS、非 is_trace_candidate、caller 自身；最多 3 个。"""

def trace_path(entry: EntryPoint, src, index, repo_map, binding_kind, caps: TraceCaps, *,
               repo_slug: str, budget: "TraceBudget") -> TracePlan:
    """1) 入口 Definition 作为第 1 步（Python 层）。
       2) bridge() 有结果 → 绑定层/原生候选依次入队（候选>1 → 该步 unconfirmed，candidates 填满）。
       3) BFS：deque[(definition, depth)]；每出队一个：files_read 加入，functions_traced+1；
          对 index.calls_from(def.qualname) 中的每个 Reference 调 resolve_call，取首个加入队列（depth+1）。
       4) 任一上限触发：剩余队列与未展开的调用写 uncovered（reason=cap_files/cap_functions），停止。
          depth 超限的调用写 uncovered(reason=side_branch, hint=该调用位置)。
       TraceBudget 跨两条路径共享（同一仓库 max_files/max_functions 是总数）。"""

def merge_small_steps(steps: list[StepDraft], max_steps: int) -> list[StepDraft]:
    """≤15 行且无 loop 的步骤并入前一步（locations 追加，excerpt 拼接仍受 snippet_chars 限制）；
    仍超 max_steps 时把末尾多余步骤转为 uncovered(side_branch)。重新编号 order 与 step_id。"""

def build_edges(steps: list[StepDraft]) -> list[MechanismEdge]:
    """相邻 order → kind="next"；loop=True 的步骤额外加一条指回其调用方步骤的 kind="loop" 边。"""

async def indirect_candidates(store, src, index, name: str, cls: str | None) -> list[Definition]:
    """虚函数/工厂：index.by_name[name] 中所有覆盖 ∪ P4-05.vector_candidates(f"{cls or ''} {name}")，去重，≤3。"""
```

提交 1：`resolve_call`、`trace_path`（不处理间接调用），以及 `TraceBudget` 的上限逻辑。
提交 2：`merge_small_steps`、`build_edges`、`indirect_candidates`；`loop` 的判定方式见下：
- C++：调用节点的祖先节点中有 `for_statement`、`while_statement` 或 `for_range_loop`。
- Python：调用节点的祖先节点中有 `ast.For` 或 `ast.While`。
- 判定结果在 P4-03 的 `Reference` 上加一个字段 `in_loop: bool` 来保存，默认 False。这是 P4-03 本文件之外唯一允许的改动，相应的 P4-03 测试也要补上。

## 5. 不要碰
不调用模型；不改 entries、bridge 的对外签名。

## 6. 测试（复用夹具）
- `test_hnsw_build_trace_reaches_native`：步骤依次为 `add_items` → `addItems`/`addPoint` → `getRandomLevel`/`searchBaseLayer`，而且至少有一步落在 `hnswlib/hnswalg.h`。
- `test_caps_produce_uncovered`：设 `max_functions=2`，结果里应出现 `uncovered` 且 reason 为 `cap_functions`。
- `test_faiss_virtual_add_unconfirmed`：`add` 那一步 `status=="unconfirmed"`，并带有 2 个候选。
- `test_lgbm_train_trace_ctypes`：依次为 `Booster.update` → `LGBM_BoosterUpdateOneIter` → `GBDT::TrainOneIter`。
- `test_merge_small_steps_and_renumber`
- `test_loop_edge_created`
- `test_shared_budget_across_paths`：两条路径合计读到的文件数不超过 `max_files`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_trace.py apps/api/mo_api/tests/unit/test_mechanism_symbols.py
```

## 7. 验收
- [ ] 7 个用例通过；P4-03 的测试仍然全绿。

## 8. 回滚
删除新增的文件，撤回 `Reference.in_loop`。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-07：有界调用追踪。读 docs/maintenance/refactor-tasks/P4-07-bounded-trace.md。
第 1 步：实现 resolve_call、trace_path 与共享预算（不含间接调用）及前 3 个测试，提交 "P4-07 (1): ..."。
第 2 步：给 P4-03 的 Reference 加 in_loop 字段（补测试），实现 merge_small_steps、build_edges、indirect_candidates 及其余测试，提交 "P4-07 (2): ..."。不调用模型。
```
