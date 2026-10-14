# P5-10 论文卡片抽取：recipe、提示词与 strict schema

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §7.7 第 1 条、R2、R9。前置：P5-09。规模：M（1 个提交）。
> **测试用假网关，不发起真实模型调用。**
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。

## 1. 目标
新建 `services/papers/card_llm.py`：每篇论文 1 次 `paper.extract_card` 调用，把 `select_excerpts` 挑好的片段填成卡片的原始 JSON。**本任务只负责调用和解析，不做核对**（P5-11）。

## 2. 背景（照抄 P4 的写法）
- `services/mechanism/llm.py`：`_object(properties)` 生成 strict schema；`load_prompt(name)`；`complete_recipe_structured(recipe_id, messages, tool_name=..., schema=...)` 返回 `StructuredReply(text, finish_reason, mode)`；`parse_*` 用 `services/lenient_json.py` 宽松解析；`_usage(reply)` 记 token。
- schema 必须通过 `adapters/model_gateway/structured.py` 的 `strict_schema_problems`（所有字段 required、`additionalProperties: false`、不能用 minLength/maxItems 等）。所以"可空"统一用空字符串，长度限制写进提示词并在服务端截断。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `adapters/model_gateway/recipes.py` | 加 `paper.extract_card`：FAST、thinking OFF、json_mode、max_tokens=2048 |
| `prompts/papers/extract_card.md` | 新建 |
| `services/papers/card_llm.py` | 新建 |
| `tests/unit/test_paper_card_llm.py` | 新建 |

## 4. 步骤（提交 1）
schema（工具名 `fill_paper_card`）：
```text
{ problem:     {text, quote, section},
  method:      {text, quote, section},
  rationale:   {text, quote, section},
  setup:       {text, quote, section},
  limitations: {text, quote, section},
  key_numbers: [ {metric, value, setting, quote} ]   # 提示词要求 ≤5 条
}  全部字段 string，全部 required
```
提示词要点（中文写，≤40 行）：
- 你只能根据下面的论文片段回答，不能用你自己的知识补充。
- `text` 用中文白话，面向会写代码但没读过这篇论文的研究生，每条 ≤120 字；`problem` 讲"之前的方法卡在哪"；`rationale` 讲"为什么这样设计能解决它"（这是本卡最重要的字段）。
- `quote` 必须**逐字复制**片段里的一句英文原句（≤300 字符），`section` 写片段里的节名（方括号里的那个）。
- 片段里没有就把三个子字段都写成空字符串，不要编。
- 关键数字：只写片段里出现的数字；`setting` 写清数据集、参数或硬件；最多 5 条，优先和仓库方法相关的。
- 用户消息里附：论文标题、年份、角色（原始/综述/基准）、这篇论文和哪个仓库有关、仓库名，以及 `select_excerpts` 的结果。

```python
CARD_SCHEMA: dict = ...
def build_card_messages(record: PaperRecord, role: str, repo_names: list[str], excerpts: str) -> list[dict]: ...
@dataclass
class CardDraft:
    raw: dict                      # 解析后的 dict（缺字段补空字符串）
    finish_reason: str | None
    usage: TokenUsage
    error: str | None = None       # "MODEL_ERROR" / "PARSE_FAILED" / "TRUNCATED"
async def extract_card(gateway, record, role, repo_names, excerpts) -> CardDraft: ...
def parse_card(text: str, finish_reason: str | None) -> tuple[dict, str | None]: ...
```
- `finish_reason == "length"` 时仍尝试宽松解析，error 记 `TRUNCATED`。
- 网关抛任何异常 → `CardDraft(raw={}, error="MODEL_ERROR")`，不重试。
- 调用前由调用方扣预算（本函数不管预算）。

## 5. 不要碰
不改 `services/mechanism/llm.py`（可以 import 它的 `_object`、`_usage`，如果是私有名就复制一份到本文件，不要改 P4）。

## 6. 测试（假网关）
- `test_schema_is_strict`：`strict_schema_problems(CARD_SCHEMA) == []`。
- `test_messages_contain_title_role_and_excerpts`、`test_prompt_loaded`。
- `test_parse_ok`、`test_parse_missing_fields_filled_empty`、`test_parse_truncated_json_repaired`、`test_model_error_returns_draft_with_error`。
- `test_recipe_registered`：`paper.extract_card` 在 recipes 里，role=FAST。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_paper_card_llm.py apps/api/mo_api/tests/unit/test_mechanism_llm.py
```

## 7. 验收
- [ ] 测试通过；没有任何真实模型调用。

## 8. 回滚
撤销提交。

## 9. Grok Build 提示词
```text
任务 P5-10：按 docs/maintenance/refactor-tasks/P5-10-card-extraction-llm.md 加 recipe paper.extract_card、prompts/papers/extract_card.md、services/papers/card_llm.py（strict schema、宽松解析，照 P4 的 mechanism/llm.py 写法）和假网关测试。不做核对，不调用真模型。提交 "P5-10: paper card extraction prompt and schema"。
```
