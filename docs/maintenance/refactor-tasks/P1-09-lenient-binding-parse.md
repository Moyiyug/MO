# P1-09 `sentence_bindings` 逐条容错解析

> 阶段：P1。对应：主文档 ARCH-001 P1-b。前置：无。规模：S。基线：`master` `0d74c8c`（2026-10-10 复核：`models/reader_report.py`、`services/reader_report_llm.py` 自 `607eb98` 起未变，行号有效）。
> **2026-10-10 修订（D9：账本直接接管）**：**保留，照常实施。** P1-19 `enforce` 之后坐标类问题不再阻断发布，但“一条坏坐标让整章结构化响应解析失败”发生在门禁之前，会导致整章重写（付费重试），账本无法裁决解析失败——本任务仍是消除这类浪费最便宜的手段。P1-20 已改为可选延后，本任务不再预设“随 P1-20 删除”。

## 1. 目标

章节写作响应中，**单条** `sentence_bindings` 坐标或字段不合法时，不再让整章响应作废：坏条目被隔离，其余照常使用；被隔离条目对应的句子由服务器补上“需要证据”的标注（`claim`），交给**已有的**有界锚点修复阶段（冻结正文，只补锚点）去绑定证据。R-003 不降低：补上的句子默认按论断处理，仍必须有证据。

## 2. 背景

- 真实失败：`section_grounding_regeneration` 因 `sentence_bindings[9].location` 不合法以 `MODEL_OUTPUT_CONTRACT_INVALID` 失败（主文档 §4.1）。
- 模型：`NarrativeSectionGeneration`（`apps/api/mo_api/models/reader_report.py:316-350`），`sentence_bindings: list[NarrativeSentenceBinding] = Field(max_length=16)`；`NarrativeSentenceLocation` 的互斥校验在 `reader_report.py:49-75`。Pydantic 整体校验，一条错误即整体 `ValidationError`。
- 解析：`ReaderReportSectionWriter` 中 `_complete_structured` 最终 `output_type.model_validate(payload)`（`apps/api/mo_api/services/reader_report_llm.py:1019-1030`），失败转为 schema 重试，只有一次机会。
- 物化：`_materialize_section_generation`（`reader_report_llm.py:350-435`）按位置把绑定还原为 `sentence_annotations` 与 `claim_anchors`；找不到对应句子的绑定被跳过。
- 已有的“有界锚点修复”：句子有标注但缺锚点时，第二次调用只补锚点、正文冻结（见测试 `tests/unit/test_reader_report_llm.py:1126-1179`）。如果句子**连标注都没有**，会走 `NARRATIVE_ANNOTATION_MISMATCH` 整章重写（更贵、更容易再错）。
- 服务器拥有的句子种类：`_SERVER_OWNED_SENTENCE_KINDS`（`reader_report_llm.py:103-110`），不含 `LEAD` 与 `PARAGRAPH`。
- 本文档的改动已在基线 `607eb98` 上原型验证：`test_reader_report_llm.py` 与 `test_reader_report_models.py` 全部通过，新增用例中坏坐标走到“锚点修复”而不是整章重写。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/models/reader_report.py` | `NarrativeSectionGeneration` 增加 `wrap` 校验器与私有属性 |
| `apps/api/mo_api/services/reader_report_llm.py` | 物化时补齐被隔离句子的标注；记录 `SENTENCE_BINDING_PARTIAL` 日志 |
| `apps/api/mo_api/tests/unit/test_reader_report_models.py`、`test_reader_report_llm.py` | 新测试 |

## 4. 逐步修改

> **提交划分**：单个提交（第 1–4 项，已原型验证）。

1. `reader_report.py` 第 9 行导入改为：

```python
from pydantic import BaseModel, Field, PrivateAttr, ValidationError, model_validator
```

2. 在 `NarrativeSectionGeneration` 的 `sentence_annotations` 字段之后、`_paragraph_anchor_integrity` 之前插入：

```python
    _binding_rejections: list[str] = PrivateAttr(default_factory=list)

    @model_validator(mode="wrap")
    @classmethod
    def _lenient_sentence_bindings(cls, data, handler):
        """Drop invalid bindings one by one instead of rejecting the whole section."""
        rejected: list[str] = []
        if isinstance(data, dict) and isinstance(data.get("sentence_bindings"), list):
            raw = data["sentence_bindings"]
            kept = []
            for index, item in enumerate(raw):
                try:
                    NarrativeSentenceBinding.model_validate(item)
                except ValidationError as exc:
                    errors = exc.errors(include_url=False, include_input=False, include_context=False)
                    rejected.append(f"{index}:{errors[0]['type'] if errors else 'invalid'}")
                    continue
                kept.append(item)
            if raw and not kept:
                # Nothing usable: keep the original payload so the detailed
                # schema errors drive the existing contract retry.
                return handler(data)
            if len(kept) > 16:
                rejected.extend(f"{index}:too_many" for index in range(16, len(kept)))
                kept = kept[:16]
            data = {**data, "sentence_bindings": kept}
        instance = handler(data)
        instance._binding_rejections = rejected
        return instance
```

   要点：
   - 记录的只有“序号:错误类型”，不含模型原文。
   - **全部条目都坏时保持原行为**（现有测试 `test_section_writer_retries_empty_compact_claim_ids` 依赖详细错误 `string_too_short`）。
   - `PrivateAttr` 不进入 JSON schema，不影响 `_schema_property_names`（`reader_report_llm.py:764-783`）。

3. `reader_report_llm.py` 的 `_materialize_section_generation`，在最后 `return NarrativeSectionDraft(...)` 之前插入：

```python
    if getattr(generated, "_binding_rejections", None) and not duplicate_locations:
        covered = {item.location.model_dump_json(): item for item in annotations}
        annotations = [
            covered.get(location.model_dump_json())
            or NarrativeSentence(
                location=location,
                text=text,
                kind=_SERVER_OWNED_SENTENCE_KINDS.get(
                    location.field, NarrativeSentenceKind.CLAIM
                ),
            )
            for location, text in expected_sentences
        ]
```

   只有发生过隔离时才补齐；模型本来就没给某句绑定的情况保持原行为（不扩大影响面）。

4. 同文件 `complete_section` 中，`generated = await self._complete_structured(...)` 之后加日志（该模块目前没有 `logger`：顶部加 `import logging` 与 `logger = logging.getLogger(__name__)`）：

```python
                            rejected = getattr(generated, "_binding_rejections", [])
                            if rejected:
                                logger.warning(
                                    "SENTENCE_BINDING_PARTIAL section=%s rejected=%d codes=%s",
                                    key,
                                    len(rejected),
                                    ",".join(rejected[:8]),
                                )
```

## 5. 不要改动

- `NarrativeSentenceLocation`、`NarrativeSentenceBinding` 的校验规则与 `max_length`。
- 失败分类、修复额度（`local_repair_used`）、最终门禁（`reader_report_pipeline.py:3001-3021`）。
- 提示词文件。
- 被补齐句子的种类不得低于 `CLAIM`（不要用 `TRANSITION`/`TEACHING` 来“绕过”证据要求）。

## 6. 测试

1. `test_reader_report_models.py`：
   - 两条绑定，一条合法（`{"location": {"field": "lead"}, "kind": "transition", "anchors": []}`），一条非法（`{"location": {"field": "paragraph"}, ...}` 缺 `paragraph_anchor`）→ 解析成功，`len(sentence_bindings) == 1`，`_binding_rejections == ["1:value_error"]`。`section_key` 用 `"conclusion"`，`paragraphs` 可为空列表。
   - 全部非法 → 仍抛 `ValidationError`。
   - 17 条合法 → 保留 16 条，`_binding_rejections == ["16:too_many"]`。
   - `"_binding_rejections"` 不出现在 `json.dumps(NarrativeSectionGeneration.model_json_schema())` 中。

2. `test_reader_report_llm.py` 新增（复制 `test_section_writer_materializes_compact_sentence_bindings` 的构造方式）：

```python
@pytest.mark.asyncio
async def test_section_writer_isolates_one_invalid_binding_location(
    prompt_loader, outline, packets,
) -> None:
    draft = _draft("conclusion")
    payload = draft.model_dump(mode="json", exclude={"sentence_annotations", "claim_anchors"})
    anchors_by_location: dict[str, list[NarrativeClaimAnchor]] = {}
    for anchor in draft.claim_anchors:
        assert anchor.location is not None
        anchors_by_location.setdefault(anchor.location.model_dump_json(), []).append(anchor)
    bindings = [
        {
            "location": annotation.location.model_dump(mode="json"),
            "kind": annotation.kind.value,
            "anchors": [
                {
                    "claim_id": a.claim_id,
                    "evidence_ids": a.evidence_ids,
                    "label": a.label.value,
                    "relationship": a.relationship.value,
                    "requires_user_review": a.requires_user_review,
                }
                for a in anchors_by_location.get(annotation.location.model_dump_json(), [])
            ],
        }
        for annotation in draft.sentence_annotations
    ]
    broken = max(i for i, b in enumerate(bindings) if b["anchors"])
    broken_key = draft.sentence_annotations[broken].location.model_dump_json()
    location = dict(bindings[broken]["location"])
    location["item_index"] = 0          # paragraph + item_index is invalid
    bindings[broken]["location"] = location
    payload["sentence_bindings"] = bindings

    def respond(_profile, _messages, index):
        if index == 0:
            return json.dumps(payload)
        return json.dumps(
            {"claim_anchors": [a.model_dump(mode="json") for a in anchors_by_location[broken_key]]}
        )

    gateway = AsyncFakeGateway(respond)
    result = await ReaderReportSectionWriter(
        gateway=gateway, prompt_loader=prompt_loader
    ).write_all(outline, {"conclusion": packets["conclusion"]})

    assert "conclusion" in result.completed
    assert len(gateway.calls) == 2
    assert "anchor repair" in gateway.calls[1]["messages"][0]["content"].casefold()
```

   注意：基线 fixture 中被破坏的句子是 `paragraph` 字段（`conclusion-p1`）；如果 fixture 变了，确保选中的是 `paragraph` 位置，否则改用把 `paragraph_anchor` 设到 list 字段上的方式制造非法坐标。

```bash
# 第 1 级（每次提交前，仓库根、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 0 级（每一步）：针对性
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n 2 apps/api/mo_api/tests/unit/test_reader_report_models.py apps/api/mo_api/tests/unit/test_reader_report_llm.py
# 第 2 级（仅在触发条件满足时，每个任务一次；见 README §3）：快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```

（Windows 把 `apps/api/.venv/bin/python` 换成 `apps/api/.venv/Scripts/python.exe`；第 2 级快速层只在满足 README §3 触发条件时每任务一次；全量本地不跑，由 CI `backend-full` 负责。）

## 7. 验收清单

- [x] 单条坏坐标 → 锚点修复（2 次调用、系统提示为 anchor repair），章节完成。
- [x] 全部坏 → 行为与改动前一致。
- [x] 日志出现 `SENTENCE_BINDING_PARTIAL`，不含模型原文。
- [x] 现有 `test_reader_report_llm.py`、`test_reader_report_models.py` 全部通过；第 1 级 testmon 通过；推送后 CI 通过。

## 8. 回滚

回退提交。无数据与契约变化（`PrivateAttr` 不持久化）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-09：章节写作响应中单条 sentence_bindings 不合法时只隔离该条，不让整章作废。代码已在任务文件 docs/maintenance/refactor-tasks/P1-09-lenient-binding-parse.md §4 给出，请照抄并放到指定位置。

1. apps/api/mo_api/models/reader_report.py：导入 PrivateAttr、ValidationError；在 NarrativeSectionGeneration 中加入 _binding_rejections 私有属性和 mode="wrap" 的 _lenient_sentence_bindings 校验器：逐条用 NarrativeSentenceBinding.model_validate 校验，坏条目记录 "序号:错误类型" 并丢弃；全部坏时直接 return handler(data) 保持原错误；超过 16 条截断并记录 too_many。
2. apps/api/mo_api/services/reader_report_llm.py 的 _materialize_section_generation：仅当 generated._binding_rejections 非空且没有重复位置时，按 expected_sentences 顺序补齐缺失标注，种类用 _SERVER_OWNED_SENTENCE_KINDS.get(field, NarrativeSentenceKind.CLAIM)。
3. 同文件 complete_section 中解析成功后，如有 _binding_rejections，logger.warning("SENTENCE_BINDING_PARTIAL section=%s rejected=%d codes=%s", ...)，不记录模型原文。
4. 在 test_reader_report_models.py 加 4 个模型测试，在 test_reader_report_llm.py 加 test_section_writer_isolates_one_invalid_binding_location（代码见任务文件 §6）。
5. 不要修改 Location/Binding 校验规则、失败分类、修复额度、最终门禁或提示词。补齐的句子种类不能低于 CLAIM。
6. 每一步只跑点名测试文件；每次提交前运行 apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2；仅触发第 2 级时运行 apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2。
```
