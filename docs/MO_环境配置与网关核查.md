# MO 环境配置、仓库发现与 ModelGateway 核查

> 核查日期：2026-09-19  
> 性质：问题清单，供后续逐条讨论和修复。  
> 代码进度：`REPO_DISCOVERY_MIN_STARS=200` 硬门槛已写入环境变量与 GitHub 搜索适配器；DISC-002/003 的发现质量六拍（召回、结构过滤、keep/drop）已在本分支落地。2026-09-19 真实发现探测确认 Brief JSON 失败主因是 **thinking 吃光 `max_tokens=1024`、`content` 为空**（DISC-005 / GW-002 / GW-008），不是提示词格式或 Pydantic schema。ING-001 浅摄取与其余条目仍待讨论。  
> 状态：`待讨论` = 需要先定方向；`待修复` = 方向较清楚，可直接开切片；`运维` = 换密钥/额度即可；`记录` = 行为说明，不一定是缺陷。  
> 约束：密钥、token、绝对路径、上游账号标识不得写入本文。真实值只在仓库根 `.env`（不入库）。

相关上下文：`docs/context/MO_PRD.md`（F-012 / F-015 / R-001～R-004）、`docs/context/MO_Backend.md`、`docs/context/MO_BUGS.md`（FIX-002 / FIX-003）、`apps/api/model_profiles.json`。

---

## 0. 建议讨论顺序

按「先恢复外部能力，再修数据质量，最后改网关适配」排：

1. **A 组（运维，可当天处理）**：`GITHUB_TOKEN`、Qwen Plus 额度、Kimi 温度是否改配置。
2. **B 组（发现/摄取质量）**：低质量候选、跑题仓、LlamaIndex 浅摄取、巨仓文件膨胀。
3. **C 组（ModelGateway / DeepSeek V4.1 Flash）**：规范模型名、thinking 开关、探测误报、路由语义。
4. **D 组（embedding 选型）**：是否继续用多模态 Plus，还是切 Flash / 文本向量。

每条都带 `ID`，讨论时直接说编号即可。

---

## 1. 总览

| ID | 组 | 状态 | 严重度 | 标题 |
|---|---|---|---|---|
| ENV-001 | A | 运维 | P0 | `GITHUB_TOKEN` 已 401，且会污染公开搜索 |
| ENV-002 | A | 运维 | P1 | DashScope Plus embedding 免费额度耗尽 |
| ENV-003 | A | 待修复 | P1 | Kimi 密钥有效，但 `default_temperature=0.2` 会被上游 400 |
| ENV-004 | A | 记录 | — | DeepSeek / Tavily / 前端 `VITE_API_BASE_URL` 可用 |
| DISC-001 | B | 部分已修 | P0 | RepoDiscovery 几乎无质量/合规门，搜出 0～1 星作业仓 |
| DISC-002 | B | 部分已修 | P1 | LLM 重排可把垃圾仓打到 `relevance_score=1.0` |
| DISC-003 | B | 部分已修 | P1 | 搜索结果跑题（语音、Telegram、政治宣传仓） |
| DISC-004 | B | 记录 | P2 | 候选 description「乱码感」主要是 emoji + 240 字截断 |
| DISC-005 | B | 待修复 | P0 | 真实发现 Brief/重排 JSON 失败：`max_tokens=1024` 被 thinking 吃光，`content` 为空 |
| ING-001 | B | 待讨论 | P0 | LlamaIndex 等巨仓 checkout 失败后只剩 README，对比数据不对等 |
| ING-002 | B | 待讨论 | P1 | 摄取白名单过宽，LangChain/Haystack 一次数千文件 |
| EMB-001 | D | 记录 | — | Qwen embedding 只服务 PaperQA，不服务代码检索 |
| EMB-002 | D | 待讨论 | P1 | Plus 403 时不会降级到 sparse / Flash |
| EMB-003 | D | 待讨论 | P2 | 论文场景用多模态 vision embedding 过剩 |
| GW-001 | C | 待修复 | P1 | Flash 规范 ID 是 `deepseek-flash`，配置仍用临时别名 `deepseek-v4-flash` |
| GW-002 | C | 待修复 | P0 | V4.1 Flash 默认 thinking=on，网关当非推理模型用，小 `max_tokens` 会空正文 |
| GW-003 | C | 待修复 | P1 | `POST /api/models/test` 用 `max_tokens=1`，Flash/Pro 会误报失败 |
| GW-004 | C | 记录 | — | `gateway.select(need_*)` 不按路由名选模型；`summarize`/`classify` 对日常节点几乎无约束 |
| GW-005 | C | 待讨论 | P2 | Flash 已原生视觉，profile 仍 `vision: false`，vision 仍走 Kimi |
| GW-006 | C | 待修复 | P2 | paper-qa / gpt-researcher 仍硬编码 `deepseek-v4-*` |
| GW-007 | C | 记录 | — | LiteLLM `reasoning_effort=none` 未真正关掉 thinking，需 `thinking.type=disabled` |
| GW-008 | C | 待讨论 | P1 | `complete()` 不接受调用方传入 thinking / effort；职责边界缺口 |

---

## 2. A 组：环境变量可用性

探测方式：对仓库根 `.env` 做最小连通请求；只记录 HTTP 状态与模型是否接受，不记录密钥。  
前端 `apps/web/.env` 的 `VITE_API_BASE_URL=http://localhost:8000` 正常。

### ENV-001 — `GITHUB_TOKEN` 已失效，且会拖垮公开搜索

- **状态**：运维 / P0  
- **PRD**：F-015 RepoDiscovery；gitingest 私有仓/提额  
- **现象**：`GET https://api.github.com/user` 与 `GET /rate_limit` 均为 **401 Bad credentials**。  
- **代码行为**：`GitHubSearchAdapter` 与 `GitingestAdapter` 只要环境变量非空就带 `Authorization: Bearer ...`。失效 token **不会**自动退回匿名，公开搜索也会 401，发现节点再降级为空候选。  
- **影响**：RepoDiscovery、私有仓、gitingest 提额全部不可用；比「没配 token」更差。  
- **运维动作**：GitHub 重新签发 PAT（fine-grained 或 classic），写回根目录 `.env` 的 `GITHUB_TOKEN`。签发前可先清空该变量，让公开搜索走匿名（10 次/分）。  
- **待讨论**：失效 token 是否应在 adapter 内识别 401 后降级匿名，而不是整次发现失败。

### ENV-002 — DashScope Plus embedding 额度耗尽

- **状态**：运维 + 待讨论 / P1  
- **PRD**：F-006 论文 RAG  
- **默认模型**：`tongyi-embedding-vision-plus-2026-03-06`（`qwen-embedding-vision-plus`）  
- **实测**：

  | 模型 | 结果 |
  |---|---|
  | `tongyi-embedding-vision-plus-2026-03-06` | 403，免费额度耗尽 |
  | `tongyi-embedding-vision-flash-2026-03-06` | 403，同样额度问题 |
  | `tongyi-embedding-vision-flash` | 成功，768 维 |

- **运维动作**：百炼控制台关闭「仅使用免费额度」或给 Plus 充值。  
- **待讨论**：见 EMB-002 / EMB-003。不想充值时可把默认路由改到 Flash。

### ENV-003 — Kimi key 有效，网关温度不合法

- **状态**：待修复 / P1  
- **PRD**：F-012 vision  
- **现象**：`GET /v1/models` 成功，账号可见 `kimi-k2.6`、`kimi-k3`、`kimi-k2.7-code`、`kimi-k2.7-code-highspeed`。  
  聊天在 `temperature=0.2` 时返回：`invalid temperature: only 1 is allowed for this model`。  
  `temperature=1` 时 `kimi-k2.6` 可通。  
- **配置**：`model_profiles.json` → `kimi-vision.default_temperature = 0.2`。`ModelGateway.complete()` 会把该值发给 LiteLLM。  
- **附带**：该账号 RPM=3，容易 429；这是配额不是密钥过期。  
- **待讨论**：温度改为 `1` 是否足够；thinking 默认开启时小 `max_tokens` 同样可能空正文（与 GW-002 同类）。

### ENV-004 — 目前可用、不必换的项

- **状态**：记录  
- `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL`：可用。`GET /models` 返回 `deepseek-flash`、`deepseek-v4-pro`。  
- `OPENAI_API_KEY` / `OPENAI_BASE_URL`：与 DeepSeek 同一套，给上游 OpenAI 兼容库用。  
- `TAVILY_API_KEY`：可用。Researcher 套餐，核查时用量 0/1000。  
- `WEB_SEARCH_RETRIEVER=tavily`：与 Tavily 对齐。  
- 本地 SQLite / runtime / CORS：正常。  
- 本地覆盖（不是过期）：`DEFAULT_ALLOW_WEB_SEARCH=true`（模板默认 false）、`MODEL_CALL_TIMEOUT_SECONDS=120`（模板 30）。

---

## 3. B 组：GitHub 发现与摄取质量

证据来源：`runtime/mo.db`（22 任务、34 份计划、317 条 `github_search` 候选、28 张 RepoCard）。  
因 token 失效 + 匿名限额耗尽，**没有**对这批仓做完整在线复检；下列仓库名来自历史计划快照。

发现链路（本分支，发现质量；不含 ING-001 摄取）：

```text
goal + repo_urls
  → 正则抽取 GitHub URL / owner/repo
  → LLM DiscoveryBrief（意图 + 著名仓召回 + 最多 3 条补漏查询）
  → resolve / search_by_name 落实召回（未解析成功则丢；自动发现仍受 stars>=200）
  → adapter.search(fill_in_queries)（stars:>=200 + sort=stars）
  → URL 去重、同名去镜像、丢掉名为 .github 的仓
  → 结构过滤（GET contents + languages；跳过 user_seed；API 失败则保留）
  → LLM keep/drop 重排（跳过 user_seed 与 RAG builtins）
  → 合并 seed、RAG builtins，截断 max_candidates
  → PlanMode 勾选 1–5 个后才克隆（R-001）
```

自动发现硬门槛：`REPO_DISCOVERY_MIN_STARS=200`（查询限定符 + 事后过滤）。用户手动提供的 seed URL 豁免星级与结构过滤。不做政治/广告黑名单。

`GITHUB_TOKEN` 只提高限额，**不参与质量筛选**。失效 token 不会回退匿名（见 ENV-001）。

### DISC-001 — 无质量门，1 星作业仓可进候选并被选中

- **状态**：待讨论 / P0  
- **PRD**：F-015  
- **证据**：任务 `fd42096f`（2026-06-21）  
  目标：「RAG 架构调研：对比 LangChain、LlamaIndex、Haystack …」  
  自动发现并最终执行的仓库：

  | 仓库 | 当时 stars | 摄取规模 |
  |---|---|---|
  | `Axionis47/ai-transformation-agent` | 1 | 146 文件 / 160k tokens |
  | `surpradhan/rag-benchmark` | 1 | 50 文件 / 143k tokens |
  | `AkiTheMemeGod/DomainSmith` | 1 | 27 文件 / 12k tokens |

  同批候选还有 0 星仓：`GSYAtools/DSRAG-inferential-control`、`wahabrepos/RAG_medical`、`Altaf-SuperCool/GenAI-RAG-Pipeline` 等。  
- **对照**：后续同目标任务（如 `098bb964`）因 RAG 内置候选命中，才回到 LangChain / LlamaIndex / Haystack。说明内置白名单能救模板任务，救不了「目标里点了框架名、但查询词漂了」的搜索。  
- **已落地（2026-09-19）**：`REPO_DISCOVERY_MIN_STARS=200`。搜索查询拼接 `stars:>=200`，返回后再丢弃低于阈值的条目。用户手动提供的 seed URL 不走该门槛。  
- **本分支已落地（发现质量，非摄取）**：点名抽取、著名仓召回解析、最多 3 条关键词补漏、同名去镜像、结构过滤、keep/drop。200 星仍去不掉「高星但像工程」的跑题仓，改由 keep/drop 处理。ING-001 浅摄取不在本切片。

### DISC-002 — LLM 重排可把垃圾仓打满 1.0

- **状态**：部分已修 / P1  
- **代码**：`workflows/nodes/repo_discovery.py` 的 `_rerank()`。  
- **证据**：`fd42096f` 三个 1 星仓均为 `relevance_score=1.0`、`selected=True`。热度排序被模型分抵消。  
- **本分支已落地**：重排改为 `{index, keep, score, label, reason}`。`keep=false` 从候选列表删除（不另开第二列表）。`user_seed`、用户 `repo_urls`、RAG 内置三件套 URL 不删。无有效解析、或 ≥3 条 `keep=true` 且分数全为 `1.0` 时回退 stars 归一化且不删除。Prompt 只用 name/description/language，不做政治分类。  
- **仍未做**：不融合历史推送；不设最低分才允许勾选。1 星仓主要由 DISC-001 星级门槛拦截。ING-001 浅摄取不在本切片。

### DISC-003 — 跑题与不合规候选

- **状态**：部分已修 / P1  
- **证据**：任务 `66e57add`（调研聊天智能体框架）候选中出现：
  - `cirosantilli/china-dictatorship`：政治宣传仓，与框架无关
  - `2noise/ChatTTS`：语音合成
  - `python-telegram-bot/python-telegram-bot`：即时通讯 SDK
  - `isaccanedo/lobe-chat`：多次出现的低星拷贝/镜像嫌疑
- **说明**：旧链路 URL 合法即入列。PlanMode 理论上可让用户不选，但列表已被污染，误选会进 ExecuteMode。  
- **本分支已落地**：发现改为六拍——点名抽取 → DiscoveryBrief（著名仓召回 + 最多 3 条补漏查询）→ GitHub 精确解析（编造的 `owner/repo` 解析失败即丢）→ 补漏搜索仍带 `stars:>=200` → 同名去镜像、丢掉名为 `.github` 的仓 → 根目录 Contents/Languages 结构过滤非工程仓（失败则保留）→ keep/drop 重排。不维护政治/广告黑名单。用户 seed URL 豁免星级与结构过滤。  
- **仍未做**：高星、结构像工程、但主题跑偏的仓仍依赖 keep/drop，无法 100% 拦截。ING-001 摄取不对等不在本切片。

### DISC-004 — 「乱码」主要是描述截断，不是错误解码

- **状态**：记录 / 已有 FIX-002  
- **历史**：GitHub `description` 过长曾撑爆 UI。后端已截 240 字，前端 `line-clamp-2`。  
- **本次**：历史候选里大量「乱码感」来自 emoji（如 🌊🧠）和中英文被截在句中，不是 UTF-8 误解码。  
- **待讨论**：是否对 description 做 emoji 剥离/规范化，避免再被看成乱码。不必作为 P0。

### DISC-005 — 真实发现 Brief JSON 失败（已定位，不是格式不守）

- **状态**：待修复 / P0  
- **证据**：`scripts/live_repo_discovery.py --diagnose-brief` → `runtime/live_brief_diagnose.json`（2026-09-19）。三个失败目标（Rust 异步、聊天智能体、图像识别）生产路径三次相同。  
- **生产调用**：`gateway.select(need_json=True)` → profile `deepseek-reasoning`（`deepseek-v4-pro`，`reasoning_effort=high`）+ `json_mode=True` + `max_tokens=1024`。  
- **实测**：`finish_reason=length`，`reasoning_tokens=1024`，`content_len=0`。网关抛 `ModelCallError` / `output_limit` / `model returned an empty response`。**没有进入 `json.loads` / Pydantic。**  
- **对照**（同一套现用提示词）：关 thinking 后三次都得到完整 JSON 且 Pydantic 通过。只补官网 EXAMPLE、thinking 仍开，会得到半截 JSON 或仍为空。  
- **官网**：JSON Output 要求 `response_format=json_object`、prompt 含 `json` 与样例、`max_tokens` 足够；Thinking 文档写明 `max_tokens` **包含思维链**，默认 thinking=on、effort=high。  
- **结论**：主因是「推理 profile + 高 effort + 1024 上限」把额度用在 CoT 上，不是模型拒绝 schema。提示词缺 EXAMPLE 是次要风险。  
- **职责**：发现拍应自己决定是否关 thinking、以及 JSON 调用的 `max_tokens`。网关现状见 GW-002 / GW-008：调用方目前传不进 `thinking`。  
- **待修复**：发现侧不要用会强制 high-effort 的 profile 做短 JSON；或提高 `max_tokens`；失败时 `discovery_note` 写明「结构化输出被截断/为空」，不要静默把整句中文当 GitHub 查询。

### ING-001 — 巨仓 checkout 失败后浅摄取，对比数据不对等

- **状态**：待讨论 / P0  
- **PRD**：F-004 / R-003  
- **证据**：同一对比任务中 RepoCard 摘要：

  | 仓库 | 实际摄入 |
  |---|---|
  | LangChain | 完整树，约 2700 文件 / 2.3M tokens |
  | Haystack | 完整树，约 3500 文件 / 4.1M tokens |
  | LlamaIndex | **反复** `Raw GitHub fallback ingest`：只剩 `LICENSE` + `README.md` + `pyproject.toml` |

- **后果**：对比矩阵、可复现性、报告是在「一个仓有完整代码、另一个只有 README」上做的。这是「数据混乱」的主因之一。  
- **代码**：`gitingest_adapter.py` 在路径过长/checkout 失败后走 raw fallback。Windows 长路径虽已开 `core.longpaths`，LlamaIndex 仍失败。  
- **待讨论**：浅摄取是否应标记 `pending`/降低证据强度、禁止与完整仓做对等推荐、或对大仓默认 lightweight include。

### ING-002 — 摄取白名单过宽导致文件膨胀

- **状态**：待讨论 / P1  
- **配置**：根 `.env` 的 `REPO_INGEST_INCLUDE_PATTERNS` 含 `*.py,*.js,*.ts,*.md,*.json,...`，`REPO_INGEST_MAX_BYTES=200000000`。  
- **证据**：Haystack 一次 3500+ 文件 / 4M tokens；RepoCard `entrypoints` 常变成一串 `__init__.py`。  
- **已有**：FIX-003 修过 `.md` 误写成非 glob；另有 lightweight include 仅在超时/超体积时启用。  
- **待讨论**：默认是否改为 README/docs/pyproject/examples；巨仓是否默认 lightweight。

---

## 4. D 组：Embedding 职责与更换面

### EMB-001 — 只服务论文 RAG，不动代码检索

- **状态**：记录  
- **路径**：

  ```text
  论文/PDF → PaperQAAdapter → DashScopeEmbeddingModel → runtime/indexes/paper/<task_id>/
  仓库代码 → gitingest → Chroma TaskVectorStore（本地默认 MiniLM）→ runtime/indexes/<task_id>/
  ```

- **结论**：改 Qwen embedding **不会**影响 PlanMode、DeepSeek 报告、Agent 对话、仓库语义搜索。  
- **解析**：`PaperQAAdapter._resolve_embedding_model()` 读 `default_routes.embedding`，**不**走 `gateway.complete()`。`QWEN_BASE_URL` 几乎未用于这条调用；URL 写死在 `dashscope_embedding.py` 的 multimodal 端点。  
- **`_meta.dimension`**：`ModelProfile` 未声明该字段，JSON 里的 `_meta` 会被丢掉。实际维度来自 adapter 内 `_MODEL_DIMENSIONS`。

### EMB-002 — Plus 调用失败不会降级

- **状态**：待讨论 / P1  
- **代码**：仅当 profile 缺失或没有 `QWEN_API_KEY` 时才用 `sparse` 关键词检索。key 在、API 403 时 `aadd` 失败，论文节点空结果，**不会**改用 Flash。  
- **待讨论**：403/额度错误是否降级 Flash 或 sparse，并在证据里标 pending。

### EMB-003 — 更换 embedding 要动的文件，以及备选

- **状态**：待讨论 / P2  
- **论文是文本 chunk**，多模态 vision embedding 过剩。

更换层级：

| 层级 | 改动 | 索引 |
|---|---|---|
| 同厂商换模型名（如切到已通的 `tongyi-embedding-vision-flash`） | `model_profiles.json` 的 `default_routes.embedding` 或 `model_name`；必要时补 `_MODEL_DIMENSIONS` | 维度变化必须重建 `runtime/indexes/paper/` |
| 百炼文本向量 `text-embedding-v4` | 新/扩 adapter（OpenAI 兼容 `/embeddings`，不是 multimodal REST） | 重建 paper index |
| 外厂或本地 BGE | 新 adapter + 新 `api_key_env` + `.env.example` | 重建 paper index |

备选（待拍板，不实施）：

| 方案 | 优点 | 代价 |
|---|---|---|
| `tongyi-embedding-vision-flash` | 现有路径可用，key 已通 | 仍是多模态接口；768 维 |
| `text-embedding-v4` | 文本专用、更长上下文、更便宜，同一把 Qwen key | 要改 API 形态 |
| 本地 BGE-M3 / bge-small | 论文检索不扣费 | Windows 部署成本 |
| OpenAI `text-embedding-3-small` | 生态成熟 | 多一套账单 |

**不要**为换 embedding 去改 Chroma 代码检索。

---

## 5. C 组：ModelGateway 工作逻辑（供判断修改方向）

业务代码原则上不写死模型名。例外：读者报告按逻辑路由名取 profile；PaperQA embedding 按 `default_routes.embedding` 旁路。

```text
业务节点
  → ModelGateway.select(need_*) 或 default_routes[逻辑名]
  → ProfileStore（model_profiles.json + env）
  → LiteLLM（deepseek/... 或 moonshot/...）
```

当前 profile：

| id | 上游 `model_name` | 能力标签 | 意图 |
|---|---|---|---|
| `deepseek-reasoning` | `deepseek-v4-pro` | reasoning + json + tools | 规划/推理/主编 |
| `deepseek-flash` | `deepseek-v4-flash` | json + tools，无 vision/reasoning | 摘要/报告小节 |
| `kimi-vision` | `kimi-k2.6` | vision + video | 看图 |
| `qwen-embedding-vision-plus` | DashScope plus | 不走 chat | 论文向量（默认） |
| `qwen-embedding-vision-flash` | DashScope flash | 不走 chat | 未默认使用 |

### 两条选路（容易误判）

**路 A — 能力选择（大多数节点）**

```python
profile = gateway.select(need_reasoning=True, need_json=True)
```

规则：指定 `profile_id` 则校验能力；否则把 `default_routes` **值**按 JSON 顺序去重当优先队列，第一个满足 `need_*` 的获胜。

当前优先队列：`deepseek-reasoning` → `deepseek-flash` → `kimi-vision` → qwen embedding。

因此 `need_json=True`（不要 reasoning）**仍会选 Pro**，因为 Pro 排在前面且也有 json_mode。  
`summarize` / `classify` 路由名对 RepoCard、PlanMode 等日常节点 **几乎无约束**。

使用者：PlanMode 查询生成与重排、RepoCard、code_understanding、comparison、reproducibility、Agent skill/tool、preflight。

**路 B — 逻辑路由名（读者报告）**

`reader_report_llm.py` 用 `default_routes.get("report_outline")` 等。  
`report_outline` / `report_section` / `report_grounding` / `report_pedagogy` 走 Flash；`report_editor` 走 Pro。  
这是 Flash 被稳定用到的主路径。

**路 C — embedding 旁路**：见 EMB-001。

### 一次 `complete()` 内部

1. `api_key_env` / `base_url_env` 从环境变量取值。  
2. LiteLLM 模型串：`{provider}/{model_name}`，如 `deepseek/deepseek-v4-flash`。  
3. 可传 temperature、`reasoning_effort`、`response_format=json_object`。  
4. **不传** DeepSeek `thinking: {type: disabled}`。  
5. 超时/限流/连接失败可重试；鉴权/400/模型不存在不重试。  
6. 只取 `message.content`；`reasoning_content` 丢弃。  
7. Preflight 只检查 reasoning+json、json、对应 key、git。不测 embedding、Kimi，不发真实 ping。  
8. `POST /api/models/test`：对选中 profile 发 `ping`，`max_tokens=1`。

### 网关 vs 功能职责（设计边界）

网关是统一入口，不是业务策略层。

| 归网关 | 归调用功能（如 RepoDiscovery） |
|---|---|
| 读 `model_profiles.json` + env，解析 key/base_url | 写提示词、要不要 JSON、schema 校验 |
| `select(need_*)` 按能力选 profile | 选 `need_json` / `need_reasoning` 等能力意图 |
| 组 LiteLLM 请求、超时重试、错误码脱敏 | 本拍的 `max_tokens`、温度覆盖、是否关 thinking |
| 把上游响应收成字符串 / tool turn | 解析 JSON、降级策略、写给用户看的 note |

**当前缺口（GW-008）**：`complete()` 只从 **profile** 读 `reasoning_effort`，不接受本拍传入 `thinking` / effort。发现即使想关 thinking，入口也传不进去。

### GW-001 — Flash 规范名是 `deepseek-flash`

- **状态**：待修复 / P1  
- **官方**（2026-09-10）：V4.1 Flash 的 API 名为 **`deepseek-flash`**。`deepseek-v4-flash` / `deepseek-v4-flash-vision-exp` 是临时别名，请求已被路由到 V4.1 Flash。  
- **`deepseek-v4.1-flash` 不是合法名**，实测 400。  
- **实测** `GET /models`：仅 `deepseek-flash`、`deepseek-v4-pro`。  
  请求 `deepseek-v4-flash` 成功，响应 `model=deepseek-flash`。  
- **`deepseek-v4-pro` 仍是独立模型**，没有被切到 Flash。reasoning profile 可暂留 Pro。  
- LiteLLM 1.88.1 已认识 `deepseek/deepseek-flash` 与别名。  
- **待讨论**：名片 `model_name` 是否改为 `deepseek-flash`；别名可保留多久。

### GW-002 — 默认 thinking 与「非推理」标签冲突

- **状态**：待修复 / P0  
- **官方**：Flash/Pro 默认 thinking=on、effort=high。关闭需 `thinking: {type: disabled}` 或 `reasoning_effort: none`。thinking 模式下 temperature 被忽略。`max_tokens` **计入思维链**。  
- **配置**：`deepseek-flash` profile `reasoning: false`，网关不发 thinking 开关。`deepseek-reasoning` 名片带 `reasoning_effort: high`，网关会原样转发给 LiteLLM。  
- **实测（小 max_tokens）**：默认 thinking + `max_tokens=1` 或 8 → `content` 空、token 全进 `reasoning_content` → 网关判空响应失败。  
- **实测（发现 Brief，2026-09-19）**：`need_json=True` 选中 Pro + `reasoning_effort=high` + `max_tokens=1024` → `finish_reason=length`，1024 token 全是 reasoning，`content` 空。关 thinking 后同一提示词 JSON 合法。见 DISC-005。  
- **网关具体行为**：只把 `message.content` 当成功正文；`content` 空且 `finish_reason=length` → `ModelCallError(output_limit)`。不读 `reasoning_content`。  
- **影响**：发现 Brief/重排、读者报告小节、`/models/test`、任何「thinking 开着 + max_tokens 偏小」的调用。  
- **待讨论**：网关是否只做透传（调用方传 thinking/effort）；还是对 `json_mode=True` 默认关 thinking。按产品设计，策略应归调用功能，网关至少要允许传入。

### GW-003 — 模型探测误报

- **状态**：待修复 / P1  
- **代码**：`ModelGateway.test_profile()` → `complete(..., max_tokens=1)`。  
- **后果**：密钥有效也会被判失败。  
- **待讨论**：关 thinking 再探测，或提高 `max_tokens`，或把仅有 reasoning 的响应视为连通成功。

### GW-004 — `default_routes` 名字对路 A 几乎无约束

- **状态**：记录 / 若要让日常节点用 Flash 则升级为待讨论  
- **含义**：改 `summarize` 指向的 profile，不会让 `select(need_json=True)` 改选 Flash。  
- **若目标是「摘要走 Flash、规划走 Pro」**：要改调用方 `need_*`，或改 `select()` 优先规则，不能只改 JSON 路由名。

### GW-005 — V4.1 Flash 已有视觉，名片未更新

- **状态**：待讨论 / P2  
- LiteLLM 元数据：`deepseek-flash` `supports_vision=True`。profile 仍 `vision: false`，vision 路由仍是 Kimi。  
- **待讨论**：vision 继续 Kimi，或 Flash 兼视觉；兼视觉则 Kimi 温度/RPM 问题优先级下降。

### GW-006 — 上游 adapter 硬编码旧模型名

- **状态**：待修复 / P2  
- `gpt_researcher_adapter.py`：`FAST_LLM=deepseek:deepseek-v4-flash`，`SMART_LLM`/`STRATEGIC_LLM=deepseek:deepseek-v4-pro`。  
- `paperqa_adapter.py`：LiteLLM 元数据按 `deepseek-v4-*` 注册，且仅当名字含 `deepseek-v4` 才给 1M 窗口。改成 `deepseek-flash` 后这段匹配会失效。  
- `_register_deepseek_v4_models()` 把 Flash 写成 `supports_vision: False`；若 key 已在 LiteLLM 中则不会覆盖。

### GW-007 — LiteLLM 关 thinking 不可靠

- **状态**：记录 / 与 GW-002 一起修  
- 实测：经 LiteLLM 传 `reasoning_effort=none` 仍出 reasoning、正文为空。  
- 关 thinking 需 `extra_body` / 顶层 `thinking`。当前 `gateway.py` 无此字段。

### GW-008 — `complete()` 不接受本拍的 thinking / effort

- **状态**：待讨论 / P1  
- **设计意图**：网关是统一入口；thinking 开不开、effort 多高，应由**本次功能调用**决定，而不是网关替业务猜。  
- **现状**：`complete()` 可传 `json_mode`、`max_tokens`、`temperature`；`reasoning_effort` 只来自 profile；没有 `thinking` 参数。发现侧即使知道该关 thinking，也传不进去。  
- **与 DISC-005 的关系**：失败是「发现选了 high-effort profile + 1024」和「网关无法覆盖 thinking」叠在一起。修法二选一或都做：发现改选非推理 profile / 加大 `max_tokens` / 关 thinking；网关增加可选透传。  
- **待讨论**：在 `complete(..., thinking=..., reasoning_effort=...)` 增加可选覆盖，还是为 JSON 拍单独建一张无 reasoning_effort 的名片。

---

## 6. 明确不是「密钥过期」的项

| 现象 | 实际原因 |
|---|---|
| 候选列表像乱码 | 长 description + emoji + 截断（FIX-002 已部分处理） |
| 对比数据乱 | LlamaIndex 浅摄取 vs LangChain 全量（ING-001） |
| 文件特别多 | 白名单过宽（ING-002） |
| 搜出作业仓 | 无质量门 + LLM 重排（DISC-001/002） |
| `/models/test` 失败 | thinking 吃光 `max_tokens=1`（GW-003） |
| 真实发现 Brief 空、非 RAG 主题搜不到仓 | thinking 吃光 `max_tokens=1024`，content 空（DISC-005），不是密钥或 200 星门槛 |
| Kimi 调用失败 | 温度不是 1（ENV-003），不是 key 过期 |
| 论文 RAG 空 | Plus 403 且不降级（ENV-002 + EMB-002） |

---

## 7. 修复时不要违反的边界

- 不硬编码模型名、base_url、API key（名片与 env 除外）。  
- 不绕过 PlanMode：发现结果必须仍经用户确认再克隆。  
- 高风险动作（付费 API、克隆、安装）保持 `requires_approval`。  
- 非 pending 的 claim 仍要有 `evidence_ids`；浅摄取仓不得变成「已完整复现」类 fact。  
- 对外错误不泄露 key、token、绝对路径、堆栈。  
- 单测 mock 上游；真网探测保持显式 opt-in。

---

## 8. 讨论记录（后续填写）

| 日期 | ID | 决议 | 是否已开修复切片 |
|---|---|---|---|
| 2026-09-19 | DISC-001 | 自动发现硬门槛 200 stars，写入 `REPO_DISCOVERY_MIN_STARS`；用户 seed URL 豁免。查询侧拼接 `stars:>=200` 并做事后过滤。 | 是：adapter + env |
| 2026-09-19 | DISC-002 / 查询模板 | 不先改提示词。改为「先理解需求 → 召回著名仓 → 再补关键词搜索」。待方案拍板。 | 否 |
| 2026-09-19 | DISC-003 | 镜像/宣传仓拟用仓库根目录结构（GitHub Contents/Languages，不克隆）做非工程过滤。待方案拍板。 | 否 |
| 2026-09-19 | DISC-002 | 本分支落地 keep/drop 重排：`keep=false` 删除跑题仓；user_seed 与 RAG 内置 URL 不删；非法 JSON / `keep=true` 全 1.0 回退 stars。 | 是：发现质量六拍 |
| 2026-09-19 | DISC-003 | 本分支落地点名抽取 + 著名仓召回解析 + 同名去镜像 + 根目录结构过滤（不克隆）。不做政治黑名单。ING-001 不在本切片。 | 是：发现质量六拍 |
| 2026-09-19 | DISC-005 / GW-002 / GW-008 | 真实探测：Brief 失败不是 JSON schema，是 Pro+high-effort 下 1024 token 全进 thinking、content 空。网关只读 content 且不接受调用方 thinking。发现拍应自管 effort/max_tokens；网关至少要能透传。 | 否（仅记录） |

讨论时建议每次只拍一条或一个紧密相关组（例如 GW-001～003 可一起定）。拍板后再改代码。
