# P1-10 服务器生成 sentence_id（先用于锚点修复阶段）

> 阶段：P1。对应：主文档 ARCH-001 §4.1 第 3 步（P1-c）。前置：提交 1 无前置；提交 2、3 在 P1-09 之后。规模：M（3 个提交）。基线：`master` `0d74c8c`（涉及文件自 `607eb98` 起只有 `config.py` 变化，`report_reader_contract_mode` 现在 `:117`）。
> **2026-10-10 修订（证据账本决定）**：`sentence_units()` 现在也是证据账本的论断键来源（`claim_key = section_key:sentence_id`，P1-16/P1-17）。**提交 1 应尽早单独合入**，它是 P1-17 的前置；提交 2、3 照旧。
> 本任务**默认关闭**（新开关默认值保持现行为）。第 2 部分“章节写作 v3（正文与绑定分离）”只给出设计，不在本任务实现。

## 1. 目标

1. 新增确定性的句子单元函数：`sentence_id = sha1(section_key, block_id, ordinal, normalized_text)[:12]`，复用现有切句器。
2. 锚点修复阶段（`section_anchor_repair`）增加“按 sentence_id 绑定”的变体：模型只返回 `sentence_id → 锚点`，服务器换算成现有的 typed location，再交给不变的 `_apply_anchor_repair`。
3. 通过新开关 `REPORT_SENTENCE_BINDING_MODE=location|sentence_id`（默认 `location`）切换。

为什么先做锚点修复：这一步正文已冻结，服务器切句结果就是最终句子，换算无歧义；收益（模型不用再抄坐标）可以离线验证，风险最小。

## 2. 背景

- 切句：`services/reader_report_validation.py:1191` `split_narrative_sentences`；`:1204` `iter_narrative_sentences(draft)` 返回 `[(NarrativeSentenceLocation, text)]`，覆盖 title/lead/paragraph/各列表项。
- 位置模型：`models/reader_report.py:49` `NarrativeSentenceLocation(field, paragraph_anchor, item_index, sentence_index)`。
- 锚点模型：`:259` `NarrativeClaimAnchor`；`:284` `NarrativeAnchorRepair(claim_anchors)`；`:290` `NarrativeAnchorBinding(claim_id, evidence_ids, label, relationship, requires_user_review)`。
- 修复调用：`services/reader_report_llm.py:1325-1350`：失败码 `NARRATIVE_SENTENCE_UNANCHORED` 时构造 `build_section_anchor_repair_messages(...)`（`services/reader_report_prompts.py:345`），以 `NarrativeAnchorRepair` 解析，然后 `_apply_anchor_repair(draft, repair)`（`reader_report_llm.py:161`，要求修复恰好覆盖缺失位置）。
- 反馈：`reader_report_llm.py:136` `_binding_retry_feedback` 返回 `required_locations`、`missing_anchor_locations`、`rejected_draft`。
- 提示词：`prompts/reader_report/section_anchor_repair.v1.md`（34 行，要求模型逐字抄 `location`）。加载器 `ReaderReportPromptLoader.load(name)` 只接受 `PROMPT_NAMES`（`reader_report_prompts.py:16-25`）中的名字，文件名固定为 `<name>.v1.md`。
- 配置：`config.py:117` 已有 `report_reader_contract_mode`（含义是 support 合同版本，**不要复用**）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/sentence_units.py` | `SentenceUnit`、`sentence_units()`、`repair_by_id_to_location()` |
| `apps/api/mo_api/models/reader_report.py` | 新增 `NarrativeAnchorRepairByIdItem`、`NarrativeAnchorRepairById` |
| 新建 `apps/api/mo_api/prompts/reader_report/section_anchor_repair_by_id.v1.md` | 新提示词 |
| `apps/api/mo_api/services/reader_report_prompts.py` | `PROMPT_NAMES` 加名字；新增 `build_section_anchor_repair_by_id_messages` |
| `apps/api/mo_api/services/reader_report_llm.py` | `:1325-1350` 按开关选择变体 |
| `apps/api/mo_api/config.py` | `report_sentence_binding_mode` |
| `.env.example` | 注释说明 |

## 4. 逐步修改

### 提交 1：句子单元（纯函数）

以下代码已离线验证（用 `test_reader_report_validation._draft("conclusion")` 得到 8 个唯一且稳定的 id）：

```python
"""Server-owned sentence identities. Deterministic; never model-authored."""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass

from ..models.reader_report import (
    NarrativeAnchorRepair,
    NarrativeAnchorRepairById,
    NarrativeClaimAnchor,
    NarrativeSectionDraft,
    NarrativeSentenceField,
    NarrativeSentenceLocation,
)
from .reader_report_validation import iter_narrative_sentences


@dataclass(frozen=True)
class SentenceUnit:
    sentence_id: str
    block_id: str
    ordinal: int
    location: NarrativeSentenceLocation
    text: str


class UnknownSentenceId(ValueError):
    pass


def _block_id(location: NarrativeSentenceLocation) -> str:
    if location.paragraph_anchor is not None:
        return f"{location.field.value}:{location.paragraph_anchor}"
    if location.item_index is not None:
        return f"{location.field.value}:{location.item_index}"
    return location.field.value


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def sentence_id_for(section_key: str, block_id: str, ordinal: int, text: str) -> str:
    raw = "\x1f".join((section_key, block_id, str(ordinal), _normalize(text)))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def sentence_units(draft: NarrativeSectionDraft) -> list[SentenceUnit]:
    section_key = str(getattr(draft.section_key, "value", draft.section_key))
    units: list[SentenceUnit] = []
    for location, text in iter_narrative_sentences(draft):
        block = _block_id(location)
        units.append(
            SentenceUnit(
                sentence_id=sentence_id_for(section_key, block, location.sentence_index, text),
                block_id=block,
                ordinal=location.sentence_index,
                location=location,
                text=text,
            )
        )
    return units


def repair_by_id_to_location(
    draft: NarrativeSectionDraft,
    repair: NarrativeAnchorRepairById,
) -> NarrativeAnchorRepair:
    units = {unit.sentence_id: unit for unit in sentence_units(draft)}
    anchors: list[NarrativeClaimAnchor] = []
    for item in repair.bindings:
        unit = units.get(item.sentence_id)
        if unit is None:
            raise UnknownSentenceId(item.sentence_id)
        for binding in item.anchors:
            anchors.append(
                NarrativeClaimAnchor(
                    location=unit.location,
                    paragraph_anchor=(
                        unit.location.paragraph_anchor
                        if unit.location.field is NarrativeSentenceField.PARAGRAPH
                        else None
                    ),
                    sentence_index=unit.location.sentence_index,
                    **binding.model_dump(),
                )
            )
    return NarrativeAnchorRepair(claim_anchors=anchors)
```

`models/reader_report.py`，放在 `NarrativeAnchorBinding`（`:290`）定义之后：

```python
class NarrativeAnchorRepairByIdItem(BaseModel):
    sentence_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    anchors: list[NarrativeAnchorBinding] = Field(min_length=1, max_length=2)


class NarrativeAnchorRepairById(BaseModel):
    """Anchor repair keyed by server-owned sentence_id; the server maps ids to locations."""

    bindings: list[NarrativeAnchorRepairByIdItem] = Field(default_factory=list, max_length=16)
```

注意：`sentence_id` 依赖规范化文本，所以 id 只在**正文冻结之后**有意义；本任务只在锚点修复阶段使用。

### 提交 2：提示词与构造函数

1. `PROMPT_NAMES` 末尾加 `"section_anchor_repair_by_id"`。
2. 新提示词 `section_anchor_repair_by_id.v1.md`：复制 v1 的前三段（角色、冻结正文、`allowed_anchor_catalog` 规则），把“逐字抄 location”的要求替换为：

~~~markdown
Return anchors only for the sentences listed in `missing_sentences`. Each entry there has a server-owned `sentence_id` and its frozen `text`. Copy the `sentence_id` exactly; never invent one and never return a location object. The server maps each id to its typed location.

If any listed sentence cannot be bounded by a supplied claim relationship, return exactly `{"bindings":[]}`.

## Structured output schema

```json
{"bindings":[{"sentence_id":"0123456789ab","anchors":[{"claim_id":"string","evidence_ids":["string"],"label":"fact","relationship":"support","requires_user_review":false}]}]}
```
~~~

（`label`/`relationship` 枚举说明照抄 v1 最后一段。）

3. `reader_report_prompts.py` 新增：

```python
def build_section_anchor_repair_by_id_messages(
    outline: Any,
    packet: Any,
    *,
    missing_sentences: list[dict[str, str]],
) -> PromptRequest:
    return _request(
        "section_anchor_repair_by_id",
        "report.section",
        {
            "outline": chapter_outline_fragment(outline, _section_key_of(packet)),
            "section_evidence_packet": packet,
            "allowed_anchor_catalog": _allowed_anchor_catalog(packet),
            "missing_sentences": missing_sentences,
        },
    )
```

### 提交 3：开关与接线

`config.py`（放在 `report_reader_contract_mode` 附近）：

```python
    report_sentence_binding_mode: Literal["location", "sentence_id"] = "location"
```

`reader_report_llm.py:1325` 起的修复分支，伪代码（保留原分支不变，新增 if）：

```python
if failure_code == "NARRATIVE_SENTENCE_UNANCHORED":
    _reject_unwritable_v2_packet(packet)
    if get_settings().report_sentence_binding_mode == "sentence_id":
        anchored = {a.location.model_dump_json() for a in draft.claim_anchors if a.location is not None}
        missing_sentences = [
            {"sentence_id": unit.sentence_id, "text": unit.text}
            for unit in sentence_units(draft)
            if unit.location.model_dump_json() not in anchored
        ]
        repair_request = self._build_request(
            lambda: build_section_anchor_repair_by_id_messages(outline, packet, missing_sentences=missing_sentences),
            prompt_name="section_anchor_repair_by_id",
        )
        with repair_context(True):
            repair_by_id = await self._complete_structured(
                repair_request, NarrativeAnchorRepairById, profile=profile,
                empty_response_max_attempts=1, stage_name="section_write", section_key=key,
            )
        try:
            repair = repair_by_id_to_location(draft, repair_by_id)
        except UnknownSentenceId:
            repair = NarrativeAnchorRepair()      # 视同“无法修复”，走原有的 else 分支（一次有界重写）
            logger.warning("SENTENCE_ID_UNKNOWN section=%s", key)
    else:
        ... 原有代码（构造 v1 请求并解析 NarrativeAnchorRepair）...
    if repair.claim_anchors:
        ... 原有代码（_apply_anchor_repair 及错误处理），一行不改 ...
    else:
        ... 原有代码 ...
```

- 先确认 `reader_report_llm.py` 是否已有 `logger`（P1-09 已要求添加；若无，加 `import logging` 和 `logger = logging.getLogger(__name__)`）。
- 先确认 `get_settings` 是否已导入；若无，`from ..config import get_settings`。
- `prompt_name` 若在 `_build_request` 内有白名单或缓存键，按同样方式加入新名字（用 `rg -n "prompt_name" services/reader_report_llm.py` 查）。
- `.env.example` 加注释：`# REPORT_SENTENCE_BINDING_MODE=location  # sentence_id: anchor repair uses server sentence ids`。

### 第 2 部分：章节写作 v3（已拆为独立任务）

见 [P1-20](P1-20-retire-sentence-bindings.md)：(a) 只输出正文（无 `sentence_bindings`）；(b) 服务器 `sentence_units` 后，模型按 `sentence_id` 返回全部句子的 `kind + anchors`；物化函数已离线验证。需要新的缓存键、新的成本预算和真实模型 A/B，必须经用户授权付费测试后才能启用。

## 5. 不要改动

- `_apply_anchor_repair`、`_binding_retry_feedback`、`split_narrative_sentences` 及最终门禁。
- 现有 `section_anchor_repair.v1.md`（改动会改变提示词版本哈希和缓存）。
- `report_reader_contract_mode` 及其取值。
- 默认值必须是 `location`；不修改任何真实模型测试。

## 6. 测试

新建 `apps/api/mo_api/tests/unit/test_sentence_units.py`：

```python
from mo_api.models.reader_report import NarrativeAnchorRepairById
from mo_api.services.reader_report_llm import _apply_anchor_repair
from mo_api.services.sentence_units import UnknownSentenceId, repair_by_id_to_location, sentence_units
from mo_api.tests.unit.test_reader_report_validation import _draft

import pytest

_BINDING_FIELDS = {"claim_id", "evidence_ids", "label", "relationship", "requires_user_review"}


def test_sentence_ids_are_stable_and_unique():
    draft = _draft("conclusion")
    first = [unit.sentence_id for unit in sentence_units(draft)]
    second = [unit.sentence_id for unit in sentence_units(draft.model_copy(deep=True))]
    assert first == second
    assert len(set(first)) == len(first)


def test_repair_by_id_round_trips_through_existing_apply():
    full = _draft("conclusion")
    missing = full.claim_anchors[-1]
    draft = full.model_copy(update={"claim_anchors": full.claim_anchors[:-1]}, deep=True)
    unit = next(u for u in sentence_units(draft) if u.location == missing.location)
    repair = repair_by_id_to_location(
        draft,
        NarrativeAnchorRepairById.model_validate(
            {"bindings": [{"sentence_id": unit.sentence_id,
                           "anchors": [missing.model_dump(mode="json", include=_BINDING_FIELDS)]}]}
        ),
    )
    assert len(_apply_anchor_repair(draft, repair).claim_anchors) == len(full.claim_anchors)


def test_unknown_sentence_id_is_rejected():
    draft = _draft("conclusion")
    anchor = draft.claim_anchors[0].model_dump(mode="json", include=_BINDING_FIELDS)
    with pytest.raises(UnknownSentenceId):
        repair_by_id_to_location(
            draft,
            NarrativeAnchorRepairById.model_validate(
                {"bindings": [{"sentence_id": "0" * 12, "anchors": [anchor]}]}
            ),
        )


def test_text_change_changes_id():
    draft = _draft("conclusion")
    changed = draft.model_copy(update={"lead": draft.lead + " 补充。"}, deep=True)
    lead_ids = lambda d: [u.sentence_id for u in sentence_units(d) if u.block_id == "lead"]
    assert lead_ids(draft)[0] != lead_ids(changed)[0] or len(lead_ids(changed)) > 1
```

（以上 4 个用例已离线验证通过。）另在 `test_reader_report_llm.py` 仿照现有锚点修复用例（`rg -n "section_anchor_repair" tests/unit/test_reader_report_llm.py`）加一个 `sentence_id` 模式用例：monkeypatch `get_settings().report_sentence_binding_mode="sentence_id"`，假模型返回 by-id 结构，断言最终草稿通过；再加一个返回未知 id 的用例，断言走“无法修复”分支。提示词测试 `test_reader_report_prompts.py` 若枚举 `PROMPT_NAMES`，同步更新期望。

```bash
# 第 1 级（每次提交前，仓库根、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 0 级（每一步）：针对性
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n 2 apps/api/mo_api/tests/unit/test_sentence_units.py apps/api/mo_api/tests/unit/test_reader_report_llm.py apps/api/mo_api/tests/unit/test_reader_report_prompts.py
# 第 2 级（仅在触发条件满足时，每个任务一次；见 README §3）：快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```

（Windows 把 `apps/api/.venv/bin/python` 换成 `apps/api/.venv/Scripts/python.exe`；第 2 级快速层只在满足 README §3 触发条件时每任务一次；全量本地不跑，由 CI `backend-full` 负责。）

## 7. 验收清单

- [ ] 默认 `location` 模式下快速层与 CI `backend-full` 结果与改动前一致。
- [ ] `sentence_id` 模式下锚点修复只交换 id，最终仍经过 `_apply_anchor_repair` 的完全覆盖检查。
- [ ] 未知 id 不崩溃，走原有一次有界重写路径，并有 `SENTENCE_ID_UNKNOWN` 日志。
- [ ] `section_anchor_repair.v1.md` 未被修改（`git diff --stat` 确认）。

## 8. 回滚

设置 `REPORT_SENTENCE_BINDING_MODE=location`（默认）即可停用；或回退 3 个提交。无数据迁移。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-10：锚点修复阶段可选使用服务器生成的 sentence_id。默认关闭，默认行为不能变。
完整代码在 docs/maintenance/refactor-tasks/P1-10-server-sentence-ids.md §4，请照抄。

步骤：
1. 在 models/reader_report.py 的 NarrativeAnchorBinding 之后加 NarrativeAnchorRepairByIdItem 和 NarrativeAnchorRepairById。
2. 新建 services/sentence_units.py（SentenceUnit、sentence_units、sentence_id_for、repair_by_id_to_location、UnknownSentenceId）。
3. 写 tests/unit/test_sentence_units.py（文档 §6 的 4 个用例），运行通过后提交。
4. PROMPT_NAMES 加 "section_anchor_repair_by_id"；新建 prompts/reader_report/section_anchor_repair_by_id.v1.md；在 reader_report_prompts.py 新增 build_section_anchor_repair_by_id_messages。不要修改 section_anchor_repair.v1.md。提交。
5. config.py 加 report_sentence_binding_mode: Literal["location","sentence_id"] = "location"。在 reader_report_llm.py 的 NARRATIVE_SENTENCE_UNANCHORED 修复分支中，sentence_id 模式下改用新提示词和 NarrativeAnchorRepairById，再用 repair_by_id_to_location 换算成 NarrativeAnchorRepair；未知 id 时记 warning 并当作空修复。之后的 _apply_anchor_repair 等代码一行不改。补 test_reader_report_llm.py 两个用例。提交。

约束：不改 _apply_anchor_repair、_binding_retry_feedback、切句器、门禁、report_reader_contract_mode；不跑付费真实模型测试。
每次提交前运行：apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2；每一步只跑本任务点名的测试文件
仅在触发第 2 级时运行一次：apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
第 3 步（提交 1）完成后可以先单独开 PR 合入，P1-17 依赖它。
```
