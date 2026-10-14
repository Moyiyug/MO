# 论文调研（Paper Research v2）设计

> 日期：2026-10-14。性质：设计文档。**这份文档只写设计，还没有实现。**它不授权任何付费调用。
> 来源：负责人与凯撒在 2026-10-12 的讨论（"要不要专门加一个搜索相关论文和解读相关论文的功能""搜索优先做国外直连，没问题再做镜像……一定要是强相关的，有解释性的，并且论文本身不是很差劲的"），以及 2026-10-14 负责人的要求（写成分步文档交给 grok build）。
> 任务拆分：[refactor-tasks/P5-MASTER-PROMPT.md](refactor-tasks/P5-MASTER-PROMPT.md)，以及 P5-01～P5-17（P5-18 国内镜像源、P5-19 用户自己的论文库为后续步骤）。
> 2026-10-14 负责人补充决定：MO 将开源。所有 API key 都是**用户自行填写的可选配置**，不填也能用免费/匿名额度；不做任何“申请 key”的功能。预留“用户自己的论文库”（§13，P5-19）。
> 基线：**P5 建立在 P4（`feature/p4-mechanism`，PR #8）之上。**P4 合进 master 之前不要开工。文中提到的 `services/mechanism/*`、`models/mechanism.py`、迁移 `0004` 都来自 P4。行号会漂移，动手前用 `rg` 按函数名重新定位。
> 路径约定：后端代码根目录 `apps/api/mo_api/`，下文省略这个前缀。

## 0. 一句话

由程序为每个仓库找到 3～5 篇真正相关的论文（原始论文、综述、基准评测），按"仓库自己引用 → 引用图 → 关键词搜索"的可靠度顺序找候选，用打分 + 硬性淘汰规则筛选，每一篇都写明"为什么选它"。论文正文由程序截取，模型只做一件事：把截好的片段填进固定格式的**论文卡片**（解决什么问题、方法、实验条件、关键数字、局限），数字和引文由服务端回原文核对。卡片缓存进 MO 数据库、登记为证据，报告新增一章"论文怎么说"，并把论文里的设计理由挂到 P4 机制解读的步骤上。

## 1. 已确认的决定（负责人，2026-10-12）

| 编号 | 决定 |
|---|---|
| R1 | **按需搜索，不建全量论文库。**每个任务只搜和这次仓库有关的论文。 |
| R2 | **固定格式的论文卡片**：问题、方法、实验条件、关键数字、局限。缓存在 MO 数据库，进证据账本。 |
| R3 | **报告新增一章"论文怎么说"。**和 P4 一样挂在快照的独立字段上，不新增 canonical 章。 |
| R4 | **来源先做国外直连**：arXiv、OpenAlex、Semantic Scholar、Crossref。国内镜像放到后面（P5-18），但现在就把来源层做成可插拔。 |
| R5 | **连不上就跳过，不让任务失败。**报告里标"论文来源暂不可用"。产品面向国内开发者，网络不稳是常态。 |
| R6 | **找论文的可靠度顺序**：① 仓库 README/文档/CITATION 里直接引用的论文（arXiv 号、DOI、bibtex）；② 通过 OpenAlex / Semantic Scholar 的引用图找综述和基准；③ arXiv 关键词搜索兜底。最后排到 3～5 篇（原始、综述、基准各有侧重）。 |
| R7 | **检索质量是第一位的**（负责人以前被坑过）：必须强相关、有解释性（讲清为什么这样做）、论文本身质量过关。规则要具体：相关性核对、发表渠道/引用数/年份信号、解释性信号、硬性淘汰、去重，并且**每一篇都要说明入选理由**。 |
| R8 | **要补的工具**：论文搜索、引用查询、全文读取（arXiv HTML/PDF）、缓存。 |
| R9 | **保持 MO 的老原则**：流程由程序控制，模型只做有界的抽取和润色，strict JSON + 服务端校验（同 P4）。开关默认关闭。控制成本：每个任务的模型调用有硬上限。 |
| R10 | **和 P4 联动**：论文里的方法描述可以解释机制步骤"为什么这样设计"。 |

## 2. 现有架构里和本功能相关的部分（2026-10-14 在 `feature/p4-mechanism` 上核对）

| 能力 | 位置 | 本功能怎么用 |
|---|---|---|
| 执行图 | `workflows/execute_graph.py`：`repo_ingest → code_understanding → paper_research → reproducibility → comparison_builder`。 | **挂载点**：`paper_research` 节点里，在现有 PaperQA / 联网逻辑之后调用新的 `run_paper_scout`（P5-12）。此时 P4 机制解读已经跑完，可以直接读。**不新增图节点。** |
| 现有论文节点 | `workflows/nodes/paper_research.py`：只处理**用户给的** `paper_urls`（PaperQA 多问题）和 Tavily 联网调研（`ctx.web_adapter`）、基准搜索（`adapters/paper_research/benchmark_search.py`）。最后写 `report_seed` 的 `paper_supplement`。 | 保留不动。新功能独立产出 `PaperScoutResult`，不改旧 seed 的格式。 |
| 论文适配器 | `adapters/paper_research/base.py`（`PaperContext`、`WebSource`、`PaperResearchError`）、`paperqa_adapter.py`（在子进程 worker 里跑，`research_worker*.py`）。 | 不复用 PaperQA（它要本地文档、嵌入、多次调用，太重）。新建 `adapters/paper_sources/`。 |
| 仓库搜索逻辑（可参考） | `workflows/nodes/repo_discovery_brief.py`：正则抽取用户点名的 `owner/repo` + 一次 JSON 调用产出 `recalled` 和 `fill_in_queries`，`sanitize_fill_in_query` 去掉限定词。`workflows/nodes/repo_discovery.py`：`dedupe_by_repo_name`、`_rerank`（模型打 keep/score/reason，**全是 1.0 时判为没区分、回退到按 stars 排序**）、`_is_protected_from_rerank_drop`（用户点名的不许被模型删）、`_cap_to_max_candidates`。`repo_discovery_structure.py`：`is_engineering_repo` 用硬规则（清单文件、语言占比 ≥30%）淘汰非工程仓。 | 照搬这几个思路：① 先用正则抽"点名"的论文（arXiv 号/DOI），这些受保护；② 查询词由程序生成，可选一次模型补漏；③ 硬规则淘汰在前、打分在后；④ 打分退化时回退到确定性排序；⑤ 每个候选带 `reason`。 |
| 基准搜索 | `benchmark_search.py`：`method_names_from_repos`（取仓库名）、`method_number_excerpt`（只留同时含数字和方法名的段落）。 | 方法名列表复用；"数字 + 方法名同段"的规则用于卡片的关键数字校验。 |
| P4 机制解读 | `services/mechanism/run.py` `run_mechanism_explainer`，结果存 `mechanism_explainers` 表（`storage/mechanism_repository.py`），快照字段 `ReportSnapshot.mechanism`。`RepoSource`（`services/mechanism/source.py`）给出仓库全文，`_readme_text` 取 README。 | ① 从 `RepoSource.files` 读 README/docs/CITATION.cff/`*.bib` 抽引用（P5-06）；② 机制步骤的标题、函数名作为相关性核对词和"步骤 ↔ 论文段落"匹配（P5-13）。 |
| 证据 | `models/evidence.py` `EvidenceItem`，`SourceType.PAPER` 已存在，`MaterialType`（`official_repo_paper`、`background_reference` 等）已存在。`EvidenceService.add` 按 `task_id+source_uri+locator` 去重。 | 每张卡片的每个字段一条证据，`source_uri = "https://arxiv.org/abs/<id>"` 或 DOI URL，`locator = "card#method"` 等。 |
| 证据账本 | `services/evidence_ledger.py`（迁移 0002）。P4 机制章是快照上的独立字段，不进账本。 | 论文章同样作为快照独立字段，不进账本；句子带 evidence_id（§7.8）。 |
| 模型网关 | `adapters/model_gateway/gateway.py` `complete_recipe_structured(recipe_id, messages, tool_name, schema)`；`structured.strict_schema_problems` 自检；`services/lenient_json.py` 宽松解析。P4 的写法在 `services/mechanism/llm.py`。 | 新 recipe：`paper.extract_card`（每篇 1 次）和可选的 `paper.query_fill`（每任务最多 1 次）。照抄 P4 的调用与解析方式。 |
| 迁移 | Alembic，`storage/alembic/versions/0001～0004`（0004 是 P4）。表在 `storage/tables.py`。 | 新增 `0005_paper_cache`：`paper_records`（跨任务全局缓存）、`paper_cards`（跨任务全局缓存）、`paper_scout_results`（按任务）。写法照抄 0004（先 `has_table` 再建）。 |
| 配置 | `config.py` 的 `Settings`（P4 的 `mechanism_*` 在 178 行附近）。 | 新增 `paper_scout_*`（§6）。 |
| HTTP | `httpx==0.28.1`、`respx==0.23.1` 已在 `apps/api/requirements.txt`。 | 所有来源都用 `httpx.AsyncClient`；测试一律用 `respx` 模拟，**不联网**。 |
| PDF | 没有 PDF 库。 | 新增 `pypdf==5.1.0`（纯 Python，无本地依赖）。优先读 arXiv HTML，PDF 只作兜底（P5-09）。 |
| 前端 | 报告页 `features/report/components/ReportArticle.tsx`；P4 的 `features/report/mechanism/MechanismChapter.tsx` 是"按快照字段渲染独立一章"的先例。类型在 `types/reportV3.ts`。 | 新增 `features/report/papers/PaperChapter.tsx`（P5-15）。 |

## 3. 业界做法与取舍

| 做法 | 要点 | MO 采用 |
|---|---|---|
| Papers with Code / GitHub "Cite this repository" | 仓库和论文的权威关联来自仓库作者自己写的引用（README 徽章、`CITATION.cff`、bibtex）。 | 采用，作为第 ① 层，可靠度最高，并受保护（不被打分淘汰，除非解析失败）。 |
| Semantic Scholar / OpenAlex 引用图（Connected Papers、Litmaps 的思路） | 从种子论文出发，看"被谁引用"和"引用了谁"，按共同引用和引用数找综述、基准。 | 采用，第 ② 层。只扩 1 跳，每个种子最多取 50 条引用，控制请求数。 |
| arXiv 关键词搜索（PaperQA2、STORM 等 agent 的搜索步） | 模型生成查询，搜索后由模型判断相关性。 | 只作第 ③ 层兜底。查询由程序生成（仓库名、方法名、机制阶段），可选 1 次模型补 2～3 条查询；相关性由程序规则 + 嵌入相似度判断，不让模型逐篇判断。 |
| PaperQA2 的"证据摘要 + 引用" | 读全文切块、按问题检索、带出处回答。 | 只借用"带出处"：卡片每个字段都要带原文引文，服务端核对。不做多问题 RAG（太贵）。 |
| Elicit / Consensus 的结构化抽取 | 每篇论文抽成固定列（样本、方法、结果、局限）。 | 采用，就是论文卡片。 |

不采用的做法：

- **让模型联网自由搜。**花费不可控，结果不可复现，也就是负责人说的"被坑"的主要来源。
- **只看引用数排序。**新论文和小领域论文会被埋没，老综述会霸榜。改为多信号打分（§7.4），引用数按年份归一。
- **Google Scholar。**没有官方 API，国内也访问不了。
- **下载付费墙后的全文。**只读开放获取的全文（arXiv、OpenAlex 的 `open_access.oa_url`）。读不到全文的论文只用摘要做卡片，并标"仅摘要"。

## 4. 总体流程

```
paper_research 节点（已有逻辑之后）
  └─ run_paper_scout(task_id, repo_urls, goal)          [开关关闭 → 跳过，记 skipped]
       0. probe_sources()                                P5-02  每个来源一次轻量探测，连不上就标 unavailable
       对每个仓库（最多 2 个）：
       1. extract_repo_citations(RepoSource)             P5-06  README/docs/CITATION.cff/*.bib → arXiv 号、DOI、标题（受保护种子）
       2. resolve_seeds()                                P5-07  种子 → PaperRecord（arXiv/OpenAlex/S2/Crossref，按可用性降级）
       3. expand_citations(seeds)                        P5-07  1 跳引用图：引用了谁 + 被谁引用，找综述/基准
       4. keyword_search(queries)                        P5-07  arXiv 兜底；查询由程序生成，可选 1 次模型补漏
       5. hard_filter + score + dedupe + assign roles    P5-08  硬性淘汰 → 多信号打分 → 去重 → 选原始/综述/基准，共 3～5 篇，每篇写理由
       对每篇入选论文（全任务最多 8 篇）：
       6. fetch_fulltext()                               P5-09  arXiv HTML → PDF → 只有摘要；切出摘要/引言/方法/实验/局限
       7. LLM：extract_card（每篇 1 次）                 P5-10  strict JSON；每个字段带原文引文
       8. validate + fallback                            P5-11  引文必须在原文里；数字必须在引文里；不通过的字段删掉或退回模板
       9. cache + evidence                               P5-05/P5-12  卡片按 (paper_key, 卡片版本) 全局缓存；登记 EvidenceItem(PAPER)
      10. link_to_mechanism()                            P5-13  论文方法段落 ↔ 机制步骤，按关键词匹配，无模型
  报告（P5-14）：snapshot.papers → 第 3 章之后、机制章之前的"论文怎么说"
  前端（P5-15）：PaperChapter 卡片 + "为什么选这篇" + 步骤上的论文角标
```

模型调用上限：每任务 `PAPER_SCOUT_MAX_CALLS = 9`（1 次查询补漏 + 每篇 1 次卡片，最多 8 篇）。缓存命中的卡片不调用模型。

## 5. 数据结构（`models/paper.py`，P5-01）

```python
PaperRole = Literal["original", "survey", "benchmark", "related"]
SeedOrigin = Literal["repo_citation", "citation_graph", "keyword_search", "user_paper"]
SourceName = Literal["arxiv", "openalex", "semantic_scholar", "crossref"]   # 镜像在 P5-18 再加
FulltextKind = Literal["arxiv_html", "pdf", "abstract_only"]
CardStatus = Literal["extracted", "partial", "template"]

class PaperIds(BaseModel):          # 至少有一个非空
    arxiv_id: str | None            # 规范化：去掉版本号，如 "1603.09320"
    doi: str | None                 # 小写，不带 https://doi.org/
    openalex_id: str | None         # "W2963..." 
    s2_id: str | None
    @property key -> str            # 优先级 arxiv: > doi: > openalex: > s2:，全局唯一键

class PaperRecord(BaseModel):       # 元数据，来自来源层，可缓存
    ids: PaperIds
    title: str
    abstract: str = ""
    authors: list[str] (≤20)
    year: int | None
    venue: str | None               # 期刊/会议名
    venue_type: Literal["conference","journal","preprint","other","unknown"]
    cited_by_count: int | None
    influential_citations: int | None   # S2 influentialCitationCount（P5-04 加）
    is_retracted: bool = False
    is_oa: bool = False
    oa_url: str | None
    pdf_url: str | None
    concepts: list[str] (≤12)       # OpenAlex concepts / S2 fieldsOfStudy
    publication_types: list[str]    # S2: Review / JournalArticle / Conference ...
    sources: list[SourceName]       # 哪些来源返回过它

class PaperCandidate(BaseModel):    # 进入打分的候选
    record: PaperRecord
    origin: SeedOrigin
    origin_detail: str              # 如 "README.md#L12 arXiv:1603.09320" 或 "cites seed arxiv:1603.09320"
    repo_url: str
    protected: bool = False         # 仓库自己引用的 = True
    signals: dict[str, float]       # 各打分信号原值，便于解释与调参
    score: float = 0.0
    rejected: str | None = None     # 淘汰原因码（§7.3），None 表示没淘汰

class PaperPick(BaseModel):         # 入选结果
    paper_key: str
    role: PaperRole
    repo_url: str
    score: float
    reason: str (≤200)              # 程序拼的白话理由，见 §7.5
    origin: SeedOrigin

class CardField(BaseModel):
    text: str (≤400)                # 白话
    quote: str (≤300)               # 原文引文（英文原句），服务端核对
    section: str (≤40)              # 原文所在节，如 "4.2 Experiments"
    verified: bool = False          # 服务端核对结果

class KeyNumber(BaseModel):
    metric: str (≤60); value: str (≤40); setting: str (≤160)   # 如 recall@10 / 0.95 / SIFT1M, M=16
    quote: str (≤300); verified: bool = False

class PaperCard(BaseModel):
    paper_key: str
    card_version: str = "paper-card-v1"
    title: str; year: int | None; venue: str | None
    url: str                        # 给人看的链接（arXiv abs / DOI）
    fulltext_kind: FulltextKind
    problem: CardField | None       # 解决什么问题
    method: CardField | None        # 核心方法（白话）
    rationale: CardField | None     # 为什么这样设计（解释性，R7）
    setup: CardField | None         # 实验条件：数据集、硬件、对比对象
    key_numbers: list[KeyNumber] (≤5)
    limitations: CardField | None
    status: CardStatus
    cost_tokens: int = 0

class StepPaperLink(BaseModel):     # P5-13
    repo_url: str; step_id: str; paper_key: str
    matched_terms: list[str]        # 命中的关键词
    quote: str (≤300)               # 论文里对应的那句（来自已核对字段）

class PaperScoutResult(BaseModel):  # 每任务一份，挂到 ReportSnapshot.papers
    schema_version: str = "paper-scout-v1"
    picks: list[PaperPick]
    cards: list[PaperCard]
    step_links: list[StepPaperLink]
    rejected_preview: list[dict]    # 前 10 个被淘汰的候选：{title, reason_code}，用于"为什么没选"
    source_status: dict[SourceName, Literal["ok","unavailable","rate_limited","skipped"]]
    status: Literal["ok","partial","skipped","failed"]
    skip_reason: str | None
    calls_used: int = 0
    evidence_index: dict[str, str] = {}   # "<paper_key>#<locator>" -> evidence_id（P5-12）
```

## 6. 上限与开关（`config.py`，P5-01）

| 设置 | 默认 | 说明 |
|---|---|---|
| `paper_scout` | `False` | 总开关（环境变量 `PAPER_SCOUT`）。验收通过后由负责人决定是否打开。 |
| `paper_scout_sources` | `["arxiv","openalex","semantic_scholar","crossref"]` | 启用的来源，顺序即优先级。P5-18 之后可加镜像。 |
| `paper_scout_max_repos` | 2 | |
| `paper_scout_max_papers_per_repo` | 4 | 每仓入选上限（总共 3～5 篇的目标由 §7.5 控制）。 |
| `paper_scout_max_papers_total` | 8 | 全任务做卡片的上限。 |
| `paper_scout_max_calls` | 9 | 全任务模型调用硬上限。 |
| `paper_scout_http_timeout_s` | 12 | 单请求超时。 |
| `paper_scout_probe_timeout_s` | 5 | 探测超时。 |
| `paper_scout_max_requests` | 60 | 全任务 HTTP 请求上限（防循环）。 |
| `paper_scout_citation_fanout` | 50 | 每个种子在引用图里最多取多少条。 |
| `paper_scout_fulltext_chars` | 24000 | 读入的全文上限（切节后再截）。 |
| `paper_scout_card_input_chars` | 9000 | 喂给模型的片段上限。 |
| `paper_scout_min_score` | 0.45 | 非受保护候选的入选门槛。 |
| `paper_scout_contact_email` | `""` | OpenAlex polite pool / Crossref `mailto`；空着也能用，只是限速更严。 |
| `semantic_scholar_api_key` | `""` | 可选，环境变量 `SEMANTIC_SCHOLAR_API_KEY`；**只从环境读，不打印、不入库。** |
| `openalex_api_key` | `""` | 可选，环境变量 `OPENALEX_API_KEY`（OpenAlex 的付费/高额度用户才有）；有就加 `api_key` 参数，没有就匿名。 |

### 6.1 可选环境变量（开源用户自行配置，2026-10-14 负责人决定）

MO 是开源项目，**不内置、不申请、不分发任何 key**。下列变量全部可选，**不填也必须能跑**（用各来源的免费/匿名额度，被限速就按 §7.1 降级为"论文来源暂不可用"）。在 `.env.example` 和 README 的配置说明里列出（P5-01 负责写进 `.env.example`，值留空并加注释）：

| 变量 | 作用 | 不填时 |
|---|---|---|
| `PAPER_SCOUT` | 总开关 | 关闭 |
| `PAPER_SCOUT_CONTACT_EMAIL` | OpenAlex polite pool、Crossref `mailto`，限速更宽 | 匿名，限速更严 |
| `SEMANTIC_SCHOLAR_API_KEY` | S2 的个人 key | 匿名额度，常被 429，只作补充来源 |
| `OPENALEX_API_KEY` | OpenAlex 高额度 | 匿名 |

规则：key 只从环境读；只放请求 header/参数；不进日志、数据库、快照、前端、错误信息；测试里用假值并断言不出现在日志里。

## 7. 关键算法

### 7.1 来源层（P5-02～P5-04）

- 统一接口 `PaperSource`（`adapters/paper_sources/base.py`）：`name`、`probe()`、`get_by_ids(ids)`、`search(query, limit)`、`references(ids, limit)`、`citations(ids, limit)`。不支持的方法返回 `[]`，不抛错。
- 所有请求走同一个 `SourceHttp`（`adapters/paper_sources/http.py`）：统一超时、UA（`MO-paper-scout/1.0 (mailto:...)`）、全任务请求计数（超 `max_requests` 抛 `SourceBudgetExceeded`）、429/503 退避 1 次（读 `Retry-After`，最多 5 秒）、连接错误不重试直接标 unavailable。**不记录响应正文，不打印 API key。**
- `SourceRegistry` 按 `paper_scout_sources` 顺序构造，`probe_all()` 并发探测，结果写进 `source_status`。后续步骤只用状态为 `ok` 的来源。全部不可用 → `PaperScoutResult(status="skipped", skip_reason="论文来源暂不可用")`，节点照常完成。
- 各来源分工：

| 来源 | 端点 | 用途 |
|---|---|---|
| arXiv | `http://export.arxiv.org/api/query`（Atom XML，`id_list=` / `search_query=`），全文 `https://arxiv.org/html/<id>`、`https://arxiv.org/pdf/<id>` | 按 arXiv 号取元数据、关键词搜索、全文。官方要求请求间隔 ≥3 秒：`SourceHttp` 对 arxiv 主机做 3 秒节流。 |
| OpenAlex | `https://api.openalex.org/works/...`（`doi:`、`arxiv` 通过 `filter=ids.openalex` 或 `https://api.openalex.org/works/https://arxiv.org/abs/<id>`）、`filter=cites:W...`、`referenced_works` | 主元数据：venue、`cited_by_count`、`is_retracted`、`open_access`、`concepts`、`type`；引用图。 |
| Semantic Scholar | `https://api.semanticscholar.org/graph/v1/paper/{arXiv:id|DOI:doi}`，`/references`、`/citations`，`fields=title,abstract,year,venue,citationCount,influentialCitationCount,publicationTypes,externalIds,isOpenAccess,openAccessPdf` | 补 `influentialCitationCount` 和 `publicationTypes`（Review）；无 key 时限速很严，429 就降级，不重试多次。 |
| Crossref | `https://api.crossref.org/works/{doi}` | 只用于 DOI 解析和 venue 补全（以及 `update-to` 里的撤稿信息）。 |

- 合并：同一 `PaperIds.key` 的多来源结果用 `merge_records`（P5-04）合并：字段取第一个非空；`cited_by_count` 取最大；`is_retracted` 任一为真即真；`sources` 求并。

### 7.2 找候选（P5-06、P5-07）

1. **仓库引用（受保护）。**扫 `RepoSource.files` 里的 `README*`、`docs/**`（只看 .md/.rst/.txt，最多 30 个文件）、`CITATION.cff`、`*.bib`、`paper*.md`。正则：
   - arXiv 新号：`(?<![\d.])(\d{4}\.\d{4,5})(v\d+)?(?![\d])`，并要求上下文 40 字符内出现 `arxiv`（大小写不敏感）或在 `arxiv.org/(abs|pdf|html)/` 链接里；老号 `([a-z\-]+(\.[A-Z]{2})?/\d{7})` 只在链接里认。
   - DOI：`10\.\d{4,9}/[^\s"<>{}),\]]+`，去掉结尾标点。
   - bibtex：`@\w+\{` 块里的 `title=`、`eprint=`、`doi=`。`CITATION.cff` 读 `preferred-citation` 和 `references`（PyYAML 不在依赖里，不新增；用正则取 `doi:`、`title:`、`url:` 行）。
   - 每条记录 `origin_detail = "<path>#L<line>"`。在"Citation / 引用 / If you use"小节里的标记 `primary=True`（仓库作者的原始论文候选）。
   - 最多保留 12 个种子。
2. **引用图（1 跳）。**对每个受保护种子：OpenAlex `referenced_works`（它引用了谁）+ `filter=cites:<W>`（谁引用了它，按 `cited_by_count:desc` 取前 `fanout` 条）。S2 可用时补 `citations?fields=...` 拿 `publicationTypes` 和 `influentialCitationCount`。目标是找到**综述**（标题含 survey/review/overview/tutorial 或 `publicationTypes` 含 Review 或 OpenAlex `type=review`）和**基准**（标题/摘要含 benchmark/evaluation/empirical study/comparison）。
3. **关键词兜底。**只有当前两层合计不足 3 个通过硬过滤的候选时才搜。查询由程序生成（`build_queries`，P5-07）：
   - `"<方法名>"`（仓库名，或 README 首个 `# 标题` 去掉 "official implementation of" 之类词）；
   - `"<方法名> survey"`、`"<方法名> benchmark"`；
   - 两个仓库时加 `"<A> <B> comparison"`；
   - 来自 P4 的阶段名和最重要的 2 个步骤标题（英文函数名去掉驼峰/下划线）组成 `"<领域词> <算法词>"`。
   - 可选：模型补 2～3 条查询（recipe `paper.query_fill`，严格 JSON `{"queries":[...]}`），用 `repo_discovery_brief.sanitize_fill_in_query` 同样的方式清洗。**每任务最多 1 次。**
   - 每条查询 arXiv 取 10 条，OpenAlex `search=` 取 10 条，最多 6 条查询。

### 7.3 硬性淘汰（P5-08，先于打分；受保护候选只受 H1、H2 约束）

| 码 | 规则 |
|---|---|
| H1 `retracted` | `is_retracted` 为真。 |
| H2 `no_abstract_no_title` | 标题为空，或摘要和全文都拿不到。 |
| H3 `off_topic` | 相关性核对失败：标题+摘要里**一个锚点词都不命中**（锚点词见 §7.4 S1）。 |
| H4 `low_quality_venue` | venue 命中黑名单（`paper_quality.py` 里的常量：已知掠夺性出版商关键字，如 "International Journal of Advanced Research in"、"IJRASET"、"IJERT"、"IJSR" 等，可扩充），或 OpenAlex `host_venue`/`primary_location.source` 不存在且不是 arXiv。 |
| H5 `stale_preprint` | 预印本、发布超过 3 年、`cited_by_count < 5`、且不是仓库引用。 |
| H6 `non_paper` | `type` 属于 `dataset`、`paratext`、`erratum`、`editorial`、`letter`、`peer-review`、`book`（整本书）。 |
| H7 `too_short` | 有全文页数信息且 < 4 页（多为摘要、海报）。拿不到页数时不触发。 |
| H8 `duplicate` | 与已保留的候选是同一篇（同 key，或标题规范化后 Jaccard ≥ 0.9 —— 预印本与正式版合并为一篇，保留正式版的元数据和 arXiv 号）。 |

### 7.4 打分（P5-08，0～1，越高越好）

`score = 0.40·S1 相关性 + 0.20·S2 质量 + 0.20·S3 解释性 + 0.10·S4 角色契合 + 0.10·S5 来源可靠度`

- **S1 相关性**（最重要，满足 R7"强相关"）：
  - 锚点词 = 仓库名、仓库 README 标题里的方法名、P4 机制步骤里出现的核心函数名/类名（拆词后长度 ≥4）、研究目标里的英文关键词（去停用词）。
  - `s_lex` = 标题命中锚点词 → 1.0；只有摘要命中 → 按命中个数 `min(1, n/3)`。
  - `s_emb` = 本地嵌入（`adapters/embeddings/local_repo_embedding.py`，离线 MiniLM）计算"标题+摘要"与"仓库 README 前 1500 字 + 研究目标"的余弦相似度，映射 `clip((cos-0.2)/0.4, 0, 1)`。嵌入不可用时只用 `s_lex`。
  - `S1 = 0.6·s_lex + 0.4·s_emb`；仓库引用的直接给 1.0。
  - **`S1 < 0.35` 一律淘汰（码 `weak_relevance`），受保护的除外。**
- **S2 质量**：`venue_type` 会议/期刊 0.6、预印本 0.3；加引用信号 `min(0.4, log1p(年均引用)/log1p(50)·0.4)`，年均引用 = `cited_by_count / max(1, 今年-year+1)`；有 `influentialCitationCount ≥ 10` 再 +0.1（封顶 1）。
- **S3 解释性**（R7"有解释性"）：摘要里出现解释类表达的个数：`we show that|because|intuition|insight|we analyze|ablation|why|trade-off|theoretical|complexity|we prove|explain`，`min(1, n/3)`；综述直接 0.8。
- **S4 角色契合**：能被分到 original/survey/benchmark 之一给 1.0，否则 0.3。分类规则（确定性）：
  - `original`：受保护且 `primary=True`；或标题和仓库方法名高度重合（规范化后包含）。
  - `survey`：§7.2 的综述规则。
  - `benchmark`：标题或摘要含 `benchmark|empirical (study|evaluation)|comparative|comparison of` 且摘要里出现 ≥2 个方法名或 "we evaluate"。
  - 其他为 `related`。
- **S5 来源可靠度**：仓库引用 1.0、引用图 0.7、关键词 0.4。

非受保护候选 `score < paper_scout_min_score` 淘汰（码 `low_score`）。

### 7.5 选篇与理由（P5-08）

- 每个仓库：先放 `original`（最多 1 篇，取分最高），再 `survey`（最多 1 篇）、`benchmark`（最多 1 篇），剩下名额给最高分的 `related`，每仓不超过 `max_papers_per_repo`。
- 两个仓库共享的论文（同 key）只做一次卡片，`PaperPick` 记两条。
- 全任务按分数截到 `max_papers_total`，目标 3～5 篇；凑不到 3 篇时**不降低门槛**，如实写"只找到 N 篇达标论文"（宁缺毋滥，R7）。
- **理由由程序拼**（不调模型），模板：`"{角色中文}：{来源说明}；{相关性说明}；{质量说明}"`。例：`"原始论文：仓库 README 第 12 行直接引用；标题含方法名 HNSW；TPAMI 2018，年均被引 310 次"`。综述/基准例：`"综述：引用了仓库原始论文；摘要提到 hnsw、faiss；ACM CSUR 2023，年均被引 40 次"`。
- 被淘汰的前 10 个写进 `rejected_preview`（标题 + 中文原因），前端折叠显示"为什么没选这些"。

### 7.6 全文读取与切节（P5-09）

- 顺序：有 arXiv 号 → `https://arxiv.org/html/<id>`（新论文大多有）→ 失败再 `https://arxiv.org/pdf/<id>`（`pypdf` 抽文本）；没有 arXiv 号但有 `oa_url`/`pdf_url` → PDF；都没有 → 只用摘要（`abstract_only`）。
- HTML 用标准库 `html.parser` 写一个简单抽取器：按 `<h2>/<h3>` 切节，丢掉 `<math>`、`<figure>`、`<table>` 的标记但保留表格单元格文本（关键数字常在表里），丢掉参考文献节。
- PDF 文本按行首节标题正则切节：`^(\d+(\.\d+)*)?\s*(Abstract|Introduction|Related Work|Background|Method|Approach|Algorithm|Experiments?|Evaluation|Results|Discussion|Limitations?|Conclusions?)\b`（大小写不敏感）。
- 选段：abstract 全部；introduction 前 2500 字；method/approach/algorithm 合计前 3500 字；experiments/evaluation/results 前 3000 字（优先保留含数字的段落）；limitations/discussion/conclusion 前 1500 字。总量 ≤ `card_input_chars`。
- 全文（截到 `fulltext_chars`）按 `paper_key` 缓存进 `paper_records.fulltext`，下次任务不再下载。

### 7.7 卡片抽取与校验（P5-10、P5-11）

- 每篇一次 `paper.extract_card`，strict schema（所有字段必填，可空字段用 `""`，`additionalProperties: false`）。提示词要求：只根据给定片段；每个字段给中文白话 `text` + **英文原句** `quote` + 节名；不知道就留空字符串；关键数字必须写清条件（数据集、参数、硬件）。
- 服务端校验（`services/papers/validate.py`）：
  - `quote` 规范化（小写、合并空白、去连字符断行）后必须是原文片段的子串；否则用 `difflib.SequenceMatcher` 找最长匹配，比例 ≥0.85 视为通过并替换为原文原句；不通过 → 该字段 `verified=False`，**不进报告正文**，只在卡片上显示"未核对"。
  - `KeyNumber.value` 里的数字必须出现在它的 `quote` 里，`quote` 必须通过上一条；否则删掉这个数字。
  - `text` 里出现的数字必须出现在对应 `quote` 里，否则把 `text` 换成模板句"见原文：{section}"。
  - `problem`、`method` 都不通过 → `status="template"`，卡片退回模板：`problem = 摘要第一句`、`method = 摘要第二、三句`（原文英文，标"原文摘录"）。
- 模型不可用 / 超出调用上限 / 网络错误 → 直接模板卡，`status="template"`，不重试。

### 7.8 证据与账本（P5-12、P5-14）

- 每张卡片的每个 `verified=True` 字段一条 `EvidenceItem(source_type=PAPER, source_uri=卡片 url, locator=f"card#{field}", quote_or_summary=quote, strength=MEDIUM, material_type=...)`。`material_type`：仓库引用 → `OFFICIAL_REPO_PAPER`；其他 → `BACKGROUND_REFERENCE`。
- 账本：和 P4 机制章一样，"论文怎么说"是挂在快照上的结构化数据，由程序从卡片拼句子（不让模型写），**不进 slot 叙述的账本和 gap ratio 统计**，所以不会拉高缺口比例，也不花钱。每句旁边带它的 `evidence_id`（来自 `evidence_index`），前端可点开原文引文。（2026-10-14 核对：P4 的机制章也是这样处理的，见 `reader_report_pipeline._mechanism_for_snapshot`，P4 设计里写的 `rule:code-location` 并没有实现成账本规则。）
- 其他章节（如第 3 章研究现状）以后要引用论文证据时，可以引用这些 `EvidenceItem`，走现有账本流程。本期不改。

### 7.9 与 P4 的联动（P5-13，纯程序）

- 对每个机制步骤，取关键词：步骤标题、`locations[*].symbol` 拆词、`params`。对每张卡片的 `method`、`rationale` 字段（只用 `verified=True` 的）做匹配：命中 ≥2 个关键词（或 1 个且长度 ≥8 的专有词，如 `efSearch`、`heuristic`）→ 生成 `StepPaperLink`。
- 每个步骤最多挂 1 篇论文，每篇论文最多挂 3 个步骤，取命中词最多的。
- 报告和前端在步骤卡片上显示"论文依据：{论文短名} — {quote 中文 text}"。**不改 P4 的 `MechanismStep` 模型**，链接放在 `PaperScoutResult.step_links`，由渲染层合并显示。

## 8. 报告集成（P5-14）

- `ReportSnapshot.papers: PaperScoutResult | None = None`（P4 的 `mechanism` 字段旁边）。
- 渲染：`services/paper_render.py` `render_papers_markdown(result, safe)`。位置：第 3 章"研究现状"之后、P4 机制章之前（同一个插入点，先论文、后机制，因为"先讲原理再讲代码怎么实现"）。
- 章节结构"论文怎么说"：
  1. 一句话总述：找到 N 篇（原始 x、综述 y、基准 z），来源状态（如有来源不可用，写"论文来源暂不可用：Semantic Scholar"）。
  2. 每篇一张卡：标题（链接）、年份、venue、角色徽标、"为什么选它"、问题 / 方法 / 为什么这样设计 / 实验条件 / 关键数字（表格）/ 局限；未核对字段显示"未核对"并且不进正文句子。
  3. "论文和代码对得上的地方"：列出 `step_links`。
  4. 折叠："没选的论文和原因"（`rejected_preview`）。
- `status="skipped"` 时整章只写一行"论文来源暂不可用，本次未做论文调研"或"未开启论文调研"（开关关闭时**不渲染**这一章）。

## 9. 前端（P5-15）

- 类型：`types/reportV3.ts` 增加 `PaperScoutResult` 等（与后端 1:1）。
- 组件：`features/report/papers/PaperChapter.tsx`、`PaperCard.tsx`；`ReportArticle.tsx` 在 `MechanismChapter` 之前渲染。
- 机制步骤卡（`features/report/mechanism/` 下的卡片组件）若 `snapshot.papers.step_links` 有对应项，显示"论文依据"角标，点击滚动到对应论文卡。
- 前端测试用 P5-16 的夹具，不联网。

## 10. 风险与对策

| 风险 | 对策 |
|---|---|
| 国内连不上国外来源 | 探测 + 跳过 + 标"论文来源暂不可用"（R5）；全文和元数据全局缓存，同一篇论文只下载一次；P5-18 再加镜像。 |
| 搜到不相关或低质量论文（负责人最担心） | 可靠度分层 + 硬淘汰 + S1 门槛 + 宁缺毋滥；每篇写理由、淘汰的也写原因，方便负责人抽查调参；P5-17 有人工核对清单。 |
| 模型编造数字/引文 | 引文回原文核对，数字必须在引文里，否则删（§7.7）。 |
| Semantic Scholar 无 key 限速 | 只作补充来源；429 立即降级，不阻塞。 |
| arXiv 节流 3 秒导致变慢 | 每任务 arXiv 请求控制在 ~15 次以内（≈45 秒）；元数据优先走 OpenAlex。 |
| 费用 | 每任务 ≤9 次 FAST 模型调用；缓存命中不调用；P5-17 前不发起任何付费调用。 |
| 新依赖 pypdf | 纯 Python；导入失败时 PDF 路径直接退化为 `abstract_only`。 |

## 11. 未决问题（2026-10-14 负责人已答复）

1. ~~打分权重和门槛~~ → **按默认**（0.40/0.20/0.20/0.10/0.10，门槛 0.45，S1 门槛 0.35），P5-17 验收后按人工核对结果再调。
2. ~~论文章位置~~ → **按默认**：放在机制章之前。
3. ~~Semantic Scholar key~~ → **不申请，不做申请功能。**MO 开源，key 是用户自填的可选配置（§6.1），不填用匿名额度。
4. 镜像源（P5-18）→ 仍为后续步骤，等负责人给出可用地址再做。
5. ~~用户自己的论文~~ → **预留“用户自己的论文库”**（§13，P5-19，后续步骤）：用户用 arXiv 号 / DOI / PDF / bibtex 加论文，做成卡片，并优先参与选篇。本期只在模型里保留 `SeedOrigin="user_paper"` 和可靠度 1.0，不实现。旧的 PaperQA 流程不动。
6. ~~代码分支~~ → **按默认**：`feature/p5-papers`，开草稿 PR，由负责人合并。

## 12. 测试规则（所有 P5 任务通用）

- **CI 额度已用完（11 月 1 日恢复）。所有测试都在本地跑。**
- 每个任务只跑该任务 §6 列出的相关测试。全套只在必要时跑：阶段结束（P5-12、P5-17 前）、合并前。全套命令：
  - 后端：`apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider -n auto`
  - 前端：`cd apps/web && npm run test:contracts && npm run test:unit && npm run lint && npm run build`
- 测试一律离线：HTTP 用 `respx` 模拟，模型用假网关（照 P4 测试的写法），嵌入用假函数。
- 不发起真实网络或付费调用；P5-17 需负责人授权。
- **少推送**：每次 push 都会触发一封 CI 失败邮件。本地攒几个提交，一个阶段结束再 push 一次（见 P5-MASTER-PROMPT §2）。

## 13. 预留：用户自己的论文库（P5-19，后续步骤）

目标：用户可以把自己的论文加入一个**本地论文库**（每个 MO 实例一份，不是全局论文库，符合 R1），这些论文会做成卡片，并在选篇时**优先**。

- **加入方式**：arXiv 号、DOI、上传 PDF、粘贴 bibtex（可多条）。arXiv/DOI 通过来源层补元数据；PDF 存到 `runtime/papers/library/<sha256>.pdf`（`runtime/` 不入库、不提交），用 P5-09 的解析；bibtex 用 P5-06 的解析函数。
- **数据模型**：新表 `paper_library_entries`（id、paper_key、added_via: `arxiv|doi|pdf|bibtex`、title、file_sha256|null、tags: list[str]、note、created_at；唯一 `paper_key`）。没有 arXiv/DOI 的 PDF 用 `PaperIds` 新增的 `local_id = "local:<sha256 前 16 位>"` 作 key（P5-19 再加这个字段）。
- **API**：`GET/POST/DELETE /api/paper-library`，`POST /api/paper-library/upload`（multipart，限 PDF、≤30MB），错误用现有 problem+json 写法。
- **来源接口**：`LocalLibrarySource(PaperSource)`，注册名 `"user_library"`，`probe()` 恒为 True，`search()` 在库内按标题/摘要/tags 做词法 + 本地嵌入检索，`fulltext()` 读本地 PDF。默认排在 `paper_scout_sources` 第一位。
- **参与选篇**：库内论文作为 `origin="user_paper"` 的候选，`S5=1.0`；**通过相关性门槛（S1 ≥ 0.35）的才算受保护**——用户的论文优先，但与本次仓库无关的不会硬塞进报告（R7）。理由文案："你的论文库：…"。
- **卡片**：同 P5-10/P5-11 流程，同样缓存；每张卡片仍计入每任务模型调用上限。
- **前端**：设置页一个“我的论文库”列表 + 添加表单；论文章里库内论文显示“来自你的论文库”徽标。
- 本期（P5-01～P5-17）不实现上述任何东西，只保证不挡路：`SeedOrigin` 已含 `user_paper`，`SOURCE_RELIABILITY` 已含 `user_paper: 1.0`，`source_status` 的 key 是字符串。
