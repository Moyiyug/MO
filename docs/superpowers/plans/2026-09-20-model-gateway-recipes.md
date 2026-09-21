# ModelGateway 角色槽 + 调用配方 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

执行时把本计划同步到 `docs/superpowers/plans/2026-09-20-model-gateway-recipes.md`（plan mode 只能写本文件）。

**Goal:** 把 ModelGateway 从「`need_*` 能力过滤 + JSON 书写顺序优先打 Pro + 思考默认沉默」改成「用户四个角色槽 + 调用配方（角色/思考档/配额）+ profile 只做供应商翻译」，并修掉 Flash 模型名、探测误报、Kimi 温度、Qwen 向量默认、旁路硬编码。

**Architecture:** 业务节点只报配方 ID 和 messages，不选模型、不写 DeepSeek `thinking` 字段。配方表（代码）把调用类型映射到角色、思考档、json_mode、max_tokens、超时。四个角色槽由 **环境变量** 绑到 profile id（不做前端配置接口）。`model_profiles.json` 只存各家上游名片。网关按 profile.provider 翻译成上游请求，只把 `content` / tool_calls 传回。网关不出现「仓库发现」等产品词。

**Tech Stack:** Python 3.13, Pydantic 2, FastAPI, 现有 LiteLLM `ModelGateway`、pytest。

**Spec:** 本会话设计结论；`docs/MO_环境配置与网关核查.md` GW-001～008 / DISC-005 / ENV-003 / EMB-002 / GW-006；PRD F-012。

## Global Constraints

- F-012：业务代码不硬编码模型名、base_url、API key；只引用角色或配方 ID。
- R-001 / R-004：不绕过 PlanMode；付费调用仍走现有审批/interrupt；本改动不新增静默下载或静默装依赖。
- 网关不写 prompt、不解析业务 JSON schema、不按功能模块写 `if discovery`。
- 测试默认 mock LiteLLM / 上游；禁止真实联网扣费。live marker 保持 opt-in。
- 对外错误不泄露 key、token、绝对路径、堆栈。
- 不改前端路由/第二套状态；**不做任何前端模型配置接口**。用户改默认模型只改仓库根 `.env`。
- 不把视觉并入 Flash（GW-005 维持 Kimi 视觉槽）。
- embedding 不走 `complete()`，仍走 DashScope REST；只把选哪张名片收进角色槽（同样用环境变量绑定）。

## Locked decisions

| 点 | 决议 |
|---|---|
| 用户可见槽位 | 四个角色：`thinking` / `fast` / `vision` / `embedding`。 |
| 角色配置位置 | **仅环境变量**（`Settings`）。本轮默认：思考槽和快速槽都绑 `deepseek-flash`（V4.1 Flash 目前强于 V4 Pro）。`model_profiles.json` **不**再作为用户改绑定的入口。`default_routes` 由角色槽派生，避免读者报告/API 一次性全炸。 |
| 默认绑定 | `MODEL_ROLE_THINKING=deepseek-flash`，`MODEL_ROLE_FAST=deepseek-flash`，`MODEL_ROLE_VISION=kimi-vision`，`MODEL_ROLE_EMBEDDING=qwen-embedding-vision-flash`。Pro 名片保留在 JSON 里，用户以后把思考槽改成 `deepseek-reasoning` 即可切回。 |
| 配方位置 | **代码目录** `recipes.py`，有测试。v1 不开放 JSON 覆盖（避免配错思考档导致生产空 JSON）。 |
| 业务怎么调 | `gateway.complete_recipe("discovery.brief", messages)`；工具拍 `complete_recipe_with_tools`。 |
| 思考档 | `off \| low \| high \| max`。业务只传配方 ID，不传供应商字段。**本轮不调整各配方的思考档**（该 off 仍 off，该 high 仍 high）；只换思考槽所用模型、并放宽长文 `max_tokens`。 |
| DeepSeek 关思考 | 必须发 `extra_body={"thinking": {"type": "disabled"}}` **且** `reasoning_effort="none"`。禁止只信 LiteLLM 的 `none`。 |
| DeepSeek 开思考 | 必须发 `thinking.type=enabled` + 对应 `reasoning_effort`。 |
| JSON 拍 | 默认 `thinking=off`。`json_mode=True` 且 `finish_reason=length` → 视为截断失败，即使有半截 `content`。 |
| 安全网 | JSON 配方若 `output_limit` 且本次不是 `off`，网关内自动再打一次 `off`（只一次）。配方本身已是 off 则不再重试思考。 |
| 角色缺失 | 报 `ModelConfigError`，**禁止**改打另一个角色（这正是今天 Brief 打到 Pro 的结构）。 |
| `select(need_*)` | 生产调用全部迁走。保留低层 `complete()` 给单测和配方实现。兼容映射仅用于过渡测试：`need_reasoning`→thinking，`need_vision`→vision，仅 `need_json` / 空 select→**fast**（行为变化：不再按 JSON 顺序打 Pro）。 |
| 长文配额 | 短 JSON 仍 0.5k～4k。论文撰写、章节、主编、润色、grounding/pedagogy 复核、研究综合、Agent 深推理 turn **大幅度放宽**（见配方表，长文 16k～32k），避免此前报告截断。配方带 120s timeout。 |
| 过时模型名 | Flash `model_name` 改为 `deepseek-flash`。向量默认改为已能通的 `tongyi-embedding-vision-flash`（768 维）。 |
| 旁路 | PaperQA LLM 字符串、gpt-researcher `FAST_LLM`/`SMART_LLM` 从角色槽解析，禁止再写死 `deepseek-v4-*`。 |
| 前端 | 本轮不改设置 UI，不新增配置 API。`GET /api/models/capabilities` 只读回显当前角色绑定（来自 env）。 |
| 向量 403 自动降级 | **不做**（EMB-002 完整降级另开）。本轮只改默认模型并写清换模型要重建 `runtime/indexes/paper/`。 |

## Target call path

```text
业务：complete_recipe("discovery.brief", messages)
  → recipes.get("discovery.brief")
      role=fast, thinking=off, json_mode=True, max_tokens=2048
  → Settings.MODEL_ROLE_FAST → profile deepseek-flash
  → vendor.translate(DeepSeek, thinking=off) → extra_body + effort=none
  → LiteLLM acompletion
  → 只返回 content；json 且 length → output_limit
```

## 调用配方目录（v1 全表）

| 配方 ID | 角色 | 思考 | json | max_tokens | timeout | 调用方 |
|---|---|---|---|---|---|---|
| `ops.ping` | fast | off | 否 | 32 | 默认 | `test_profile` / `/api/models/test` |
| `discovery.brief` | fast | off | 是 | 2048 | 默认 | `repo_discovery_brief.generate_discovery_brief` |
| `discovery.rerank` | fast | off | 是 | 2048 | 默认 | `repo_discovery._rerank` |
| `repo.card_infer` | fast | off | 是 | 1024 | 默认 | `agents/repo_card.py` |
| `code.understanding` | fast | off | 是 | 1024 | 默认 | `nodes/code_understanding.py` |
| `paper.classify_material` | fast | off | 是 | 512 | 默认 | `nodes/paper_research.py` |
| `comparison.score_dimension` | fast | off | 是 | 512 | 默认 | `nodes/comparison_builder.py` |
| `reproducibility.score_dimension` | fast | off | 是 | 512 | 默认 | `nodes/reproducibility.py` |
| `agent.select_skill` | fast | off | 是 | 512 | 默认 | `agents/model_protocol.py` |
| `agent.turn_fast` | fast | off | 否 | 2048 | 默认 | Agent 非深推理 skill；`tool_calling=True` |
| `agent.turn_thinking` | thinking | high | 否 | 16384 | 120s | `research-design` / `report-critic`；`tool_calling=True` |
| `artifact.enhance` | fast | off | 是 | 4096 | 默认 | `artifact_builders.py` |
| `report.execution_summary` | fast | off | 否 | 1024 | 默认 | `report_service.py` 执行摘要 |
| `report.section_polish` | thinking | high | 是 | 16384 | 120s | `report_polish.SectionPolisher`（此前 1.8k/4k 级易截断） |
| `report.final_polish` | thinking | high | 否 | 32768 | 120s | `report_polish.FinalReportPolisher` |
| `report.research_synthesis` | thinking | high | 是 | 16384 | 120s | `research_synthesis.py` |
| `report.outline` | fast | off | 是 | 32768 | 120s | 读者报告大纲 / 修复 |
| `report.section` | fast | off | 是 | 32768 | 120s | 读者报告章节（论文式长文） |
| `report.grounding` | fast | off | 是 | 16384 | 120s | grounding 复核 |
| `report.pedagogy` | fast | off | 是 | 16384 | 120s | pedagogy 复核 |
| `report.editor` | thinking | high | 是 | 32768 | 120s | 主编定稿 |

读者报告 `_PROMPT_ROUTES` 的逻辑名改为配方 ID：`report_outline`→`report.outline`，其余同理。pipeline 的 `model_profile_id` 仍记录实际 profile id（来自角色槽），provenance 不丢。

PaperQA / gpt-researcher 不走 `complete_recipe`（上游库自己打网），但 **模型字符串必须** `store.roles["thinking"|"fast"]` → `{provider}/{model_name}` 或 gpt-researcher 的 `{provider}:{model_name}`。

## File map

| 文件 | 职责 |
|---|---|
| `.env.example` + `apps/api/mo_api/config.py` | 四个角色环境变量；默认 thinking/fast 均为 `deepseek-flash` |
| `apps/api/model_profiles.json` | **只存 profiles**（Flash 官方名、Kimi 温度 1、保留 Pro 名片供以后切回、向量默认 Flash） |
| `apps/api/mo_api/models/model.py` | `ModelRole`、`ThinkingLevel`、`CallRecipe`、capabilities 响应加 `roles` |
| `apps/api/mo_api/adapters/model_gateway/profiles.py` | `ProfileStore.roles` 来自 Settings；`default_routes` 由角色槽派生 |
| `apps/api/mo_api/adapters/model_gateway/recipes.py` | **新建** 配方目录 `get_recipe` |
| `apps/api/mo_api/adapters/model_gateway/vendor.py` | **新建** DeepSeek thinking / Kimi 温度翻译 |
| `apps/api/mo_api/adapters/model_gateway/gateway.py` | `resolve_role`、`complete_recipe`、`complete_recipe_with_tools`、json 截断判定、ping |
| `apps/api/mo_api/routers/models.py` | capabilities 返回 `roles`；test 走 `ops.ping` |
| `apps/api/mo_api/services/preflight_service.py` | 检查 thinking+fast 角色有 profile 且有 key |
| 下列业务文件 | 去掉 `select(need_*)` + 手写 max_tokens/thinking，改配方 ID |
| `apps/api/mo_api/adapters/paper_research/paperqa_adapter.py` | LLM 字符串从角色槽来；1M 窗口按 provider=deepseek 而非名字含 `v4` |
| `apps/api/mo_api/adapters/paper_research/gpt_researcher_adapter.py` | FAST/SMART 从角色槽来 |
| `apps/api/mo_api/tests/unit/test_model_recipes.py` | **新建** |
| `apps/api/mo_api/tests/unit/test_vendor_request.py` | **新建** |
| `apps/api/mo_api/tests/unit/test_model_gateway.py` | 改路由断言；补 json 截断、ping |
| `docs/context/MO_Backend.md`、`MO_Tech.md`、核查文档 | 同步新边界与 bug 状态 |

**不改：** GitHub discovery 质量算法、ingest、Chroma 代码检索、前端页面、Agent skill 文案、报告 schema。

---

### Task 1: 环境变量角色槽 + profile 名片更新

**Files:**
- Modify: `apps/api/mo_api/config.py`（四个角色字段）
- Modify: `.env.example`
- Modify: `apps/api/mo_api/models/model.py`
- Modify: `apps/api/mo_api/adapters/model_gateway/profiles.py`
- Modify: `apps/api/model_profiles.json`（只改 profiles，不写 roles）
- Modify: `apps/api/mo_api/tests/unit/test_model_gateway.py`（roles 来自 Settings，可 monkeypatch）

**用户配置（唯一入口，无前端）：** 仓库根 `.env`

```
MODEL_ROLE_THINKING=deepseek-flash
MODEL_ROLE_FAST=deepseek-flash
MODEL_ROLE_VISION=kimi-vision
MODEL_ROLE_EMBEDDING=qwen-embedding-vision-flash
```

**Interfaces:**

```python
# config.py Settings
model_role_thinking: str = "deepseek-flash"      # env: MODEL_ROLE_THINKING
model_role_fast: str = "deepseek-flash"          # env: MODEL_ROLE_FAST
model_role_vision: str = "kimi-vision"           # env: MODEL_ROLE_VISION
model_role_embedding: str = "qwen-embedding-vision-flash"  # env: MODEL_ROLE_EMBEDDING

class ModelRole(StrEnum):
    THINKING = "thinking"
    FAST = "fast"
    VISION = "vision"
    EMBEDDING = "embedding"

class ThinkingLevel(StrEnum):
    OFF = "off"
    LOW = "low"
    HIGH = "high"
    MAX = "max"

class ProfileStore:
    def __init__(self, config: ModelProfilesConfig, *, roles: dict[str, str]) -> None: ...
    @property
    def roles(self) -> dict[str, str]: ...

def derive_default_routes(roles: dict[str, str]) -> dict[str, str]:
    # thinking → planning, reasoning, report, report_editor
    # fast → summarize, classify, report_outline, report_section, report_grounding, report_pedagogy
    # vision → vision
    # embedding → embedding
```

规则：

1. `get_profile_store()` 读 Settings 四个字段组成 `roles`，再 load JSON profiles。
2. 环境变量值是 **profile id**（如 `deepseek-flash`），不是上游模型名。上游名仍只写在 JSON 名片里。
3. 角色指向的 profile id 不存在 → `ModelConfigError`，不回落到另一张名片。
4. JSON 可保留旧 `default_routes` 字段但 **不再作为绑定真相源**；API 的 `default_routes` 一律由 env 角色派生。
5. 思考槽默认 Flash：配方里 `role=thinking` 且 `thinking=high` 的调用（主编、润色、Agent 深推理）会打 Flash + 开思考，而不是 Pro。思考档本身不改。

生产 `model_profiles.json`：删除作为用户配置的 `roles`；`deepseek-flash.model_name="deepseek-flash"`；保留 `deepseek-reasoning` 名片（`deepseek-v4-pro`）以便以后改 env 切回；Kimi `default_temperature=1.0`；embedding 默认名片仍提供 plus/flash 两张，角色 env 指向 flash。

- [ ] 写测试：默认 Settings 下 `store.roles["thinking"]=="deepseek-flash"` 且 `roles["fast"]` 相同
- [ ] 写测试：monkeypatch `MODEL_ROLE_THINKING=deepseek-reasoning` 后 `resolve_role(THINKING)` 换到 Pro 名片
- [ ] 写测试：env 指向不存在的 profile id → `ModelConfigError`
- [ ] 写测试：`derive_default_routes` 仍提供 `report_outline` 等键给尚未迁完的读者报告
- [ ] 实现 Settings、ProfileStore、生产 JSON、`.env.example`
- [ ] 跑 `apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_model_gateway.py -q`

**Fixes:** GW-001（Flash 名）、ENV-003（温度名片）、EMB 默认模型切换（换维须重建 paper index，在核查文档注明）。用户绑定入口从 JSON 改为 env。

---

### Task 2: 供应商翻译层

**Files:**
- Create: `apps/api/mo_api/adapters/model_gateway/vendor.py`
- Create: `apps/api/mo_api/tests/unit/test_vendor_request.py`

**Interfaces:**

```python
def build_completion_kwargs(
    profile: ModelProfile,
    *,
    messages: list[dict[str, Any]],
    thinking: ThinkingLevel,
    json_mode: bool,
    max_tokens: int,
    timeout: float,
    api_key: str,
    base_url: str | None,
    temperature: float | None,
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return LiteLLM acompletion kwargs. Never include secrets in logs."""
```

DeepSeek（`profile.provider == "deepseek"`）：

| thinking | extra_body | reasoning_effort |
|---|---|---|
| off | `{"thinking": {"type": "disabled"}}` | `"none"` |
| low | `{"thinking": {"type": "enabled"}}` | `"low"` |
| high | enabled | `"high"` |
| max | enabled | `"max"` |

Moonshot：不发 thinking；若 `temperature is None` 则用 profile 默认；Kimi k2.6 若温度不是 1，翻译层仍写成 1（双保险，名片已是 1）。

其它 provider：不发 `extra_body.thinking`；`json_mode` 且 `capabilities.json_mode` 才带 `response_format`。

- [ ] 测试：Flash + `off` 的 kwargs 含 `extra_body.thinking.type==disabled` 且 `reasoning_effort==none`
- [ ] 测试：Pro + `high` 含 enabled + high
- [ ] 测试：Kimi 不出现 `extra_body`，温度为 1
- [ ] 实现 `vendor.py`

**Fixes:** GW-007（关思考必须带官方 thinking 字段）。

---

### Task 3: 配方目录 + `complete_recipe`

**Files:**
- Create: `apps/api/mo_api/adapters/model_gateway/recipes.py`
- Modify: `apps/api/mo_api/adapters/model_gateway/gateway.py`
- Create: `apps/api/mo_api/tests/unit/test_model_recipes.py`
- Modify: `apps/api/mo_api/tests/unit/test_model_gateway.py`

**Interfaces:**

```python
class CallRecipe(BaseModel):
    id: str
    role: ModelRole
    thinking: ThinkingLevel
    json_mode: bool = False
    max_tokens: int
    timeout_seconds: float | None = None
    tool_calling: bool = False

def get_recipe(recipe_id: str) -> CallRecipe: ...

class ModelGateway:
    def resolve_role(self, role: ModelRole) -> ModelProfile: ...
    async def complete_recipe(
        self,
        recipe_id: str,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int | None = None,
        retry_ambiguous: bool = True,
    ) -> str: ...
    async def complete_recipe_with_tools(
        self,
        recipe_id: str,
        messages: list[dict[str, Any]],
        *,
        tools: list[ModelToolDefinition],
        retry_ambiguous: bool = True,
    ) -> ModelAssistantTurn: ...
```

实现要点：

- `resolve_role`：`store.roles[role]` 缺失或 profile 不存在 → `ModelConfigError`，文案含角色名。embedding 角色禁止用于 complete。
- `complete_recipe` 内部调 vendor + 现有超时/重试分类。
- `_normalize_text_response` 增加 `json_mode` 参数：有 content 但 `finish_reason in {length, max_tokens}` 且 json_mode → `OUTPUT_LIMIT`（修半截 JSON 当成功）。
- JSON 配方 + 本次 thinking≠off + `OUTPUT_LIMIT` → 用同一 messages 再打一次 `thinking=off`（不改配方登记，仅安全网）。
- `complete_recipe_with_tools`：校验 `recipe.tool_calling`；思考档走同一 vendor；**补上今天 tool 路径不会关思考的缺口**。
- `test_profile` 改为 `complete_recipe("ops.ping", ping messages)`。
- 低层 `complete()` 保留给单测；新生产代码禁止再用。`select(need_reasoning=True)` 改为 `resolve_role(THINKING)`，`select(need_json=True)` / 空 select → FAST，`need_vision` → VISION。删除「default_routes 值顺序优先队列」。

- [ ] 测试：未知配方 ID 抛 `ModelConfigError`
- [ ] 测试：`discovery.brief` 解析为 fast + off + json + 2048
- [ ] 测试：`complete_recipe` mock LiteLLM，断言 DeepSeek kwargs 含 disabled
- [ ] 测试：json_mode + 半截 content + finish_reason=length → `output_limit`
- [ ] 测试：json + thinking high + 空 content length → 第二次调用 thinking off
- [ ] 测试：`MODEL_ROLE_FAST` 指向不存在的 id → 配置错，不回落到 thinking 槽
- [ ] 测试：`test_profile` max_tokens 为 32 且带 thinking disabled
- [ ] 测试：旧 `select(need_json=True)` 现在返回 fast 而非 reasoning
- [ ] 实现 gateway / recipes
- [ ] 跑网关相关单测

**Fixes:** GW-002、GW-003、GW-004、GW-008、DISC-005 的网关侧。

---

### Task 4: Preflight 与 capabilities API

**Files:**
- Modify: `apps/api/mo_api/services/preflight_service.py`
- Modify: `apps/api/mo_api/routers/models.py`
- Modify: `apps/api/mo_api/models/model.py`（`ModelCapabilitiesResponse.roles`）
- Modify: `apps/api/mo_api/tests/unit/test_preflight_service.py`
- Modify: `apps/api/mo_api/tests/unit/test_model_gateway.py`（capabilities 合同）

Preflight 检查：

- Settings 的 thinking/fast profile id 能在 store 里解析到，且 `has_api_key`（默认两槽都是 Flash 时，同一把 `DEEPSEEK_API_KEY` 算两次通过即可）
- vision / embedding **不**作为执行硬门槛（与现状「不测 Kimi/embedding」一致）
- 不再用 `select(need_reasoning+json)` 这种会命中同一张 Pro 两次的检查

`GET /api/models/capabilities` 只读回显当前 `roles`（来自 env）+ 派生 `default_routes` + profiles 公钥信息。不提供 POST 改绑定。

`POST /api/models/test`：无 `profile_id` 时测 `ops.ping`（fast 角色）；有 `profile_id` 时对该名片发 ping，但 **同样 thinking=off、max_tokens=32**，禁止再 `max_tokens=1`。

- [ ] 测试：缺 fast key → preflight 错误含 env 名
- [ ] 测试：capabilities JSON 含 `roles.fast`
- [ ] 实现并跑单测

---

### Task 5: 迁移发现与执行短 JSON 节点

**Files:**
- Modify: `apps/api/mo_api/workflows/nodes/repo_discovery_brief.py` — 删除 `DISCOVERY_LLM_PROFILE_ID` / `select_discovery_profile` / 手写 thinking；`complete_discovery_json` 改为 `complete_recipe("discovery.brief", ...)`
- Modify: `apps/api/mo_api/workflows/nodes/repo_discovery.py` — rerank 用 `discovery.rerank`；去掉 `select(need_json=True)` 回落
- Modify: `apps/api/mo_api/agents/repo_card.py` — `repo.card_infer`
- Modify: `apps/api/mo_api/workflows/nodes/code_understanding.py` — `code.understanding`
- Modify: `apps/api/mo_api/workflows/nodes/paper_research.py` — `paper.classify_material`
- Modify: `apps/api/mo_api/workflows/nodes/comparison_builder.py` — `comparison.score_dimension`
- Modify: `apps/api/mo_api/workflows/nodes/reproducibility.py` — `reproducibility.score_dimension`
- Modify: 对应 unit tests（discovery brief 断言改成 recipe_id，不再断言 `profile_id=deepseek-flash` 硬编码）

失败降级策略保持原样（Brief None、rerank stars、RepoCard pending、对比维降级）。节点禁止再传 `thinking=` / `max_tokens=`。

- [ ] 测试：brief fake gateway 被以 `complete_recipe` 或 recipe_id=`discovery.brief` 调用
- [ ] 测试：rerank 不再 `select(need_json=True)`
- [ ] 跑 `test_repo_discovery_brief.py`、`test_repo_discovery_node.py`、repo_card / code_understanding / comparison / reproducibility / paper_research 相关单测

**Fixes:** DISC-005 调用方侧（与 Task 3 网关侧闭合）。

---

### Task 6: 迁移 Agent

**Files:**
- Modify: `apps/api/mo_api/agents/model_protocol.py`
- Modify: `apps/api/mo_api/agents/runtime.py`（只改传给 client 的意图，若签名调整）
- Modify: `apps/api/mo_api/tests/unit/test_agent_model_protocol.py`
- Modify: `apps/api/mo_api/tests/unit/test_agent_runtime.py`（fake client 签名若变）

```python
# select_skill
content = await self.gateway.complete_recipe("agent.select_skill", messages)

# complete with tools
recipe_id = "agent.turn_thinking" if need_reasoning else "agent.turn_fast"
turn = await self.gateway.complete_recipe_with_tools(recipe_id, messages, tools=...)
```

`GatewayAgentModelClient` 仍不写 provider/profile 名。runtime 继续用 skill id 决定是否 `need_reasoning`（research-design / report-critic → thinking 配方）。

- [ ] 测试：skill 选择走 `agent.select_skill`，不走 `need_reasoning=True`
- [ ] 测试：tool turn 深推理 skill 走 `agent.turn_thinking`
- [ ] 跑 agent 单测与 conversations 相关 unit（mock gateway）

---

### Task 7: 迁移报告、综合、artifact

**Files:**
- Modify: `apps/api/mo_api/services/reader_report_llm.py` — `_resolve_profile` 改为 `get_recipe(logical_route).role` → `resolve_role`；`complete` 改为 `complete_recipe`
- Modify: `apps/api/mo_api/services/reader_report_pipeline.py` — `_PROMPT_ROUTES` 第二项改为配方 ID（`report.outline` 等）；identity 的 profile 来自角色槽
- Modify: `apps/api/mo_api/services/report_polish.py`
- Modify: `apps/api/mo_api/services/report_service.py`（两处执行摘要/叙述）
- Modify: `apps/api/mo_api/services/research_synthesis.py`
- Modify: `apps/api/mo_api/services/artifact_builders.py`
- Modify: `apps/api/mo_api/tests/unit/test_reader_report_llm.py` 等夹具：fake gateway 增加 `complete_recipe` / `roles`

读者报告空响应重试（最多 3 次）保留。删除 `reader_report_llm.py` 里 `_STAGE_MAX_TOKENS=8192` / `_LONG_FORM_STAGE_MAX_TOKENS=16384` 以及 polish 的 1800/6000，一律用配方表：章节/大纲/主编 32k，润色/复核/综合 16k～32k。阶段失败降级/deterministic fallback 不改。思考档不改（章节仍 off，主编/润色仍 high）。

- [ ] 测试：outline 阶段 recipe `report.outline`，角色 fast
- [ ] 测试：editor 阶段 recipe `report.editor`，角色 thinking
- [ ] 测试：artifact enhance 走 `artifact.enhance`
- [ ] 跑 reader_report / artifact / research_synthesis / report_polish 单测

**Fixes:** 第 5 点「长任务配额放宽」落地处。

---

### Task 8: 旁路 adapter 去硬编码（GW-006）

**Files:**
- Modify: `apps/api/mo_api/adapters/paper_research/paperqa_adapter.py`
- Modify: `apps/api/mo_api/adapters/paper_research/gpt_researcher_adapter.py`
- Modify: `apps/api/mo_api/tests/integration/test_paperqa_real.py` 夹具（env 角色，不再写 JSON `roles`）
- 新增或修改 gpt-researcher adapter 单测：断言环境变量来自角色槽，值为 `provider:model_name` 且 **不含**写死的 `deepseek-v4-flash`

PaperQA：

```python
def _llm_model_string(self) -> str:
    profile = self._ensure_gateway().resolve_role(ModelRole.THINKING)
    return f"{profile.provider}/{profile.model_name}"

def _build_llm_config(self, llm_str: str) -> dict:
    # 按 provider==deepseek 给 1M 窗口，不要 `"deepseek-v4" in name`
```

gpt-researcher：

```python
fast = gateway.resolve_role(ModelRole.FAST)
thinking = gateway.resolve_role(ModelRole.THINKING)
os.environ["FAST_LLM"] = f"{fast.provider}:{fast.model_name}"
os.environ["SMART_LLM"] = f"{thinking.provider}:{thinking.model_name}"
os.environ["STRATEGIC_LLM"] = f"{thinking.provider}:{thinking.model_name}"
```

LiteLLM cost stub 仍可注册 `deepseek-flash` / `deepseek-v4-pro` 元数据；不要只认旧别名。

- [ ] 测试：resolve 角色后字符串随 `MODEL_ROLE_*` 变；请求路径不出现字面量 `deepseek-v4-flash`
- [ ] 跑 paperqa 相关 unit（非 live）

---

### Task 9: 文档与核查清单状态

**Files:**
- Modify: `docs/context/MO_Backend.md` §3 配置、ModelGateway 段落：角色槽 + 配方 + 供应商翻译
- Modify: `docs/context/MO_Tech.md` §3.3：路由改为角色而非 capability 优先队列
- Modify: `docs/MO_环境配置与网关核查.md`：GW-001～004、007、008、DISC-005、ENV-003、GW-006 标已修/部分已修；写清 embedding 换默认维数要重建 index
- Modify: `.env.example`：写入四个 `MODEL_ROLE_*`（thinking/fast 默认均为 `deepseek-flash`）及注释「改绑定只改 env，模型怎么调仍看 model_profiles.json」；长报告 timeout 由配方覆盖，全局 `MODEL_CALL_TIMEOUT_SECONDS` 仍是短调用默认
- Modify: `docs/context/MO_DevPlan.md` M5 验收一句：角色槽 + 配方

禁止把密钥、绝对路径写入文档。

- [ ] 文档与代码角色名、配方 ID 一致
- [ ] 核查表 ID 能对上本计划 task

---

### Task 10: 回归与生产调用清扫

**Files:** 全量检索

- [ ] `rg "select\\(need_" apps/api/mo_api` — 生产路径（非 tests）应为 0；测试里只允许测兼容映射
- [ ] `rg "deepseek-v4-flash" apps/api` — 只允许注释/历史说明，不允许请求路径
- [ ] `rg "complete_discovery_json|DISCOVERY_LLM_PROFILE_ID|thinking=\\{" apps/api/mo_api` — 业务侧手写 thinking 应为 0
- [ ] 跑：

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_model_gateway.py apps/api/mo_api/tests/unit/test_model_recipes.py apps/api/mo_api/tests/unit/test_vendor_request.py apps/api/mo_api/tests/unit/test_preflight_service.py apps/api/mo_api/tests/unit/test_repo_discovery_brief.py apps/api/mo_api/tests/unit/test_agent_model_protocol.py apps/api/mo_api/tests/unit/test_reader_report_llm.py
```

再跑后端全量 unit（不含 live）：

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit
```

不默认跑 live_model。用户批准后再考虑有界探测：`ops.ping`、关思考 JSON、开思考长文各一次。

---

## 明确不做

- 前端模型设置页、任何「改默认模型」的 HTTP API、用户每个任务改模型。绑定只在 `.env`。
- 本轮不改各配方思考档（off/high 保持上表）。
- 本轮不把思考槽默认回 Pro；Pro 名片保留，靠改 `MODEL_ROLE_THINKING` 切换。
- 把视觉并入 Flash（GW-005）。
- Qwen 403 自动降级 sparse/Flash（EMB-002 余下部分）。
- 配方 JSON 热更新。
- 网关内识别「仓库发现」等业务名。
- 修改报告 artifact schema、PlanMode 状态机、GitHub 发现质量规则。
- 提高全局默认 timeout 到 120（由长配方自己带 120s）。

## 风险与迁移注意

- **行为变化：** 原先 `select(need_json=True)` 打 Pro，现在打 fast。默认思考槽也是 Flash，因此主编/润色是「Flash + thinking=high + 大配额」，不是 Pro。若以后要切回 Pro，只改 `MODEL_ROLE_THINKING`。
- **RepoCard/对比等短 JSON：** 从「深想但常空」变成「关思考的 Flash」。若某节点明显变弱，加新配方指向 thinking 槽，不要改 fast 全局。
- **向量维度 1152→768：** 已有 `runtime/indexes/paper/` 必须删除重建，否则 PaperQA 会维度不匹配。文档写清。
- **读者报告 provenance：** 继续存 profile id，不要存「flash」这类角色名当模型名。
- **LiteLLM 版本：** 翻译层以 `extra_body.thinking` 为准，不依赖 LiteLLM 是否已修 `none`。

## Spec coverage

| 需求 | Task |
|---|---|
| 四角色槽、用户用 env 配置（默认 thinking=fast=Flash） | 1 |
| 配方表、网关不认业务名 | 3、5～7 |
| 思考档 off/low/high/max + DeepSeek 官方字段 | 2、3 |
| JSON 短拍关思考、紧配额 | 3、5、6 |
| 长文/思考拍宽配额 + 配方 timeout | 3、7 |
| 探测误报 | 3、4 |
| 不按 JSON 顺序打 Pro | 1、3 |
| Flash 官方名、Kimi 温度、Qwen 默认 | 1 |
| PaperQA / gpt-researcher 去硬编码 | 8 |
| DISC-005 / GW-002 / 008 | 3、5 |
| 文档 | 9 |
| 清扫 | 10 |
