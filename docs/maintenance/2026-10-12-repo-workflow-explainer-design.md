# 仓库工作流与机制解读（Mechanism Explainer）设计

> 日期：2026-10-12。性质：设计文档。**这份文档只写设计，还没有实现。**它不授权任何付费调用。
> 来源：负责人与凯撒在 2026-10-12 的讨论（t101u–t108u）。
> 任务拆分：[refactor-tasks/P4-MASTER-PROMPT.md](refactor-tasks/P4-MASTER-PROMPT.md)，以及 P4-01～P4-16。
> 基线：`master`。动手前先用 `rg` 按函数名重新定位，文中的行号会漂移。

## 0. 一句话

由程序先给仓库画一张"地图"，再沿着 1～2 条核心路径（比如"建索引"和"查询"），把代码一步步找出来。模型只负责用白话解释这些已经找到的代码，每一步都必须带上真实存在的文件名和行号。报告里新增一章"它内部怎么运作"，用流程图加卡片的形式，让两个仓库在同一个步骤上并排对比。

## 1. 已确认的决定（负责人，2026-10-12）

| 编号 | 决定 |
|---|---|
| W1 | **目的。**讲清"流程 + 原理"，以及少量突破性的优点。科研和工程两类读者用的是同一套做题思路，不分开写。 |
| W2 | **范围。**先只做核心路径。旁支（持久化、多线程、GPU、平台兼容）一律标"未覆盖"，并给出入口位置。 |
| W3 | **大仓库。**按业界做法设上限（§6）。超出上限的部分标"未覆盖"。具体数值负责人还可以再调。 |
| W4 | **跨语言。**按"Python 接口 → 绑定层 → C++/C 实现"的顺序往下追。认不出来的标"未确认"。 |
| W5 | **报告位置。**单独成一章。内容按模块拆成流程图、步骤卡、参数卡、突破点、误区，前端负责渲染。 |
| W6 | **前端。**允许新增前端组件和依赖。现在 `mermaid` 只显示占位块。**流程图（2026-10-12 负责人决定）：做成论文插图式静态 SVG，不用 `@xyflow/react` 的可拖动画布**（不适合论文式报告，也没法导出打印）。见 §9.1。 |
| W7 | **验收。**用 hnswlib、FAISS、LightGBM 三个仓库先跑通，最终由负责人判定。 |
| W8 | **复用向量化。**现有的 Chroma 仓库索引用来定位入口、补间接调用、检索每一步的证据。 |
| W9 | **由程序决定读什么。**模型不能自由翻代码，只解释程序已经选好的代码片段（MO 的老原则）。 |

## 2. 现有架构里和本功能相关的部分（2026-10-12 核对）

| 能力 | 位置 | 本功能怎么用 |
|---|---|---|
| 仓库下载 | `adapters/repo_ingest/gitingest_adapter.py`，`GitingestAdapter.ingest` 返回 `RepoDigest`（见 `models/repo.py:8`）：`tree` 字符串，加上 `content: dict[path, 全文]`。只排除 `.git`、二进制、图片等，**源码全文都在**。 | 直接作为解析输入。 |
| 快照 | `storage/repo_snapshot_store.py` 里的 `RepoSnapshotStore(chroma_index_dir).load(task_id, snapshot_ref)`。`RepoIngestRecordTable.snapshot_ref` 记录引用。用法见 `workflows/nodes/repo_ingest.py:138-145`。 | 用 `(task_id, snapshot_ref)` 拿到完整源码，并据此计算行号。 |
| 切块 | `storage/repo_chunking.py`：`chunker-v1`，按 **1500 字符窗口、重叠 200** 切。`locator` 是文件路径，**没有行号**。 | 命中的块再回到快照里查找，换算成行号区间（P4-02）。 |
| 向量库 | `storage/vector_store.py` 的 `TaskVectorStore`，每个任务一个 Chroma 集合（v2 是每仓一个候选集合）。`query_repo(source_uri, text, n)` 返回 `RepoHit(document, locator, source_uri, distance)`。 | 入口定位、间接调用候选、每一步的证据检索（P4-06）。 |
| 嵌入模型 | `adapters/embeddings/local_repo_embedding.py`：本地 ONNX MiniLM，不联网。 | 不变。 |
| 代码理解节点 | `workflows/nodes/code_understanding.py`（v2）。它用 `goal` 查 5 个命中，一次 `code.understanding` 调用，只产出 `modules` 和 `execution_path` 一句话，存进 `code_insights` 和证据。 | **挂载点**：节点末尾调用新的 `run_mechanism_explainer`（P4-11）。不新增图节点，避免改动 `node_contract`、`plan_builder`、`demo fixtures` 和前端工作流图。 |
| 证据 | `models/evidence.py` 的 `EvidenceItem(source_type, source_uri, locator, quote_or_summary, strength)`。`EvidenceService.add` 按 `task_id + source_uri + locator` 去重。`SourceType.REPO_FILE` 已存在。 | 每个步骤、每段代码各记一条证据，`locator = "path#L10-L42"`。 |
| 证据账本 | `services/evidence_ledger.py`，表 `report_ledger_claims/links`（迁移 0002）。 | 机制论断的放行规则见 P4-12：不走付费立场检查，代码位置核对通过就挂 `rule:code-location` 支持链接。 |
| 模型网关 | `adapters/model_gateway/gateway.py`：`complete_recipe_structured(recipe_id, messages, tool_name, schema)`，走 DeepSeek strict tool。被拒时回退到 `json_object`，返回 `StructuredReply(text, finish_reason, mode)`。schema 由 `structured.strict_schema_problems` 自检（所有字段必填、`additionalProperties: false`、不能有 min/max）。宽松解析用 `services/lenient_json.py`（基于 json_repair）。 | 每条路径 1 次调用，外加 1 次总结调用（P4-08）。 |
| recipe | `adapters/model_gateway/recipes.py` 的 `_recipe(id, role, thinking, json_mode, max_tokens)`。 | 新增 `mechanism.explain_path` 和 `mechanism.summarize`。 |
| 报告流程 | `services/reader_report_pipeline.py` 的 `_generate_slot`（P1-27，默认 `REPORT_FLOW=slot`）。固定 8 章 `CANONICAL_SECTION_KEYS`（`models/report_v3.py:22`）。 | **不新增 canonical 章。**机制解读作为快照上的独立字段，渲染在第 3 章"研究现状"之后（理由见 §8）。 |
| 快照 | `ReportSnapshot`（`models/report_v3.py:133`），章节 `ReportSectionV3.comparison_table` 是"结构化数据挂在快照上，由前端渲染"的先例。 | 新增 `ReportSnapshot.mechanism: MechanismExplainer | None`。 |
| 渲染 | `services/reader_report_renderer.py`：拼 markdown，对比表由 `method_comparison_render.render_comparison_markdown` 插入。 | 新增 `mechanism_render.render_mechanism_markdown`；流程图由后端生成确定性 SVG，导出时以 data URI 图片 + 图注嵌入（P4-12A）。mermaid 只作可选兜底，默认关闭。 |
| 前端 | `apps/web`：React 19、Tailwind 4、`@xyflow/react` 12（工作流图已经在用：`features/workflow/buildGraph.ts`、`StepNode.tsx`）、`mermaid`（已安装，`SafeMarkdown.tsx:93` 只渲染成占位）。报告页面是 `features/report/components/ReportArticle.tsx`，类型在 `types/reportV3.ts`。 | 流程图：后端算布局并出 SVG；前端用纯 React `<svg>` 按同一份布局 JSON 渲染并加点击展开。不用 `@xyflow/react`，工作流页面不受影响。 |
| 迁移 | Alembic，`storage/alembic/versions/0001～0003`。 | 新增 `0004_mechanism_explainers`。 |
| CI | `.github/workflows/ci.yml`：hygiene、backend-fast（`not slow and not live_model`）、backend-full、frontend（contracts、unit、lint、build）。 | 所有新测试都离线，不加 `live_model` 标记。 |

结论：现在的"代码理解"只有一句话概括，原因是它只喂给模型 5 个按 `goal` 检索到的 800 字片段。缺的是程序侧的"地图、入口、调用链"，这正是本功能要补的部分。

## 3. 业界做法与取舍

| 做法 | 要点 | MO 采用 |
|---|---|---|
| Aider repo map（https://aider.chat/docs/repomap.html） | 用 tree-sitter 抽出定义和引用，构成文件图，按 PageRank 排序，再压缩成 token 预算内的签名地图。 | 采用。P4-03 负责抽取，P4-04 负责排序和生成签名地图。 |
| Agentless（https://arxiv.org/abs/2407.01489） | 分层定位：目录 → 文件 → 函数，每一层都有固定预算。 | 采用这个思路，但入口由规则和向量决定，不交给模型挑（P4-05）。 |
| DeepWiki（https://cognition.com/blog/deepwiki） | 先定目录再逐页写；大仓库允许人工指定页面。 | 采用"先计划再写"。人工指定入口作为配置项 `MECHANISM_ENTRY_OVERRIDES`。 |
| CodeWiki（https://arxiv.org/abs/2510.24428）、RepoAgent（https://arxiv.org/abs/2402.16667） | 沿依赖自底向上总结。 | 只部分采用：一条路径内，叶子步骤先由程序写好事实，模型一次解释整条路径。不做全仓自底向上，太贵。 |
| Sourcegraph/Cody、Cursor | 结构检索（符号）和向量检索并用。 | 采用（W8）。 |

不采用的做法：

- **让模型用工具自由翻代码。**这种做法容易空转几十轮，花费也不可控（W9）。
- **用 clangd 或编译数据库做精确 C++ 解析。**需要先编译，太重。改用"tree-sitter 候选 + 模型判断"，判断不了的标"未确认"。
- **用 `tree-sitter-language-pack`。**实测 1.22.0 版本会在运行时往 `~/.cache` 下载语法文件，国内网络和离线环境都不稳。**改用自带二进制的单语言包**：`tree-sitter==0.26.0`、`tree-sitter-python==0.25.0`、`tree-sitter-cpp==0.23.4`、`tree-sitter-c==0.24.2`。这几个版本已在 Python 3.13 上实测可离线解析。

## 4. 总体流程

```
code_understanding 节点（已有逻辑之后）
  └─ run_mechanism_explainer(task_id, urls)       [开关关闭或无快照 → 跳过，记录 skipped]
       对每个仓库（最多 2 个）：
       1. load_source(snapshot)                    P4-02  纯函数：源码全文 + 行号工具
       2. build_symbol_index(source)               P4-03  tree-sitter：定义、引用、调用（无 LLM）
       3. rank + signature_map(≤2000 token)        P4-04  PageRank（无 LLM）
       4. pick_entries(paths)                      P4-05  规则（README/__init__/示例） + 向量 + 预设
       5. bridge(python → binding → native)        P4-06  pybind11 / SWIG / ctypes C-API
       6. trace(entry, caps)                       P4-07  有界 BFS 加候选；虚函数/工厂 → 未确认
       7. LLM：每条路径 1 次 explain_path          P4-08  strict JSON
       8. validate + fallback                      P4-09  标识符和行号必须存在；失败 → 模板步骤
       9. LLM：每仓 1 次 summarize                 P4-08  参数卡、突破点、误区（只能引用已验证步骤）
      10. persist + evidence                       P4-10  表 mechanism_explainers；EvidenceItem(REPO_FILE)
报告生成（slot 流程）
  └─ load_mechanism(task_id, plan_version) → align_phases(两个仓库) → ReportSnapshot.mechanism   P4-12
     renderer：第 3 章后插入"它内部怎么运作"的 markdown                                         P4-12
     figure：layout_figure → render_svg → ReportSnapshot.mechanism_figures；导出嵌 SVG 图 + 图注   P4-12A
前端：MechanismChapter（论文插图式 SVG 流程图、点击在图下展开步骤卡、参数卡、未覆盖清单）      P4-13/P4-14
```

## 5. 数据结构（`models/mechanism.py`，P4-01）

所有模型都用 Pydantic，`schema_version = "mechanism-v1"`。

```text
CodeLocation   { path: str, start_line: int>=1, end_line: int>=start_line, symbol: str|None, language: "python"|"cpp"|"c"|"other" }
Phase          Literal["build","query","train","predict","persist","other"]   # 两个仓库对齐用
StepStatus     Literal["confirmed","unconfirmed","template"]
  confirmed   = 代码位置和标识符都核对通过，模型解释也通过校验
  unconfirmed = 候选来自虚函数、工厂或向量猜测，程序判断不了（报告里显示"未确认"）
  template    = 模型输出没通过校验，退回程序生成的事实句
MechanismStep {
  step_id: str            # "<repo_slug>:<path_id>:<n>"，由程序生成
  order: int
  phase: Phase
  title: str              # ≤24 字，例如"随机决定新点的层数"
  what: str               # 做什么（白话，≤120 字）
  inputs: list[str]       # 输入，每项 ≤40 字
  outputs: list[str]      # 输出
  why: str                # 为什么这样设计（≤160 字，可用类比）
  params: list[str]       # 相关参数名，必须是代码里出现过的标识符，例如 "M", "ef_construction"
  locations: list[CodeLocation]   # 至少 1 个
  evidence_ids: list[str]         # P4-10 回填
  status: StepStatus
  note: str|None          # 例如"由 SWIG 生成，按同名方法对应"
}
MechanismEdge { source: step_id, target: step_id, kind: "call"|"next"|"loop"|"branch", label: str|None }
MechanismPath {
  path_id: str            # "build" | "query" | "train" | "predict"
  phase: Phase
  title: str              # "建索引：add_items 之后发生了什么"
  entry: CodeLocation     # 用户直接调用的 Python API
  steps: list[MechanismStep]   # ≤ MAX_STEPS_PER_PATH
  edges: list[MechanismEdge]
  analogy: str|None       # 整条路径一句类比，例如"多层高速路网"
  uncovered: list[UncoveredItem]
}
ParamCard   { name, meaning, effect_up: str, effect_down: str, typical: str|None, locations: list[CodeLocation], status }
#   effect_up/down 写"调大会怎样/调小会怎样"。typical 只能来自代码默认值或文档，否则为 null。
Highlight   { title, explanation, step_ids: list[str], evidence_ids }      # 突破性优点，必须指向已验证的步骤
Misconception { wrong: str, right: str, step_ids: list[str] }
UncoveredItem { what: str, reason: Literal["cap_files","cap_functions","side_branch","parse_failed","binding_unresolved"], hint: CodeLocation|None }
RepoMechanism {
  source_uri, repo_name, commit_or_snapshot_ref,
  languages: list[str], binding_kind: Literal["pybind11","swig","ctypes","cython","pure_python","unknown"],
  signature_map: str      # 程序生成的地图文本（≤2000 token），用于调试和导出附录
  paths: list[MechanismPath], params: list[ParamCard], highlights: list[Highlight], misconceptions: list[Misconception],
  coverage: { files_read: int, functions_traced: int, llm_calls: int, cost_tokens: {prompt:int, completion:int}, capped: bool },
  status: Literal["ok","partial","skipped","failed"], skip_reason: str|None
}
PhaseAlignment { phase: Phase, step_pairs: list[tuple[step_id|None, step_id|None]], note: str|None }  # 并排对比
MechanismExplainer { schema_version, repos: list[RepoMechanism] (≤2), alignments: list[PhaseAlignment], generated_at }
```

**写给模型的 strict schema**（P4-08）是上面结构的"子集"。模型只填 `title/what/inputs/outputs/why/params/analogy`，以及 `step_id` 的回声。`locations`、`edges`、`status`、`evidence_ids` 全部由程序负责，**模型不能写也不能改**。

## 6. 上限（`config.py`，P4-01）

| 设置 | 默认 | 说明 |
|---|---|---|
| `MECHANISM_EXPLAINER` | `false` | 总开关。关闭时不读快照、不调用模型，报告里也没有这一章。验收通过后再讨论是否默认打开。 |
| `MECHANISM_MAX_REPOS` | 2 | 每份报告最多解读 2 个仓库（对比报告就是两个）。 |
| `MECHANISM_MAX_PATHS` | 2 | 每个仓库的核心路径数。 |
| `MECHANISM_MAX_FILES` | 18 | 每个仓库精读的文件上限（W3：15～20）。 |
| `MECHANISM_MAX_FUNCTIONS` | 10 | 每个仓库追踪的函数上限（W3：8～12）。 |
| `MECHANISM_MAX_STEPS_PER_PATH` | 8 | 每条路径最多 8 步，超出部分合并或标"未覆盖"。 |
| `MECHANISM_TRACE_DEPTH` | 4 | 调用深度上限。 |
| `MECHANISM_MAX_CALLS` | 6 | 每个仓库的模型调用硬上限：2 次路径 + 1 次总结 + 最多 3 次修复。两个仓库合计 ≤12 次，符合 W3 的 8～12。 |
| `MECHANISM_SIGNATURE_MAP_TOKENS` | 2000 | 签名地图预算，按 4 字符约等于 1 token 估算。 |
| `MECHANISM_SNIPPET_CHARS` | 2400 | 每一步给模型的代码片段上限。 |
| `MECHANISM_ENTRY_OVERRIDES` | `{}` | JSON，格式 `{"<repo_url>": {"build": "path::symbol", ...}}`。由人工指定入口（参考 DeepWiki 的做法）。 |

成本按每次约 6k 输入、1.5k 输出估算，DeepSeek 每个仓库约 0.03～0.06 元。两个仓库合计 ≤0.12 元。

## 7. 关键算法

### 7.1 符号索引（P4-03）
- Python 用标准库 `ast`（最稳）。C/C++ 用 tree-sitter。
- 每个文件产出：
  - `Definition(name, qualname, kind, path, start_line, end_line, signature)`；
  - `Reference(name, path, line, enclosing_qualname)`。
- C++ 要识别 `function_definition`、类内方法、`template_declaration` 包裹的定义。宏不展开，同名重载都保留成候选。
- 文件过滤：跳过 `tests/`、`test_*`、`benchmarks/`、`examples/`、`third_party/`、`contrib/`、`gpu/`、`cuda/`、`*.cu`、生成文件。过滤结果记录进 `skipped_reasons`。注意："示例"只用来找入口（P4-05），不参与追踪。
- 单个文件超过 400KB，或解析错误节点比例超过 30%，记为 `parse_failed`。

### 7.2 排序与签名地图（P4-04）
- 文件图：文件 A 引用了文件 B 定义的名字，就连一条 A→B 的边，权重为引用次数（Aider 的做法）。PageRank 自己实现幂迭代（20 次，阻尼 0.85），**不引入 networkx**。
- 个性化向量：入口文件、README 提到的名字所在文件，权重 ×10。
- 签名地图：按排名逐个文件输出 `path:` 和缩进的签名行，直到用完预算。

### 7.3 入口定位（P4-05）
按优先级取第一个命中：
1. `MECHANISM_ENTRY_OVERRIDES`。
2. **预设动词表**：`build` 对应 `add, add_items, add_with_ids, train, fit, build, index`；`query` 对应 `search, knn_query, query, range_search`；`train` 对应 `train, fit, update`；`predict` 对应 `predict, inference, transform`。在**公开 Python API** 中匹配。公开 API 指 `__init__.py` 导出的类和方法、绑定层 `.def("name", ...)`、README/文档代码块中出现的 `obj.name(` 调用。
3. 向量检索：`query_repo(url, "<phase 关键词> <README 中的机制术语>", n=8)`。命中的块经 P4-02 换算到定义，再取 PageRank 最高的那个。
4. 都没有命中，这条路径就记为 `uncovered(reason="binding_unresolved")`。

路径选择：
- 先看主题。主题含"检索/索引/ANN/向量"等词时选 `build+query`，含"训练/boosting/模型"时选 `train+predict`。
- 主题判断不出来时，取 README 代码块里最先出现的两个动词。

### 7.4 跨语言桥（P4-06）
| 类型 | 识别 | 对应规则 | 例子 |
|---|---|---|---|
| pybind11 | `PYBIND11_MODULE`、`.def("py", &Cls::cpp` | 正则取 `("py_name", &Qual::cpp_name)` | hnswlib：`python_bindings/bindings.cpp` 中 `add_items` → `Index::addItems` → `HierarchicalNSW::addPoint`（`hnswlib/hnswalg.h`） |
| SWIG | `*.swig`/`*.i` 中的 `%module`、`%include` | Python 方法和 C++ 同名，在被 `%include` 的头文件里找同名方法 | FAISS：`faiss/python/swigfaiss.swig`，Python 的 `index.add` 对应 `Index*::add`。实际类由工厂决定，因此对 `IndexFlat/IndexIVF/IndexHNSW` 列出候选并标 `unconfirmed` |
| ctypes C API | `ctypes.cdll`/`_LIB.`、`LIB.LGBM_\w+` | Python 中 `_LIB.X(` 对应 C/C++ 中定义 `X` 的函数 | LightGBM：`python-package/lightgbm/basic.py` 中 `_LIB.LGBM_BoosterUpdateOneIter` → `src/c_api.cpp` → `GBDT::TrainOneIter`（`src/boosting/gbdt.cpp`） |
| cython | `*.pyx` | 先当 Python 解析 | — |
| 纯 Python | 无原生代码 | 直接追踪 | — |

注：上表中的具体文件名是**预期**，以实际快照为准。测试用的是迷你夹具仓库，不依赖真实仓库（P4-15）。

### 7.5 追踪（P4-07）
- 从入口出发做有界 BFS：每个节点取函数体里的调用名，到符号索引中解析。
- 解析规则：
  - 同文件优先，再到同目录，再按 PageRank 排名取最高的那个。
  - 候选超过 1 个时，同时保留前 3 个，标记为 `ambiguous`。
- 过滤：排除日志、断言、内存分配、`std::` 标准库、getter/setter（函数体 ≤3 行且无调用）等噪音调用。
- 间接调用：虚函数、函数指针、工厂（如 `index_factory`）。用"同名方法的所有覆盖 + 向量检索 `query_repo(调用名 + 所在类名)`"作为候选，状态记 `unconfirmed`，由模型在 explain_path 里选一个，**但最终状态仍是 `unconfirmed`**，前端显示"未确认"。
- 合并成步骤：
  - 一个函数通常就是一步。连续的小函数（≤15 行）并入上一步。
  - 主循环体（`for/while` 里的核心调用）单独作为一步，对应边的 `kind` 记 `loop`。
- 上限：文件数、函数数、深度、步数中任一项超出就停止，剩下的写入 `uncovered`。
- 产出 `TracePlan`：每一步包含 `locations`、`code_excerpt`（≤`MECHANISM_SNIPPET_CHARS`，带行号前缀）、`callees`、`params_candidates`。`params_candidates` 取自函数参数名、成员变量名和绑定层的 `py::arg("name")`。

### 7.6 模型输出与校验（P4-08/P4-09）
- 每条路径调用一次 `mechanism.explain_path`。
  - 输入：签名地图的前 800 token、TracePlan（步骤、行号和代码摘录）、主题和读者说明。
  - 输出：每一步填 `title/what/inputs/outputs/why/params`，整条路径再给一个 `analogy`。
- 校验（逐步进行；某一步失败只退回这一步）：
  1. `step_id` 必须属于本次计划，不能多也不能少。少的用模板补上。
  2. `params` 里的每个名字都要出现在这一步的代码摘录或绑定层参数名中。不存在的删掉，全部删光也允许。
  3. 文本里用反引号包起来的标识符必须存在于符号索引中，否则这一步记 `template`。
  4. 数字：除非出现在代码摘录里，否则不能出现阿拉伯数字（防止编造复杂度、性能数字）。`O(log n)` 这类复杂度写法，只有在代码注释或文档里有原文时才允许。
  5. 不能出现绝对化措辞，比如"总是""一定""最快""完全"。复用 `slot_report` 里现有的规则。
  6. 英文残留：除标识符外，连续 3 个以上英文单词视为不合格。
  7. 长度不在 5.1 节规定的范围内也不合格。
- 修复：所有失败步骤合并成 1 次 `mechanism.explain_path` 修复调用，只发失败的步骤和失败原因。这次之后仍失败的退回模板，例如"`HierarchicalNSW::addPoint`（hnswlib/hnswalg.h 第 X–Y 行）在这一步被调用，它接收……"。
- `mechanism.summarize`：每个仓库调用一次。输入是已经验证通过的步骤，输出 `ParamCard[]`、`Highlight[]`、`Misconception[]`、`one_line`。
  - `step_ids` 必须指向状态为 confirmed 的步骤。
  - 参数卡的 `name` 必须出现在 `params_candidates` 里。
  - 不合格的条目直接丢弃，**不做补写**。

### 7.7 证据（P4-10）
- 每个 `CodeLocation` 写一条 `EvidenceItem`：
  - `source_type=REPO_FILE`；
  - `source_uri` 为仓库的规范 URI；
  - `locator="path#L{start}-L{end}"`；
  - `quote_or_summary` 为前 600 字代码；
  - `strength=STRONG`，状态为 `unconfirmed` 时用 `MEDIUM`。
- 步骤的 `evidence_ids` 指向上面这些证据。
- 向量证据：每一步再用 `query_repo(step.title + 符号名)` 取 1 条**文档**命中（`locator` 以 `.md/.rst/.txt` 结尾），作为"文档怎么说"的旁证。只记作证据，不写进正文。

## 8. 报告集成（P4-12）

**为什么不新增第 9 个 canonical 章：**`CANONICAL_SECTION_KEYS` 被大纲、slot 计划、单章重生成、校验、账本、前端导航和测试多处共用，新增一章的改动面太大。参考对比表的做法：数据挂在快照上，由渲染器在固定位置插入，前端用专门的组件渲染。

具体做法：
- `ReportSnapshot.mechanism: MechanismExplainer | None = None`，只新增字段，旧快照不受影响。
- 在 `_generate_slot` 拿到大纲之后：
  1. 调用 `load_mechanism(task_id, plan_version)`，只读，不花钱；
  2. 用 `align_phases` 对齐两个仓库的步骤；
  3. 写入快照。
- markdown 和导出：在第 3 章与第 4 章之间插入一章"它内部怎么运作"，不编号，用 `## 它内部怎么运作`。内容依次为：
  - 每个阶段一张 SVG 流程图（两仓合图，`![图 4-n …](data:image/svg+xml;base64,…)` + 斜体图注），由 P4-12A 生成；
  - 步骤表；
  - 参数卡列表；
  - 突破点；
  - 误区；
  - 未覆盖清单。
- 第 4 章"方法对比"可以引用 Highlight。**本期不做**，只预留接口。
- 账本：机制步骤不进入 slot 的付费立场检查。确定性规则 `rule:code-location` 表示代码位置核对通过，就视为支持。`unconfirmed` 的步骤不计入支持率，也不计入缺口率，避免影响发布档位。
- 开关关闭、没有记录、或 `status=skipped` 时，不渲染这一章。快照中保留 `mechanism.repos[*].skip_reason`，只在调试面板里显示。

## 9. 前端设计（P4-13/P4-14）

视觉方向是"工程图纸"：浅色底，步骤卡用左侧色条区分阶段，代码位置用等宽字体做成小标签。只用 Tailwind 4 现有的设计变量，不引入新的 UI 库。

- **章节头**：标题"它内部怎么运作"，下面一行写"由程序沿代码追踪，每一步都标了代码位置"。右侧放图例：确认（实心）、未确认（虚线框加"未确认"徽标）、模板（灰色）。
- **阶段切换**：Tab 列出 build / query（或 train / predict），每个 Tab 对应一个 `Phase`。
- **并排对比**（两个仓库时）：两栏布局，每栏顶部是仓库名和 `binding_kind` 徽标（例如"pybind11 → C++"）。同一行放 `PhaseAlignment.step_pairs` 里配对的两张步骤卡；一边没有对应步骤时显示一个"—"占位块。屏幕宽度小于 1024px 时改成上下堆叠。
- **流程图**：论文插图式静态 SVG，详见 §9.1。点击某一步，在**图下方**展开这一行的步骤卡（两仓并排），图本身保持干净。
- **步骤卡**，结构如下：
  ```
  ┌▌3  在每一层贪心找最近邻                       [确认]
  │ 做什么：……（白话）
  │ 输入 → 输出：查询向量、入口点 → 本层最近的点
  │ 为什么这样设计：……（可含类比，斜体）
  │ 相关参数：`ef`  `M`                 （点击跳到参数卡）
  │ 代码位置：hnswlib/hnswalg.h:L245-L301 ▸  （展开后显示带行号的代码摘录，最多 40 行）
  └ 证据 [E12]
  ```
- **参数卡**：网格排布，每张卡显示参数名（等宽字体）、含义、"调大 ↑ / 调小 ↓"两行，以及典型值（如有）。
- **突破点**：带 💡 图标的强调卡片，最多 3 张。每张都注明"见第 n 步"。
- **常见误区**：两列卡片，左边"❌ 误解"，右边"✅ 实际"。
- **未覆盖**：折叠面板，列出每一项的原因和入口位置。
- **mermaid**：保留 `SafeMarkdown` 的占位，页面不渲染 mermaid。导出默认也不含 mermaid，只在 `mechanism_export_mermaid=True` 时以 `<details>` 附在图注后作兜底。
- **可访问性**：卡片用语义化的 `<section>/<h4>`，状态不能只靠颜色区分，必须同时有文字徽标。

### 9.1 流程图：论文插图式 SVG（P4-12A / P4-13）

负责人决定（2026-10-12）：工作流页面那种可拖动画布（`@xyflow/react`）太像操作界面，放进论文式报告不合适，也没法导出和打印。改为论文 Figure 风格。

**单一来源**：后端 `layout_figure()` 算出带坐标的 `FigureLayout`，`render_svg()` 把它序列化成确定性 SVG。两者都存进 `ReportSnapshot.mechanism_figures`。导出用 SVG 字符串；页面用 React 按 layout JSON 逐元素画 `<svg>`（不用 `dangerouslySetInnerHTML`），前端不算坐标，所以两边是同一张图。

**版式**
- 每个阶段（建索引 / 查询 / 训练 / 预测）一张图，两仓合在同一张图里：左栏仓库 A、右栏仓库 B，顶部是仓库名。
- 竖向排列，一行一步。两仓时行来自 `PhaseAlignment.step_pairs`，同一步在同一行、等高、顶对齐；一侧没有对应时画虚线占位框“无对应步骤”。
- 左侧行号栏显示 1、2、3…；步骤框内是序号圆点 + 标题（最多 2 行，超出用“…”），不放正文，图保持简洁。
- 箭头：栏内相邻步骤竖直箭头；`loop` 边走框右侧的回环道，虚线，标“循环”；`call` 不单独画。
- 差异高亮（三条确定性规则）：一侧缺步骤 / 两侧确认状态不同 / 两侧实现语言不同。差异行整行浅底色，并在行号旁标“≠”，灰度打印也能分辨。
- 编号与图注：按阶段顺序编号“图 4-1、图 4-2…”，图注在图下方，如“图 4-1　hnswlib 与 Annoy：查询流程”。图例一行画在图内底部。

**布局算法**：固定网格，不引入布局库。常量：字号 13px、行高 18、四周留白 24、行号栏 28、栏宽 260（单栏 360）、栏间距 48、回环道 24、框内边距 12×10、行间距 20、最多 16 行。字宽用确定性估算（CJK 13px、ASCII 字母数字 8px、空格 4px），英文标识符整词不拆。行高 = 本行最多行数 × 18 + 20。

**样式令牌**（内联在 SVG 属性里，页面复用同一组值）：正文/框线 `#1f2933`，次要文字 `#6b7280`，箭头 `#9aa5b1`，框填充 `#ffffff`，差异底色 `#fbf3e0`、差异标记 `#9a6b16`，唯一彩色是序号圆点 `#2f5d8a`；线宽 1.25，虚线 `4 3`；字体 Noto Sans SC / PingFang SC / 微软雅黑。已确认＝实线框，未确认＝虚线框且标题带“（未确认）”，仅定位＝灰框灰字。

**SVG 结构**：`<svg role="img" aria-labelledby>` → `<title>`（图号 + 图注）→ `<desc>`（程序生成的逐步文字描述）→ `<defs>`（箭头 marker）→ 栏标题 → `g.mo-fig-row`（含 `g.mo-fig-step[data-step-id][data-status]` / `g.mo-fig-empty`）→ `g.mo-fig-edges` → `g.mo-fig-legend`。属性按字母序、坐标为整数、无随机 id，同输入字节级相同。

**交互（仅页面）**：每一步可点击、可 Tab 聚焦、Enter/Space 选中；选中只加一圈细框，讲解卡和代码位置在图**下方**展开（P4-14），图本身不变。不缩放、不拖动；窄屏等比缩小，两栏时允许横向滚动。

**导出**：导出的 `.md` 在每个阶段处嵌 `![图 4-1 …](data:image/svg+xml;base64,…)` 加斜体图注，Typora / VS Code / pandoc 转 PDF 都显示同一张图。默认不输出 mermaid；`mechanism_export_mermaid=True` 时在 `<details>` 中附 mermaid 文本兜底。

**测试**：布局纯函数单测；3 份手写夹具（两仓 query、单仓 build、含循环与未确认）的 SVG 金样逐字节比较（P4-12A），端到端夹具 SVG 金样（P4-15）；前端用同一输入断言步骤数、差异行数、图注、键盘交互（P4-13）。

## 10. 风险与对策

| 风险 | 对策 |
|---|---|
| 入口选错，整章跑偏（业界常见的坑） | 提供入口覆盖配置。签名地图会附在调试面板里，方便人工核对。验收时专门检查入口是否正确。 |
| 只追到 Python 外壳，没追到 C++ | 使用 P4-06 的绑定桥。追不到时显示"绑定未解析：Python 层到此为止"，**不假装讲完**。 |
| C++ 模板、宏、重载导致认错 | 同时保留候选，状态记 `unconfirmed`，并在页面上明确显示。 |
| 模型编造参数和复杂度 | 标识符和数字由程序核对，没通过就退回模板（P4-09）。 |
| 快照不完整（gitingest 跳过了大文件） | 读取时如果文件缺失，记 `parse_failed`，并在未覆盖清单里写明原因。 |
| 新增依赖 tree-sitter | 用自带二进制的 wheel，离线可用。导入失败时，C/C++ 退回正则抽取函数定义（精度较低），状态统一记 `unconfirmed`。 |
| 成本 | 硬上限 `MECHANISM_MAX_CALLS`。用量记录进 `coverage.cost_tokens` 和阶段记录。 |
| 拖慢执行 | 纯程序部分预计每仓不到 5 秒（解析 18 个文件）。模型调用串行执行，每仓 ≤6 次。 |

## 11. 未决问题（需要负责人决定）

1. 开关默认是否保持关闭，等验收通过后再打开？（建议是）
2. 这一章放在第 3 章之后，还是第 4 章"方法对比"之前？两处其实是同一个位置。还需要确认第 4 章要不要引用"突破点"。
3. 是否要独立的"单仓源码导读"模式（只输入一个仓库，就输出这一章）？本期只预留，不实现。
4. 上限数值（18 文件、10 函数、每仓 6 次调用）是否合适？
5. ~~页面上是否需要 mermaid~~（已定：页面和导出都用 SVG 图，mermaid 只作可选兜底，默认关）。
6. grok 写的 P4 代码是像这几份文档一样直接提交到 master，还是沿用 P1 的方式：先放在分支 `feature/p4-mechanism`，开草稿 PR，由负责人合并？任务文档目前按后者写。
7. 流程图编号前缀暂定“图 4-n”（负责人示例）。机制章插在第 3 章之后、不占编号，如需与第 4 章“方法对比”区分，可改为“图 M-n”，只改 `FIGURE_CHAPTER` 常量。

补充：前端报告页渲染的是 `snapshot.sections[*].markdown`，**不是** `snapshot.markdown`。所以页面上的这一章由 `MechanismChapter` 组件根据 `snapshot.mechanism` 渲染（P4-13），渲染器插入的 markdown 只用于导出和纯文本视图。
