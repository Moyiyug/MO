# P1-20 退役 `sentence_bindings` 坐标契约：章节写作 v3（正文与“按 sentence_id 选支撑”分离）

> **▶ 2026-10-12 负责人批准立即实施（提交 1–3 已落地，开关 `REPORT_SECTION_WRITE_CONTRACT`，真实重跑即 A/B）。** 原注：**⏸ 2026-10-10 降级为可选、延后（D9：账本直接接管）**：P1-19 默认 `enforce` 后，`sentence_bindings` 坐标问题已不再阻断发布，本任务的主要收益（消除坐标阻断）已由 P1-19 取得；剩余收益只是减少无效的锚点修复调用与简化提示词，且需付费 A/B。**P1 阶段不做**；若上线后数据显示锚点修复费用仍高，再由负责人决定是否启动（D7）。提交 1（纯函数 `materialize_v3`）可保留为备用设计，不必提前合入。
> 阶段：P2 或以后（可选）。对应：主文档 ARCH-001 P1-c/P1-e；决定清单 D7：[2026-10-10 证据账本调研](../2026-10-10-evidence-ledger-research-and-decisions.md)。
> 前置：P1-09、P1-10（3 个提交全部）、P1-17。建议在 P1-19 `enforce` 上线并观察修复费用之后。规模：L（4 个提交）。基线：`master` `0d74c8c`。
> **2026-10-12 负责人批准：默认已切为 `prose_then_ids`；`bindings` 保留为回退，且新方式失败时自动回退。**
> **默认关闭**：新开关 `REPORT_SECTION_WRITE_CONTRACT=bindings`（现行为）。切到 `prose_then_ids` 作为默认，需要负责人确认 D7 **并**完成一次经授权的真实 A/B（付费），本任务不执行任何真实调用。

## 1. 目标

1. 章节写作拆成两次有界调用：
   - (a) **只写正文**：输出 `title/lead/paragraphs/列表项`，不输出 `sentence_bindings`、`claim_anchors`、`sentence_annotations`；
   - (b) **按句选支撑**：服务器用 `sentence_units()` 切句后，把 `[(sentence_id, text)]` 与 `allowed_anchor_catalog` 发给模型，模型对每个 `sentence_id` 返回 `kind` 与至多 2 个锚点（`claim_id/evidence_ids/label/relationship`）。
2. 服务器 `materialize_v3` 把 (b) 换算成现有 `NarrativeSectionDraft`（`location` 由服务器生成），之后的锚点修复、grounding、编辑、门禁、证据账本**全部不变**。
3. 模型输出里不再有任何坐标：P1-09 的容错解析在 v3 下不再需要（保留给旧契约），`NARRATIVE_ANNOTATION_MISMATCH` 类整章重写在 v3 下消失（缺失的句子默认 `CLAIM`，走现有有界锚点修复）。
4. 退役计划：v3 成为默认并稳定一个版本周期后，新提示词不再请求 `sentence_bindings`；`NarrativeSectionGeneration.sentence_bindings` 仅为恢复旧 operation 保留输入兼容；再一个周期后另开任务删除。

## 2. 背景（`0d74c8c`）

- 章节写作模型：`NarrativeSectionGeneration`（`models/reader_report.py:316-350`），`sentence_bindings` 至多 16 条；物化 `_materialize_section_generation`（`services/reader_report_llm.py:350-435`）。
- 写作客户端：`ReaderReportSectionWriter`（`services/reader_report_llm.py:1100`），`complete_section`/`write_all`；失败分类与修复额度见 `:1186-1196`（`local_repair_used`）。
- 锚点修复：`NARRATIVE_SENTENCE_UNANCHORED` 分支（`:1326-1350`）；P1-10 已增加按 `sentence_id` 的变体。
- 阶段/提示词路由：`services/reader_report_pipeline.py:118` `_PROMPT_ROUTES`（`section_write` → `("section", "report.section")`）。
- 句子身份：P1-10 `services/sentence_units.py`（`sentence_id` 依赖规范化文本，所以只能在正文定稿后生成——这正是 (a)(b) 拆分的原因）。
- 主文档原计划在 `REPORT_READER_CONTRACT_MODE` 加 `v3`；该开关表示 **support 合同版本**（`config.py:117`，`legacy|shadow|v2`），与章节写作契约正交，本任务改用独立开关，主文档已同步。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/section_support_v3.py` | `SentenceSupportItem`、`SectionSentenceSupport`、`materialize_v3`（提交 1） |
| `apps/api/mo_api/models/reader_report.py` 新增 `NarrativeSectionProse` | 只含正文字段的写作输出（提交 2） |
| 新建 `prompts/reader_report/section_prose.v1.md`、`section_sentence_support.v1.md` | 两个提示词（提交 2） |
| `services/reader_report_prompts.py` | `PROMPT_NAMES` 与两个构造函数（提交 2） |
| `services/reader_report_llm.py` | `ReaderReportSectionWriter` 在 v3 下走两次调用（提交 3） |
| `services/reader_report_pipeline.py` | `_PROMPT_ROUTES` 加 `section_prose_write`、`section_sentence_support`（提交 3） |
| `config.py`、`.env.example`、`README.md`、`docs/context/MO_Backend.md` | `report_section_write_contract: Literal["bindings", "prose_then_ids"] = "bindings"`（提交 3） |
| 测试 | `test_section_support_v3.py`（提交 1）；`test_reader_report_llm.py` v3 用例（提交 3）；`test_reader_report_prompts.py`（提交 2） |
| 提交 4 | 只写文档：A/B 方案与退役时间表（`docs/maintenance` 新记录） |

## 4. 逐步修改

### 提交 1：物化纯函数（已离线验证，2 个用例通过）

新建 `services/section_support_v3.py`：

```python
"""Section writing v3 (P1-20): the model writes prose only; a second bounded call
selects kind + support per server-owned sentence_id. Coordinates never leave the
server. Pure materialization; no model calls here."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..models.reader_report import (
    NarrativeAnchorBinding,
    NarrativeClaimAnchor,
    NarrativeSectionDraft,
    NarrativeSentence,
    NarrativeSentenceField,
    NarrativeSentenceKind,
)
from .sentence_units import sentence_units


class SentenceSupportItem(BaseModel):
    sentence_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    kind: NarrativeSentenceKind
    anchors: list[NarrativeAnchorBinding] = Field(default_factory=list, max_length=2)


class SectionSentenceSupport(BaseModel):
    sentences: list[SentenceSupportItem] = Field(default_factory=list, max_length=48)


def materialize_v3(
    prose: NarrativeSectionDraft,
    support: SectionSentenceSupport,
) -> tuple[NarrativeSectionDraft, list[str]]:
    """Returns the draft plus unknown/duplicate sentence ids (ignored, logged by caller).
    Sentences the model skipped become CLAIM with no anchors, so the existing
    bounded anchor repair (or the ledger) handles them; nothing is silently exempt."""
    units = sentence_units(prose)
    by_id = {unit.sentence_id: unit for unit in units}
    chosen: dict[str, SentenceSupportItem] = {}
    rejected: list[str] = []
    for item in support.sentences:
        if item.sentence_id not in by_id or item.sentence_id in chosen:
            rejected.append(item.sentence_id)
            continue
        chosen[item.sentence_id] = item
    annotations: list[NarrativeSentence] = []
    anchors: list[NarrativeClaimAnchor] = []
    for unit in units:
        item = chosen.get(unit.sentence_id)
        kind = item.kind if item is not None else NarrativeSentenceKind.CLAIM
        annotations.append(NarrativeSentence(location=unit.location, text=unit.text, kind=kind))
        for binding in (item.anchors if item is not None else []):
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
    draft = prose.model_copy(update={"sentence_annotations": annotations, "claim_anchors": anchors})
    return NarrativeSectionDraft.model_validate(draft.model_dump()), rejected
```

新建 `tests/unit/test_section_support_v3.py`：

```python
from mo_api.services.section_support_v3 import SectionSentenceSupport, materialize_v3
from mo_api.services.sentence_units import sentence_units
from mo_api.tests.unit.test_reader_report_validation import _draft

_FIELDS = {"claim_id", "evidence_ids", "label", "relationship", "requires_user_review"}


def _prose_and_support():
    full = _draft("conclusion")
    prose = full.model_copy(update={"sentence_annotations": [], "claim_anchors": []}, deep=True)
    by_location = {a.location.model_dump_json(): a for a in full.claim_anchors}
    kinds = {s.location.model_dump_json(): s.kind.value for s in full.sentence_annotations}
    items = [
        {
            "sentence_id": unit.sentence_id,
            "kind": kinds[unit.location.model_dump_json()],
            "anchors": [by_location[unit.location.model_dump_json()].model_dump(mode="json", include=_FIELDS)],
        }
        for unit in sentence_units(prose)
    ]
    return full, prose, items


def test_round_trip_reproduces_the_v2_draft():
    full, prose, items = _prose_and_support()
    draft, rejected = materialize_v3(prose, SectionSentenceSupport.model_validate({"sentences": items}))
    assert rejected == []
    assert draft.sentence_annotations == full.sentence_annotations
    assert [a.model_dump(include=_FIELDS | {"location"}) for a in draft.claim_anchors] == [
        a.model_dump(include=_FIELDS | {"location"}) for a in full.claim_anchors
    ]


def test_unknown_duplicate_and_missing_ids():
    _full, prose, items = _prose_and_support()
    payload = {"sentences": [items[0], items[0], {**items[1], "sentence_id": "f" * 12}]}
    draft, rejected = materialize_v3(prose, SectionSentenceSupport.model_validate(payload))
    assert rejected == [items[0]["sentence_id"], "f" * 12]
    assert len(draft.sentence_annotations) == len(items)
    assert [s.kind.value for s in draft.sentence_annotations[1:]] == ["claim"] * (len(items) - 1)
    assert len(draft.claim_anchors) == 1
```

第一个用例证明：用 v3 的“正文 + 按 id 选支撑”可以无损还原现有 v2 草稿（标注与锚点完全一致），所以下游阶段不需要任何改动。

### 提交 2：模型与提示词

- `NarrativeSectionProse`：复制 `NarrativeSectionGeneration` 的正文字段（`section_key, title, lead, paragraphs, teaching_examples, misconception_corrections, project_implications, limitations, follow_up_questions`）与 `_paragraph_anchor_integrity` 校验器，**不含** `sentence_bindings/claim_anchors/sentence_annotations`。
- `section_prose.v1.md`：复制 `section.v1.md` 中关于写作质量、证据边界、语言与受众的段落；删除所有关于 `sentence_bindings`、`location`、`kind`、`anchors` 的内容；schema 段只给正文字段。必须保留 `## Structured output schema`、`Chinese (zh)`、`undergraduate and graduate`（提示词测试要求）。
- `section_sentence_support.v1.md`：结构参照 P1-10 的 `section_anchor_repair_by_id.v1.md`：输入 `sentences: [{sentence_id, text}]` 与 `allowed_anchor_catalog`；要求“对每个 `sentence_id` 返回一项，`kind` 取 8 个枚举之一，需证据的种类（claim/runtime_claim/source_attributed_claim）必须给出目录内的锚点，否则用 `relationship: gap` 并 `label: pending`；不得返回 location；不得编造 id”。schema：`{"sentences":[{"sentence_id":"0123456789ab","kind":"claim","anchors":[{"claim_id":"string","evidence_ids":["string"],"label":"fact","relationship":"support","requires_user_review":false}]}]}`。
- `reader_report_prompts.py`：`PROMPT_NAMES` 加两个名字；`build_section_prose_messages(outline, packet, ...)` 复用 `build_section_messages` 的 payload；`build_section_sentence_support_messages(outline, packet, *, sentences)` 仿照 P1-10 的 `build_section_anchor_repair_by_id_messages`。

### 提交 3：写作接线（默认关闭）

`ReaderReportSectionWriter.complete_section` 中，当 `get_settings().report_section_write_contract == "prose_then_ids"`：

```python
prose = await self._complete_structured(prose_request, NarrativeSectionProse, profile=profile,
                                        stage_name="section_write", section_key=key)
prose_draft = NarrativeSectionDraft.model_validate(prose.model_dump())   # 无标注、无锚点
sentences = [{"sentence_id": u.sentence_id, "text": u.text} for u in sentence_units(prose_draft)]
support = await self._complete_structured(support_request(sentences), SectionSentenceSupport,
                                          profile=profile, stage_name="section_write", section_key=key)
draft, rejected = materialize_v3(prose_draft, support)
if rejected:
    logger.warning("SECTION_SUPPORT_ID_REJECTED section=%s count=%d", key, len(rejected))
# 之后进入与 bindings 模式完全相同的校验 / 锚点修复 / 失败分类路径
```

核对与约束：

- 两次调用的阶段缓存键必须不同：在 `_PROMPT_ROUTES` 加 `"section_prose_write": ("section_prose", "report.section")`、`"section_sentence_support": ("section_sentence_support", "report.section")`，并在流水线章节写作阶段（默认参数 `stage_name: str = "section_write"` 出现在 `reader_report_pipeline.py:419` 与 `:1318`；阶段指纹对 `section_write` 的特殊处理在 `:710`）按模式选择阶段名，同时把 `:710` 的集合扩展到两个新阶段名。**不要**复用 `section_write` 的缓存键，否则旧缓存会被错误命中。
- 费用：v3 每章 2 次调用（旧契约 1 次 + 可能的修复/整章重写）。新增调用必须计入现有预算与付费确认；不新增独立审批。
- 恢复：进行中的旧 operation 继续按旧契约完成（读取 operation 记录的契约；`rg -n "reader_contract_version" apps/api/mo_api/services`），不跨契约续跑。
- 测试（假网关，`AsyncFakeGateway`，参照 P1-09 §6 的写法）：v3 模式下两次调用、最终草稿通过校验；第二次调用返回未知 id 时有 `SECTION_SUPPORT_ID_REJECTED` 日志且走锚点修复；`bindings` 模式下调用次数与现在一致。

### 提交 4：A/B 与退役（只写文档）

在 `docs/maintenance/` 新建 A/B 方案：同一组 3 个已授权任务，`bindings` 与 `prose_then_ids` 各跑一次；指标：快照产出率、每章模型调用次数与 token、`BINDING_INVALID`/`MODEL_OUTPUT_CONTRACT_INVALID` 次数、账本 `supported` 比例、人工抽检。**真实运行需负责人按次授权预算。** 通过后另开任务切默认，并写明退役时间表（v3 默认 + 1 个版本周期后，新提示词不再请求 `sentence_bindings`；再 1 个周期后删除字段与 P1-09 容错代码）。

## 5. 不要改动

- 默认值 `bindings`；`section.v1.md`（改动会改变提示词哈希与缓存）。
- `NarrativeSectionDraft`、`NarrativeSentenceLocation`（服务器内部坐标与前端渲染仍依赖它们）。
- 锚点修复、grounding、编辑、门禁、证据账本的逻辑。
- 不运行 `live_model` 测试，不做真实调用。

## 6. 测试

```bash
# 第 1 级（每次提交前，仓库根、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 0 级（每一步）：针对性
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_section_support_v3.py apps/api/mo_api/tests/unit/test_reader_report_prompts.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n 2 apps/api/mo_api/tests/unit/test_reader_report_llm.py apps/api/mo_api/tests/unit/test_reader_report_pipeline.py
# 第 2 级（仅在触发条件满足时，每个任务一次；见 README §3）：快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```

## 7. 验收清单

- [ ] `bindings` 默认下所有既有测试不变。
- [ ] v3 模式下模型输出中没有任何 `location`；最终草稿与 v2 结构相同，下游无改动。
- [ ] 未知/重复 id 不崩溃、可观测。
- [ ] 两个新阶段有独立缓存键。
- [ ] A/B 方案文档就绪；切默认另开任务并有负责人确认。

## 8. 回滚

`REPORT_SECTION_WRITE_CONTRACT=bindings` 立即恢复；或回退提交。新提示词不影响旧提示词哈希。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-20（第 N 步，共 4 步）：章节写作 v3——模型先只写正文，再按服务器 sentence_id 选 kind 与支撑，坐标完全由服务器生成。默认关闭（REPORT_SECTION_WRITE_CONTRACT=bindings）。说明与代码在 docs/maintenance/refactor-tasks/P1-20-retire-sentence-bindings.md §4。前置 P1-09、P1-10（全部）、P1-17 必须已合入，否则停止。

第 1 步：新建 services/section_support_v3.py 与 tests/unit/test_section_support_v3.py，照抄。提交。
第 2 步：models/reader_report.py 加 NarrativeSectionProse；新建 section_prose.v1.md、section_sentence_support.v1.md；PROMPT_NAMES 与两个构造函数。不要改 section.v1.md。提交。
第 3 步：config 加 report_section_write_contract（默认 bindings）；ReaderReportSectionWriter 在 prose_then_ids 下走两次调用并 materialize_v3；_PROMPT_ROUTES 加两个独立阶段名；加假网关测试。提交。
第 4 步：只写 A/B 与退役方案文档，不做真实调用。提交。

约束：默认 bindings；不改 NarrativeSectionDraft、Location、下游阶段、section.v1.md；不跑 live_model。
每次提交前运行：apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2；每一步只跑本任务点名的测试文件
仅在触发第 2 级时运行一次：apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```


> 2026-10-12：默认流程已改为 [P1-26 先写后引](P1-26-write-first-citation.md)；本任务的实现仅在 `REPORT_FLOW=legacy` 下生效。
