# P4-08 机制解读：模型输出（recipe、strict schema、提示词、调用器）

> 对应：设计 §5（最后一段）、§7.6。前置：P4-07。规模：M（2 个提交：1 schema 与提示词，2 调用器）。
> **测试只用假网关，不发起真实调用。**

## 1. 目标
1. 新增两个 recipe：`mechanism.explain_path` 和 `mechanism.summarize`。
2. 新增两份提示词：`prompts/mechanism/explain_path.v1.md` 和 `prompts/mechanism/summarize.v1.md`。
3. 新建 `services/mechanism/llm.py`：负责构造消息、提供 strict schema、调用 `complete_recipe_structured`，并按步宽松解析结果。

## 2. 背景
- 先例：`services/reader_report_llm.py` 中调用 `complete_recipe_structured` 的地方（`rg -n "complete_recipe_structured" apps/api/mo_api/services/reader_report_llm.py`），包括 `finish_reason=="length"` 时按条目抢救的写法。
- schema 约束：`adapters/model_gateway/structured.py::strict_schema_problems(schema)` 必须返回 `[]`。所有字段都要 required，并设 `additionalProperties: false`，不能有 min/max 约束。
- 宽松解析：`services/lenient_json.py`。
- 提示词加载：参照 `services/reader_report_prompts.py` 读取 `prompts/reader_report/*.md` 的方式（`rg -n "section_slots.v1" apps/api/mo_api/services`）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/adapters/model_gateway/recipes.py` | 加 2 个 `_recipe`：`role=ModelRole.FAST`，`thinking=OFF`，`json_mode=True`，explain_path 的 `max_tokens=4096`，summarize 的 `max_tokens=3072` |
| `apps/api/mo_api/prompts/mechanism/explain_path.v1.md` | 新建 |
| `apps/api/mo_api/prompts/mechanism/summarize.v1.md` | 新建 |
| `apps/api/mo_api/services/mechanism/llm.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_llm.py` | 新建 |
| 若有 recipe 清单测试（`rg -n "code.understanding" apps/api/mo_api/tests`） | 同步登记 |

## 4. 步骤

### 提交 1：schema 与提示词
```python
EXPLAIN_PATH_SCHEMA = {
  "type": "object", "additionalProperties": False, "required": ["analogy", "steps"],
  "properties": {
    "analogy": {"type": "string"},
    "steps": {"type": "array", "items": {
      "type": "object", "additionalProperties": False,
      "required": ["step_id", "title", "what", "inputs", "outputs", "why", "params", "chosen_candidate"],
      "properties": {
        "step_id": {"type": "string"}, "title": {"type": "string"}, "what": {"type": "string"},
        "inputs": {"type": "array", "items": {"type": "string"}},
        "outputs": {"type": "array", "items": {"type": "string"}},
        "why": {"type": "string"},
        "params": {"type": "array", "items": {"type": "string"}},
        "chosen_candidate": {"type": "string"}   # 间接调用时选中的候选 qualname；否则 ""
      }}}}}
SUMMARIZE_SCHEMA = {  # 同样风格
  "required": ["one_line", "params", "highlights", "misconceptions"],
  "params": items{name, meaning, effect_up, effect_down, typical},          # typical 无依据时 ""
  "highlights": items{title, explanation, step_ids: [str]},
  "misconceptions": items{wrong, right, step_ids: [str]} }
```
（`SUMMARIZE_SCHEMA` 要按上面的结构写成完整的 JSON schema，风格和 `EXPLAIN_PATH_SCHEMA` 一致。）

`explain_path.v1.md` 的要点（中文，≤60 行）：
- 角色：给研究和工程读者讲清"这一步做什么、为什么这样设计"。用白话，可以打比方。
- **只能解释给出的代码摘录**，不能提到摘录里没有的函数、参数或数字。复杂度、性能这类数字不要写。
- 每一步都要输出，`step_id` 原样回写，不能新增、删除或合并步骤。
- 长度：`title` ≤24 字；`what` ≤120 字；`why` ≤160 字；`inputs`、`outputs` 各 ≤3 项，每项 ≤40 字。
- 名词保留英文标识符，并用反引号包起来，例如 `` `ef_construction` ``；其余部分全部用中文。
- 候选不止一个时，在 `chosen_candidate` 里选一个最可能的，并在 `why` 里注明"按名称推断"。
- 给一个短示例：用夹具风格的 `getRandomLevel`，演示好的写法和坏的写法各一句。

`summarize.v1.md` 的要点：
- 只能引用已经给出的步骤（只给 confirmed 的步骤）。
- 参数卡只能从给定的候选参数里选，最多 5 张。
- 突破点最多 3 个，要写成"和朴素做法相比，它在哪一步省了什么"。
- 误区最多 4 条。
- `one_line` ≤60 字，用一句话讲清这个仓库的核心思路。

### 提交 2：调用器
```python
@dataclass
class ExplainResult:
    by_step: dict[str, dict]        # step_id -> 原始字段（已宽松解析，逐条）
    analogy: str | None
    finish_reason: str | None
    usage: TokenUsage

def build_explain_messages(plan: TracePlan, *, topic: str, repo_name: str, map_excerpt: str,
                           failed: dict[str, list[str]] | None = None) -> list[dict]:
    """system=提示词全文；user=JSON：{topic, repo, phase, map_excerpt(≤800 token), steps:[{step_id, qualname,
    locations, excerpt, params_candidates, candidates}], repair: failed(仅修复轮，step_id->原因列表)}。
    修复轮只放 failed 中的步骤。"""

async def explain_path(gateway, plan, **kw) -> ExplainResult: ...
async def summarize(gateway, repo_name: str, steps: list[MechanismStep], params_candidates: list[str], topic: str) -> dict: ...
```
- 用量：从 reply 上读 usage。如果 `StructuredReply` 没有 usage 字段，就沿用 reader_report 记录 token 的同一套办法（`rg -n "usage" apps/api/mo_api/services/reader_report_llm.py | head`）；实在拿不到时记 0，并加 `TODO` 注释。
- 解析：先用 `lenient_json` 解析整段，失败时逐个对象抢救。拿不到的步骤不放进 `by_step`，这样 P4-09 会把它视为失败。

## 5. 不要碰
不改 `gateway.py`、`structured.py`、`reader_report_*`。

## 6. 测试（假网关：`complete_recipe_structured` 返回预设的 `StructuredReply`）
- `test_schemas_are_strict_clean`：两份 schema 的 `strict_schema_problems` 都返回 `[]`。
- `test_recipes_registered`：`get_recipe("mechanism.explain_path")` 和 `get_recipe("mechanism.summarize")` 都能取到。
- `test_messages_only_contain_planned_excerpts`：消息 JSON 里的步骤只包含计划内的步骤，不出现任何夹具外的路径。
- `test_repair_round_only_failed_steps`
- `test_truncated_reply_salvages_complete_steps`：`finish_reason="length"`，且最后一个对象不完整时，前面完整的步骤能保留下来。
- `test_prompt_files_exist_and_mention_rules`：提示词里包含"只能解释给出的代码摘录"。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_llm.py
```

## 7. 验收
- [ ] 6 个用例通过；没有任何真实网络调用（假网关）。

## 8. 回滚
删除新增的文件，撤回 2 个 recipe。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-08：机制解读的模型输出。读 docs/maintenance/refactor-tasks/P4-08-llm-explain-prompts.md。
第 1 步：两个 recipe、两份提示词、两个 strict schema（strict_schema_problems 必须为空）及测试，提交 "P4-08 (1): ..."。
第 2 步：services/mechanism/llm.py 消息构造、调用、逐条宽松解析及测试（假网关），提交 "P4-08 (2): ..."。
禁止真实模型调用；不改 gateway/structured/reader_report_*。
```
