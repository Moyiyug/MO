# RepoDiscovery 质量提升 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

执行时把本计划同步到 `docs/superpowers/plans/2026-09-19-repo-discovery-quality.md`（plan mode 只能写本文件）。

**Goal:** 把仓库自动发现从「LLM 生成关键词 → GitHub 搜 → 打分」改成「先理解需求并召回著名仓，再少量关键词补漏，再用根目录结构丢掉非工程仓」，并保留已落地的 200 星硬门槛与 PlanMode 用户勾选。

**Architecture:** 发现仍只读 GitHub 公开元数据，不克隆。`discover_candidates` 编排六拍：抽取用户点名 → 一次 LLM 出 `DiscoveryBrief` → 精确解析召回仓 → 2～3 条关键词补漏（继续 `stars:>=200` + `sort=stars`）→ 同名去镜像与结构过滤 → keep/drop 重排。用户 seed URL 豁免星级与结构过滤。

**Tech Stack:** Python 3.13, FastAPI, Pydantic 2, httpx, pytest/respx, 现有 ModelGateway 与 GitHub Search adapter。

**Spec:** 会话结论 + `docs/MO_环境配置与网关核查.md`（DISC-001/002/003）。PRD F-015 / R-001 / R-002。

## Global Constraints

- R-001：发现结果必须仍经 PlanMode 用户确认后才克隆；本改动不得自动进入 ExecuteMode。
- F-015：发现阶段只读公开元数据（Search / repos / contents / languages），禁止 gitingest、禁止拉 blob 内容做审核。
- 不硬编码模型名、base_url、API key；GitHub token 仍只从 `GITHUB_TOKEN` 读。
- 不维护政治/广告关键词黑名单；非工程判断只用仓库结构与语言占比。
- LLM 不得编造 `owner/repo`。没有 GitHub 解析成功的召回项直接丢弃。
- 测试 mock httpx 与 ModelGateway，禁止真实联网、禁止扣费。
- 前端不引入第二套状态体系；最多扩展 `DiscoveredBy` 联合类型与文案。
- 用户手动提供的 `repo_urls` 不受 `REPO_DISCOVERY_MIN_STARS` 和结构过滤约束。
- 已落地的 `REPO_DISCOVERY_MIN_STARS=200`（查询拼接 + 事后过滤）必须保留。

## Locked decisions（用户认可思路后的默认拍板）

| 点 | 决议 |
|---|---|
| 星级门槛 | 自动发现（关键词命中 + 模型召回解析）硬门槛 200。仅用户粘贴/创建时填写的 URL 豁免。 |
| 著名仓召回不足 200 星 | **丢掉**。不因为模型点名而破例。 |
| 结构过滤 | **直接从候选列表删除**，不增加「疑似非工程」第二列表。`discovery_note` 可写「已过滤 N 个非工程仓」。 |
| LLM 次数 | 理解 + 召回 + 补漏查询 **合并为一次** JSON（`DiscoveryBrief`）。重排仍为第二次调用。 |
| 关键词搜索 | 降级为补漏，最多 3 条，由 brief 给出；限定符仍由 adapter 拼接。 |
| RAG 内置三件套 | 保留，作为 `rag_framework_comparison` 模板保底，排在召回仓之前或与之去重。 |
| 镜像 | 同一 `repo` 名（忽略大小写、忽略 owner）只保留 stars 最高者。 |
| 失败降级 | GitHub 失败 → 仅 seed（现有行为）。Brief JSON 失败 → 回退「goal 截断当查询」+ 现有 search。结构 API 失败 → **保留该仓**（不因检查失败清空列表）。重排全 1.0 或非法 JSON → stars 归一化。 |

## Target pipeline

```text
goal + repo_urls
  → 正则抽取 GitHub URL / owner/repo（拍 3）
  → LLM DiscoveryBrief（拍 1+2+补漏词）
  → resolve 召回与点名（GET /repos 或 in:name 搜索）
  → adapter.search(fill_in_queries)（已含 stars:>=200）
  → URL 去重、同名去镜像、丢掉名为 .github 的仓
  → 结构过滤（GET contents + languages；跳过 user_seed）
  → LLM keep/drop 重排（跳过 user_seed 与 RAG builtins）
  → 合并 seed、builtins，截断 max_candidates
  → PlanMode 勾选
```

## File map

| 文件 | 职责 |
|---|---|
| `apps/api/mo_api/models/repo_discovery.py` | `DiscoveredBy` 增加 `model_recall`；新增 `DiscoveryBrief` / `RecalledProject` / `RepoStructure` |
| `apps/api/mo_api/adapters/repo_discovery/github_search_adapter.py` | 新增 `resolve_repo`、`search_by_name`、`inspect_structure`；复用现有 headers/token |
| `apps/api/mo_api/adapters/repo_discovery/base.py` | 抽象方法或可选 mixin：测试 fake adapter 要实现 resolve/inspect |
| `apps/api/mo_api/workflows/nodes/repo_discovery_brief.py` | 正则点名抽取 + LLM brief |
| `apps/api/mo_api/workflows/nodes/repo_discovery_structure.py` | `is_engineering_repo(structure) -> bool` |
| `apps/api/mo_api/workflows/nodes/repo_discovery.py` | 编排六拍；替换 `_generate_queries`；改造 `_rerank` |
| `apps/api/mo_api/tests/unit/test_github_search_adapter.py` | resolve/inspect/min-stars 已有，补新方法 |
| `apps/api/mo_api/tests/unit/test_repo_discovery_brief.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_repo_discovery_structure.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_repo_discovery_node.py` | 编排与降级 |
| `apps/web/src/types/repoDiscovery.ts` | `DiscoveredBy` 增加 `model_recall` |
| `docs/context/MO_Backend.md` | 发现流程说明 |
| `docs/MO_环境配置与网关核查.md` | 把 DISC-002/003 标为计划中 |

**不改：** ingest、Chroma、ModelGateway thinking、Kimi 温度、embedding。ING-001 浅摄取不在本计划。

---

### Task 1: 扩展发现数据模型

**Files:**
- Modify: `apps/api/mo_api/models/repo_discovery.py`
- Modify: `apps/web/src/types/repoDiscovery.ts`
- Test: `apps/api/mo_api/tests/unit/test_repo_discovery_models.py`（新建，薄）

**Interfaces:**
- `DiscoveredBy = Literal["github_search", "user_seed", "model_recall"]`
- `RecalledProject(brand_name: str, owner_repo: str | None, reason: str, confidence: Literal["high","medium"])`
- `DiscoveryBrief(intent: Literal["named_repo","framework_comparison","algorithm_survey","tooling","other"], domain: str, named_in_user_text: list[str], recalled: list[RecalledProject], fill_in_queries: list[str])`
- `RepoStructure(owner: str, repo: str, language: str | None, languages: dict[str, int], root_names: list[str], size_kb: int, fork: bool, archived: bool)`
- Brief 校验：`recalled` 最多 8 条；`fill_in_queries` 最多 3 条、每条去掉 `stars:`/`fork:`/`org:` 限定符（清洗函数放 brief 模块，本任务只定 schema）

- [ ] **Step 1: 写模型单测**

```python
from pydantic import ValidationError
from mo_api.models.repo_discovery import DiscoveryBrief, RepoCandidate

def test_discovered_by_accepts_model_recall():
    c = RepoCandidate(
        repo_url="https://github.com/ultralytics/ultralytics",
        repo_name="ultralytics/ultralytics",
        discovered_by="model_recall",
    )
    assert c.discovered_by == "model_recall"

def test_brief_rejects_too_many_queries():
    with pytest.raises(ValidationError):
        DiscoveryBrief(
            intent="algorithm_survey",
            domain="cv",
            named_in_user_text=[],
            recalled=[],
            fill_in_queries=["a", "b", "c", "d"],
        )
```

- [ ] **Step 2: 实现 schema（Field max_length / max_items）**
- [ ] **Step 3: 前端 `DiscoveredBy` 同步为 `'github_search' | 'user_seed' | 'model_recall'`**
- [ ] **Step 4: 跑单测通过**

---

### Task 2: GitHub adapter 增加精确解析与结构探查

**Files:**
- Modify: `apps/api/mo_api/adapters/repo_discovery/base.py`
- Modify: `apps/api/mo_api/adapters/repo_discovery/github_search_adapter.py`
- Modify: `apps/api/mo_api/tests/unit/test_github_search_adapter.py`

**Interfaces:**
- `GitHubSearchAdapter.resolve_repo(full_name: str) -> RepoCandidate | None`  
  `GET /repos/{owner}/{repo}`；404 → None；其它 HTTP 错误 → `RepoDiscoveryError`（脱敏）。返回候选 `discovered_by` 由调用方设置，adapter 默认 `github_search`。
- `GitHubSearchAdapter.search_by_name(brand: str, *, limit: int = 3) -> list[RepoCandidate]`  
  `q="{brand} in:name"` + 现有 `apply_min_stars_qualifier` + `sort=stars`。
- `GitHubSearchAdapter.inspect_structure(full_name: str) -> RepoStructure | None`  
  并行或顺序：`GET /repos/{owner}/{repo}`（若 resolve 已有可复用）、`GET /contents/`、`GET /languages`。contents 非目录 404 → None。失败返回 None 而非抛（结构检查降级）。
- Fake adapter 测试替身必须实现这三项，默认：resolve 按名字命中内存表，inspect 返回带 `pyproject.toml` 的工程结构。

- [ ] **Step 1: respx 单测**

```python
@respx.mock
async def test_resolve_repo_maps_github_payload():
    respx.get("https://api.github.com/repos/ultralytics/ultralytics").mock(
        return_value=httpx.Response(200, json=_item("ultralytics/ultralytics", 30000))
    )
    got = await GitHubSearchAdapter().resolve_repo("ultralytics/ultralytics")
    assert got is not None
    assert got.stars == 30000

@respx.mock
async def test_resolve_repo_404_returns_none():
    respx.get("https://api.github.com/repos/no/such").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    assert await GitHubSearchAdapter().resolve_repo("no/such") is None

@respx.mock
async def test_inspect_structure_lists_root_names():
    respx.get("https://api.github.com/repos/o/r").mock(
        return_value=httpx.Response(200, json=_item("o/r", 500, lang="Python"))
    )
    respx.get("https://api.github.com/repos/o/r/contents/").mock(
        return_value=httpx.Response(200, json=[{"name": "pyproject.toml", "type": "file"}])
    )
    respx.get("https://api.github.com/repos/o/r/languages").mock(
        return_value=httpx.Response(200, json={"Python": 1000})
    )
    struct = await GitHubSearchAdapter().inspect_structure("o/r")
    assert struct is not None
    assert "pyproject.toml" in struct.root_names
```

- [ ] **Step 2: 实现三个方法；`full_name` 校验 `^[^/]+/[^/]+$`，非法返回 None**
- [ ] **Step 3: 跑 `pytest apps/api/mo_api/tests/unit/test_github_search_adapter.py -q` 全绿**

---

### Task 3: 用户点名抽取 + DiscoveryBrief LLM

**Files:**
- Create: `apps/api/mo_api/workflows/nodes/repo_discovery_brief.py`
- Test: `apps/api/mo_api/tests/unit/test_repo_discovery_brief.py`

**Interfaces:**
- `extract_named_repos(text: str) -> list[str]` 返回规范化 `owner/repo`（小写 owner 保持 GitHub 大小写：用正则捕获原样，去掉 `.git`）
  - `https://github.com/Owner/Repo` 与 `https://github.com/Owner/Repo.git`
  - 独立 token `Owner/Repo`（两边符合 GitHub 名：字母数字、`.`、`_`、`-`；owner 不以 `-` 开头）
  - 不去重 URL 路径里的 `tree/` 段：用现有 `is_valid_github_repo_url` 思路，只取 owner/repo
- `sanitize_fill_in_query(q: str) -> str`：删掉 `stars:` / `fork:` / `archived:` / `org:` / `user:` 片段
- `async def generate_discovery_brief(goal: str, gateway: ModelGateway) -> DiscoveryBrief | None`  
  `gateway.select(need_json=True)` + `complete(..., json_mode=True, max_tokens=1024)`。失败或校验失败返回 None。

**Prompt（必须用这段，不要再发明「只吐关键词数组」）：**

```text
You help a research assistant pick GitHub software projects.
Return ONLY JSON with keys:
  intent: named_repo | framework_comparison | algorithm_survey | tooling | other
  domain: short English domain label
  named_in_user_text: GitHub owner/repo or brand names the user already mentioned
  recalled: up to 8 well-known open-source projects a researcher would actually open
            for this goal. Each item: {brand_name, owner_repo or null, reason, confidence}
            confidence is high or medium. Do NOT invent owner_repo if unsure — use null.
            Prefer canonical upstream repos, not tutorials, awesome-lists, or homework.
  fill_in_queries: 2 or 3 short English GitHub keyword queries to find projects you
            did not recall. No qualifiers (no stars:, fork:, org:). No awesome/tutorial/homework.
Research goal: {goal}
```

- [ ] **Step 1: 抽取单测**

```python
def test_extract_named_repos_from_url_and_slash_token():
    text = "对比 https://github.com/langchain-ai/langchain 和 ultralytics/ultralytics"
    names = extract_named_repos(text)
    assert "langchain-ai/langchain" in names
    assert "ultralytics/ultralytics" in names

def test_extract_ignores_plain_words():
    assert extract_named_repos("了解图像识别前沿") == []
```

- [ ] **Step 2: brief 单测用 fake gateway 返回合法 JSON；非法 JSON 返回 None**
- [ ] **Step 3: 实现抽取、清洗、generate_discovery_brief**
- [ ] **Step 4: 跑 `pytest apps/api/mo_api/tests/unit/test_repo_discovery_brief.py -q` 全绿**

---

### Task 4: 召回落实、同名去镜像、补漏搜索

**Files:**
- Modify: `apps/api/mo_api/workflows/nodes/repo_discovery.py`
- Modify: `apps/api/mo_api/tests/unit/test_repo_discovery_node.py`
- Fake adapter 补 `resolve_repo` / `search_by_name`

**Interfaces:**
- `async def resolve_recalled(brief, adapter) -> list[RepoCandidate]`
  - 若 `owner_repo` 非空：`resolve_repo`；stars < min_stars → 丢弃；`discovered_by="model_recall"`；`relevance_reason` 用 recalled.reason
  - 若仅 brand_name：`search_by_name`；取 stars 最高且 **repo 名（最后一段）与 brand 规范化后相等或包含**（大小写不敏感，去掉 `-`/`_`）。不满足则丢弃，禁止把第一名教程仓当正主
- `dedupe_by_repo_name(candidates) -> list[RepoCandidate]`：按 `repo_name.split("/")[-1].lower()` 分组，留 stars 最大
- `drop_dot_github(candidates)`：repo 段为 `.github` 的删除
- `discover_candidates` 新顺序：extract names → brief（None 则 fill_in_queries=[goal[:120]]）→ resolve recalled + resolve 点名 → search fill_in → 合并去重 → 同名去镜像 → drop .github
- 点名 `owner/repo`：先 `resolve_repo`；用户 `repo_urls` 仍走 `_merge_seeds_and_selection`，且 **不** 因 <200 丢弃
- RAG builtins 仍在合并阶段插入，与现有测试 `test_rag_framework_topic_pins_builtin_top_three` 保持兼容

- [ ] **Step 1: 写失败单测**

```python
async def test_model_recall_resolved_repo_marked_and_kept(stub_settings):
    # fake gateway 返回 recalled owner_repo=ultralytics/ultralytics
    # fake adapter.resolve_repo 返回 30000 stars
    # 断言 candidates 含 model_recall 且在关键词结果之前或并列按 score

async def test_recalled_repo_below_min_stars_dropped(stub_settings, monkeypatch):
    # resolve 返回 50 stars → 不出现在列表（除非同时在 repo_urls）

async def test_same_repo_name_keeps_highest_stars(stub_settings):
    # lobehub/lobe-chat 70000 与 isaccanedo/lobe-chat 59 → 只留前者
```

- [ ] **Step 2: 实现 resolve/dedupe 并接入 `discover_candidates`**
- [ ] **Step 3: 更新 `_FakeGateway.complete`：brief 关键词改为匹配 prompt 中 `fill_in_queries` / `recalled`，不要只认 `"search queries"`**
- [ ] **Step 4: 全文件单测绿，含原有 seed/disabled/RAG builtins**

---

### Task 5: 根目录结构过滤非工程仓

**Files:**
- Create: `apps/api/mo_api/workflows/nodes/repo_discovery_structure.py`
- Test: `apps/api/mo_api/tests/unit/test_repo_discovery_structure.py`
- Modify: `apps/api/mo_api/workflows/nodes/repo_discovery.py`

**Interfaces:**
- `_ENGINEERING_MANIFESTS = frozenset({...})` 至少包含：`pyproject.toml`, `setup.py`, `setup.cfg`, `requirements.txt`, `package.json`, `package-lock.json`, `Cargo.toml`, `go.mod`, `CMakeLists.txt`, `pom.xml`, `build.gradle`, `Makefile`, `Dockerfile`, `composer.json`, `Pipfile`
- `_ENGINEERING_LANGUAGES = frozenset({Python, TypeScript, JavaScript, Go, Rust, C, C++, Java, Kotlin, Swift, C#, Ruby, PHP, Scala, Lua, R, Shell, Jupyter Notebook})`
- `is_engineering_repo(struct: RepoStructure) -> bool`：
  1. `repo == ".github"` → False
  2. 根目录名命中任一 manifest → True
  3. `language in _ENGINEERING_LANGUAGES` → True
  4. `languages` 中工程语言字节占比 ≥ 30% → True
  5. 否则 False（HTML/空语言 + 纯 md/html 根目录走这里）
- `async def filter_non_engineering(candidates, adapter) -> tuple[list[RepoCandidate], int]`  
  对 `discovered_by != "user_seed"` 的项 `inspect_structure`；None → **保留**；False → 删除。并发上限 5（`asyncio.Semaphore`）。返回（保留列表, 删除数量）。
- 编排：结构过滤在同名去重之后、重排之前。`note` 追加「已过滤 N 个非工程仓」。

- [ ] **Step 1: 纯函数单测**

```python
def test_html_propaganda_repo_is_not_engineering():
    struct = RepoStructure(
        owner="cirosantilli", repo="china-dictatorship",
        language="HTML", languages={"HTML": 9000},
        root_names=["README.md", "index.html"], size_kb=100,
        fork=False, archived=False,
    )
    assert is_engineering_repo(struct) is False

def test_python_package_is_engineering():
    struct = RepoStructure(
        owner="psf", repo="requests", language="Python",
        languages={"Python": 8000},
        root_names=["pyproject.toml", "src"], size_kb=100,
        fork=False, archived=False,
    )
    assert is_engineering_repo(struct) is True

def test_dot_github_repo_is_not_engineering():
    struct = RepoStructure(
        owner="gege-circle", repo=".github", language=None,
        languages={}, root_names=["profile"], size_kb=1,
        fork=False, archived=False,
    )
    assert is_engineering_repo(struct) is False
```

- [ ] **Step 2: 编排单测：user_seed 即使 HTML 也保留；inspect 返回 None 时保留**
- [ ] **Step 3: 实现并接入**
- [ ] **Step 4: 相关单测全绿**

---

### Task 6: keep/drop 重排

**Files:**
- Modify: `apps/api/mo_api/workflows/nodes/repo_discovery.py` 的 `_rerank`
- Modify: `apps/api/mo_api/tests/unit/test_repo_discovery_node.py`

**Interfaces:**
- `_rerank` 改为要求 JSON 数组元素：`{index, keep: bool, score, label, reason}`  
  `label` ∈ `software_project | off_topic | mirror_or_copy | non_code | listicle`
- `keep is False` 的候删除（**user_seed 与 RAG builtins 的 URL 永不删**）
- 若解析后没有任何合法 entry，或 **所有 keep=True 的 score ≥ 0.9 且方差为 0（全是 1.0）且条目数 ≥ 3**：视为失败，回退 stars 归一化且 **不删除**
- Prompt 明确：只根据名称/简介/语言判断是否为该研究目标下的软件项目；不要做政治立场分类

- [ ] **Step 1: 单测**

```python
async def test_rerank_drops_off_topic_keep_false(stub_settings): ...
async def test_rerank_all_ones_falls_back_to_stars_without_dropping(stub_settings): ...
async def test_rerank_never_drops_user_seed(stub_settings): ...
```

- [ ] **Step 2: 改 prompt 与解析；更新 fake gateway 的 rerank JSON 为带 keep 的新格式，保证旧测试 `test_discover_ranks_by_relevance` 仍过（fake 返回 keep true）**
- [ ] **Step 3: 全节点单测绿**

---

### Task 7: 文档、集成测试、回归

**Files:**
- Modify: `docs/context/MO_Backend.md` 发现节点描述（当前「关键词 → 搜索 → 重排」改为六拍）
- Modify: `docs/MO_环境配置与网关核查.md` DISC-002/003 状态
- Modify: `apps/api/mo_api/tests/integration/test_repo_candidates_flow.py` 如 fake 需要新方法
- Modify: 集成 conftest 里的 fake GitHub adapter，补 `resolve_repo`/`inspect_structure`/`search_by_name` 默认空实现

- [ ] **Step 1: 给集成测试 fake adapter 补三个新方法，避免 AttributeError**
- [ ] **Step 2: 跑**

```text
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_github_search_adapter.py apps/api/mo_api/tests/unit/test_repo_discovery_brief.py apps/api/mo_api/tests/unit/test_repo_discovery_structure.py apps/api/mo_api/tests/unit/test_repo_discovery_node.py apps/api/mo_api/tests/integration/test_repo_candidates_flow.py
```

Expected: 全绿。

- [ ] **Step 3: 更新后端上下文文档与核查清单决议表**
- [ ] **Step 4: 前端 `npm run build`（仅类型联合变更，确认能编过）**

---

## 验证标准

- 目标含 `https://github.com/x/y` 或 `x/y` 时，该仓出现在候选中（用户 URL 即使 <200 星也在）。
- Brief 召回的 `owner/repo` 经 GitHub 解析且 ≥200 星时，以 `model_recall` 出现。
- 关键词补漏仍带 `stars:>=200`。
- HTML 无清单的仓（宣传仓形态）不出现在自动发现列表。
- `.github` 仓库名、同名低星拷贝不出现。
- PlanMode 仍要用户勾选 1～5 个才批准。
- DemoMode 与 `REPO_DISCOVERY_ENABLED=false` 行为不变。
- 无真实 GitHub/模型网络出现在单测。

## 明确不做

- 不改 ingest / LlamaIndex 浅摄取（ING-001）。
- 不改 ModelGateway thinking、Kimi 温度、embedding。
- 不引入政治敏感词表、不拉 README 正文做审核。
- 不把著名仓做成写死白名单（除已有 RAG 三件套保底）。
- 不在发现阶段克隆仓库。

## 风险

- Brief 调用若撞上 Flash 默认 thinking + 小 `max_tokens`，JSON 可能为空 → 必须走 None 降级（本计划 max_tokens=1024，并 json_mode）。若仍空，记一条 note，不硬失败。
- `GET /contents` 对超大根目录可能分页；只读第一页（默认 100 项）足够判断 manifest。
- 图像识别类调研仍会留下 ≥200 星的爱好者工程仓：这是预期，由用户勾选。
