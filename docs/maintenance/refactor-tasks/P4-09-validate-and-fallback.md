# P4-09 机制解读：服务端校验与模板回退

> 对应：设计 §7.6、决定 W9。前置：P4-08。规模：M（1 个提交）。**纯函数，不调用模型。**

## 1. 目标
新建 `services/mechanism/validate.py`，把 `TracePlan` 和 `ExplainResult` 合成 `MechanismPath`。模型写的每一步都要逐条校验，没通过的那一步退回模板，其他步骤不受影响。参数卡、突破点、误区也在这里校验。

## 2. 背景
可以复用 `services/slot_report.py` 里的这些定义：`NUMBER_RE`、`numbers_in`、`LATIN_RE`、`latin_terms`、`OVERCLAIM_RE`（`rg -n "OVERCLAIM_RE|def numbers_in|def latin_terms" apps/api/mo_api/services/slot_report.py`）。只 import，不改它们。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/mechanism/validate.py` | 新建 |
| `apps/api/mo_api/tests/unit/test_mechanism_validate.py` | 新建 |

## 4. 步骤
```python
LIMITS = {"title": 24, "what": 120, "why": 160, "io_item": 40, "io_items": 3}
EXTRA_ABSOLUTE = re.compile(r"(总是|永远|一定|最快|最好|完全|彻底|任何情况)")
BACKTICK = re.compile(r"`([^`]{1,80})`")
ENGLISH_RUN = re.compile(r"(?:\b[A-Za-z]{2,}\b[\s,]+){3,}")

def step_problems(raw: dict, draft: StepDraft, index: SymbolIndex) -> list[str]:
    """返回原因码列表（空=通过）：
      missing            raw 为空或缺字段
      too_long:<field>   超 LIMITS（按 len() 计中文字符）
      unknown_ident:<x>  反引号内标识符（去掉括号/参数）末段不在 index.by_name 且不在 draft.params_candidates
      number             what/why/inputs/outputs 中有数字，且该数字不出现在 draft.excerpt
      absolute           命中 OVERCLAIM_RE 或 EXTRA_ABSOLUTE
      english            去掉反引号内容后命中 ENGLISH_RUN
      empty_why          why 少于 8 个字"""

def clean_params(raw_params: list[str], draft: StepDraft) -> list[str]:
    """只保留出现在 params_candidates（大小写敏感）的名字，去重，≤4。"""

def template_step(draft: StepDraft) -> dict:
    """确定性的中文：title=f"调用 {末段名}"；what=f"`{qualname}`（{path} 第 {s}–{e} 行）在这一步被调用。"；
    inputs/outputs=[]；why=""；params=draft.params_candidates[:3]。"""

def assemble_path(plan: TracePlan, result: ExplainResult | None, repair: ExplainResult | None,
                  index: SymbolIndex, *, title: str) -> tuple[MechanismPath, dict[str, list[str]]]:
    """对每个 draft：先用 result，失败且 repair 中有 → 用 repair 再校验；仍失败 → template_step，status="template"。
    通过的：status = draft.status（confirmed/unconfirmed）。
    chosen_candidate 在 draft.candidates 中 → 把对应定义位置放到 locations 首位，note="按名称推断"，status 保持 unconfirmed。
    返回 (路径, 第一轮失败表 step_id->原因)，失败表供调用方决定是否发修复轮。
    analogy 也要过 absolute/english/number 检查，失败置 None。"""

def validate_summary(raw: dict, path_steps: list[MechanismStep], params_candidates: set[str]) -> tuple[
        list[ParamCard], list[Highlight], list[Misconception], str | None]:
    """ParamCard.name ∈ params_candidates；highlights/misconceptions 的 step_ids 必须全部是 confirmed 步骤；
    文本同样过 absolute/english/number（typical 允许数字但必须出现在任一步 excerpt 中，否则置 None）。
    不合格条目丢弃，不补写。"""

def template_share(paths: list[MechanismPath]) -> float: ...   # template 步数 / 总步数，用于验收
```

## 5. 不要碰
不改 `slot_report.py`。

## 6. 测试
- `test_good_step_passes`
- `test_invented_identifier_falls_back`：`what` 里写了 `` `fooBar` ``，但索引中没有这个名字，结果 status 为 template。
- `test_number_not_in_excerpt_rejected`
- `test_absolute_and_english_rejected`
- `test_repair_round_rescues_step`
- `test_unconfirmed_stays_unconfirmed_after_choice`
- `test_params_filtered_to_candidates`
- `test_summary_drops_items_pointing_to_template_steps`
- `test_template_share`

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_mechanism_validate.py
```

## 7. 验收
- [ ] 9 个用例通过；单个步骤失败时，只有这一步被替换。

## 8. 回滚
删除新增的文件。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-09：机制解读的校验与模板回退。按 docs/maintenance/refactor-tasks/P4-09-validate-and-fallback.md §4 实现 services/mechanism/validate.py（复用 slot_report 的正则，只 import 不修改），写 §6 的 9 个测试，全绿后提交 "P4-09: mechanism validation and fallback"。
```
