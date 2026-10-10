# ❌ 已取消（2026-10-10，负责人决定 D9：不设影子期）

> **不要实施本任务。** 它只为影子期积累观测数据；负责人决定账本规则实现后直接接管发布（P1-19 默认 `enforce`），观测数据不再需要。`DEGRADABLE_CODES` 的唯一定义改为 P1-19 `services/evidence_gate.py` 中的 `LEDGER_ADJUDICATED_CODES`。以下原文仅作历史记录。

---

# P1-08 报告句子分级“影子判定”（只记录，不拦截）

> 阶段：P1。对应：主文档 ARCH-001 P1-a。前置：无。规模：M。基线：`master` `0d74c8c`（2026-10-10 复核：涉及文件自 `607eb98` 起未变，仅最终门禁行号为 `:3015`）。
> **2026-10-10 修订（证据账本决定）**：本任务是“最早可做、零依赖”的过渡观测。论断级的权威判定改由证据账本（P1-17 影子账本 → P1-19 裁决）提供；本任务的 `DEGRADABLE_CODES` 同时作为 P1-19 的 `LEDGER_ADJUDICATED_CODES`（单一定义，【待负责人确认】）。P1-17 上线并稳定一个版本周期后，`REPORT_SHADOW_GRADE` 日志可删除（另开小任务）。

## 1. 目标

在报告流水线最终门禁**之前**，对当前草稿做一次确定性的句子分级与“如果按新策略会是哪一档发布”的判定，**只写一行结构化日志**，不改变任何发布结果、不写数据库、不调用模型。用这些数据量化“本可带缺口发布却被整份阻断”的比例，为 P1-10/P1-11 提供依据。

## 2. 背景

- 最终门禁：`apps/api/mo_api/services/reader_report_pipeline.py:3015-3021`，只要 `current_publish_blockers(validation_issues)` 非空就抛 `Reader-ready deterministic validation is blocked`，不写快照；否则 `_append_snapshot`（`:3022-3029`）。
- `edited` 是 `dict[CanonicalSectionKey, NarrativeSectionDraft]`（`:2789` 起）；`validation_issues` 是 `ValidationIssue` 列表（`services/artifact_validation.py:23-32`，字段 `code`、`blocking`、`section_key`）。
- `current_publish_blockers`：`services/report_final_gate.py:13-19`。
- 句子枚举已存在：`iter_narrative_sentences(draft)`（`services/reader_report_validation.py:1204`）返回 `(location, text)`。
- 草稿上：`sentence_annotations[].kind`（`NarrativeSentenceKind`，`models/reader_report.py:37-46`），`claim_anchors[]`（`location`、`evidence_ids`、`label`，`reader_report.py:259-275`）。需要证据的种类为 `CLAIM`、`RUNTIME_CLAIM`、`SOURCE_ATTRIBUTED_CLAIM`（`reader_report_validation.py:2218-2220`）。
- 校验码（`reader_report_validation.py`、`artifact_validation.py` 中出现的）。本任务把其中**与单句证据相关、理论上可降级**的码列为“可降级”，其余一律视为“真实性问题，不可降级”（保守）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/report_shadow_grading.py` | 纯函数分级 |
| `apps/api/mo_api/services/reader_report_pipeline.py` | 门禁前调用一次（try/except 包裹） |
| 新建 `apps/api/mo_api/tests/unit/test_report_shadow_grading.py` | 单测 |

## 4. 逐步修改

1. `report_shadow_grading.py`：

```python
"""Shadow sentence grading. Read-only: never changes publication."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from ..models.enums import ClaimLabel
from ..models.reader_report import NarrativeSectionDraft, NarrativeSentenceKind
from .reader_report_validation import iter_narrative_sentences

Verdict = Literal["supported", "weak", "unsupported", "not_required"]
Level = Literal["reader_ready", "reader_ready_with_gaps", "blocked"]

_EVIDENCE_KINDS = {
    NarrativeSentenceKind.CLAIM,
    NarrativeSentenceKind.RUNTIME_CLAIM,
    NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM,
}
# Sentence-level grounding codes that a gap-aware policy could degrade.
# Everything else that blocks is treated as an integrity failure.
DEGRADABLE_CODES = frozenset(
    {
        "GROUNDING_CRITICAL_UNRESOLVED",
        "NARRATIVE_CLAIM_ANCHOR_INVALID",
        "CLAIM_EVIDENCE_REQUIRED",
        "NUMERIC_SOURCE_CONTEXT_MISSING",
    }
)


@dataclass(frozen=True)
class ShadowGrade:
    verdicts: Counter = field(default_factory=Counter)
    level: Level = "reader_ready"
    degradable_codes: tuple[str, ...] = ()
    integrity_codes: tuple[str, ...] = ()


def grade_sentence(kind: NarrativeSentenceKind | None, anchors: Sequence) -> Verdict:
    if kind is not None and kind not in _EVIDENCE_KINDS:
        return "not_required"
    with_evidence = [a for a in anchors if a.evidence_ids]
    if not with_evidence:
        return "unsupported"
    if all(a.label is ClaimLabel.PENDING or a.requires_user_review for a in with_evidence):
        return "weak"
    return "supported"


def grade_drafts(drafts: Mapping[str, NarrativeSectionDraft], blocking_codes: Sequence[str]) -> ShadowGrade:
    verdicts: Counter = Counter()
    for draft in drafts.values():
        kinds = {a.location.model_dump_json(): a.kind for a in draft.sentence_annotations}
        anchors: dict[str, list] = {}
        for anchor in draft.claim_anchors:
            if anchor.location is not None:
                anchors.setdefault(anchor.location.model_dump_json(), []).append(anchor)
        for location, _text in iter_narrative_sentences(draft):
            key = location.model_dump_json()
            verdicts[grade_sentence(kinds.get(key), anchors.get(key, []))] += 1
    degradable = tuple(sorted({c for c in blocking_codes if c in DEGRADABLE_CODES}))
    integrity = tuple(sorted({c for c in blocking_codes if c not in DEGRADABLE_CODES}))
    if integrity:
        level: Level = "blocked"
    elif degradable or verdicts["unsupported"] or verdicts["weak"]:
        level = "reader_ready_with_gaps"
    else:
        level = "reader_ready"
    return ShadowGrade(verdicts, level, degradable, integrity)
```

   注意：`kinds.get(key)` 为 `None`（句子没有标注）时按“需要证据”处理（`grade_sentence` 中 `kind is None` 不会返回 `not_required`）。

2. `reader_report_pipeline.py`，在 `if current_publish_blockers(validation_issues):`（`:3015`）**之前**插入：

```python
        try:
            from .report_shadow_grading import grade_drafts

            blockers = current_publish_blockers(validation_issues)
            shadow = grade_drafts(edited, [issue.code for issue in blockers])
            logger.info(
                "REPORT_SHADOW_GRADE task=%s old_blocked=%s level=%s supported=%d weak=%d "
                "unsupported=%d not_required=%d degradable=%s integrity=%s",
                task_id,
                bool(blockers),
                shadow.level,
                shadow.verdicts["supported"],
                shadow.verdicts["weak"],
                shadow.verdicts["unsupported"],
                shadow.verdicts["not_required"],
                ",".join(shadow.degradable_codes) or "-",
                ",".join(shadow.integrity_codes) or "-",
            )
        except Exception:  # shadow grading must never affect publication
            logger.exception("REPORT_SHADOW_GRADE failed")
```

   所在方法是 `_generate_for_operation(self, task_id: str)`（`reader_report_pipeline.py:2619`），`task_id`、`edited`、`validation_issues` 都在作用域内。该模块目前没有 `logger`：在 `from __future__ import annotations` 后加 `import logging`，在 `_T = TypeVar("_T")`（`:117`）下一行加 `logger = logging.getLogger(__name__)`（P1-17 用同一位置；先 `rg -n "^logger" apps/api/mo_api/services/reader_report_pipeline.py`，已有就不要重复加）。

## 5. 不要改动

- 门禁条件、异常、快照写入；任何模型调用。
- 不新增表（落库由 P1-16/P1-17 的证据账本负责，需在 P1-06 之后）。
- 日志中不得包含句子原文、证据内容、模型输出。

## 6. 测试

`test_report_shadow_grading.py`：用 `tests/unit/test_reader_report_llm.py` 中 `_draft("conclusion")` 的构造思路（或直接 `from mo_api.tests.unit.test_reader_report_llm import _draft`，若导入代价可接受）构造草稿：

1. 基线 fixture `_draft("conclusion")` 的 3 个句子种类都是不需要证据的种类（实测：`{'not_required': 3}`、`reader_ready`）。先 `d = _draft("conclusion").model_copy(deep=True)`，把每个 `d.sentence_annotations[i].kind` 设为 `NarrativeSentenceKind.CLAIM`：无阻断码时应为 `reader_ready`、`{'supported': 3}`（已实测）。
2. 在第 1 步基础上 `d.claim_anchors = []` → `{'unsupported': 3}`、`reader_ready_with_gaps`（已实测）。
3. 阻断码 `["GROUNDING_CRITICAL_UNRESOLVED"]` → `reader_ready_with_gaps`，`degradable_codes` 含该码。
4. 阻断码 `["EVIDENCE_TASK_MISMATCH"]` → `blocked`，`integrity_codes` 含该码。
5. `grade_sentence(NarrativeSentenceKind.TRANSITION, [])` → `not_required`；`grade_sentence(None, [])` → `unsupported`。
6. 流水线挂钩：monkeypatch `report_shadow_grading.grade_drafts` 抛 `RuntimeError`，跑一条现有的“流水线成功写快照”的测试路径（`rg -n "_append_snapshot|Reader-ready deterministic validation is blocked" apps/api/mo_api/tests -l` 找一个），断言结果不变。

```bash
# 每一步（仓库根）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n auto
# 针对性
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_report_shadow_grading.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n auto apps/api/mo_api/tests/unit/test_reader_report_pipeline.py
# 提交前快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n auto
```

（Windows 把 `apps/api/.venv/bin/python` 换成 `apps/api/.venv/Scripts/python.exe`；全量层由 CI `backend-full` 负责，本地只在任务或用户明确要求时跑。）

## 7. 验收清单

- [ ] 纯函数测试通过；挂钩异常不影响流水线结果。
- [ ] 日志一行、无原文；门禁与快照行为不变。
- [ ] `MO_Process.md` 记录 `DEGRADABLE_CODES` 的选择理由，并注明“需产品负责人确认哪些码可降级”（与 P1-19 共用，见[决定清单](../2026-10-10-evidence-ledger-research-and-decisions.md)）。

## 8. 回滚

回退提交。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-08：报告句子分级“影子判定”，只写日志，不改变发布结果。

1. 新建 apps/api/mo_api/services/report_shadow_grading.py，照抄任务文件 docs/maintenance/refactor-tasks/P1-08-report-shadow-grading.md §4 第 1 步的代码：grade_sentence(kind, anchors) 返回 supported/weak/unsupported/not_required；grade_drafts(drafts, blocking_codes) 汇总各句判定，并按 DEGRADABLE_CODES 把阻断码分为可降级与真实性两类，算出 level（有真实性码 → blocked；有可降级码或 weak/unsupported 句 → reader_ready_with_gaps；否则 reader_ready）。
2. 在 apps/api/mo_api/services/reader_report_pipeline.py 最终门禁 if current_publish_blockers(validation_issues): 之前，用 try/except Exception 包裹调用 grade_drafts(edited, 阻断码列表)，logger.info 一行 REPORT_SHADOW_GRADE（只含计数与码，不含原文）；异常时 logger.exception 后继续。
3. 新建 tests/unit/test_report_shadow_grading.py，覆盖任务文件 §6 的 6 种情况。
4. 不要改门禁条件、快照写入、模型调用，不要新增表。
5. 每步运行 apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n auto；提交前运行 apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n auto。
```
