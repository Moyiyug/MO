# P1-19 以证据账本裁决发布：`REPORT_EVIDENCE_GATE_MODE=enforce`（D6、D9 已确认：合入即默认 enforce）

> 阶段：P1。对应：主文档 ARCH-001 P1-d（分级发布）；决定清单 D3、D5、D6、D9（D9 已确认：不设影子期）：[2026-10-10 证据账本调研](../2026-10-10-evidence-ledger-research-and-decisions.md)。
> 前置：P1-11（`publication_level`/`gap_summary` 列）、P1-17、P1-18。规模：M（4 个提交）。基线：`master` `0d74c8c`。
> **D6 已确认（2026-10-10）**：非关键论断可带可见缺口标注发布；缺口比例上限按报告类型配置（研究全景 0.40、实验规划 0.35、方法选型 0.30、复现评审 0.25、其他 0.35，**数值已确认**）。关键论断范围按 D3 已确认规则（P1-17 `is_critical`：结论、决策路径全部；方法比较中的数值指标与比较判断）。
> **D9 已确认（2026-10-10）：不设影子期。** 旧的严格坐标门禁过严、浪费，账本规则实现后直接接管：提交 4 把 `REPORT_EVIDENCE_GATE_MODE` 默认改为 `enforce`。`shadow`（旧门禁裁决 + 记录账本）只保留为调试/回滚选项；`legacy`（旧门禁、不写账本）是完全退回旧门禁的开关。不再要求 20 份报告/2 周、一致率或人工抽检。
> 真实性阻断码（跨任务引用、失效引用、把计划写成已完成等，不在 `LEDGER_ADJUDICATED_CODES` 中）在 `enforce` 下**照旧硬阻断**。D5 中“关键论断降级为 pending”仍未确认，按阻断处理。

## 1. 目标

把“句子坐标/锚点类阻断码”的裁决权从坐标契约移交给证据账本：

| 情况 | 现在（坐标契约） | `enforce` 后 |
|---|---|---|
| 真实性问题（跨任务引用、失效引用、把计划写成已完成等，即不在 `LEDGER_ADJUDICATED_CODES` 中的阻断码） | 阻断 | **仍阻断**（不变） |
| 只有坐标/锚点类阻断码，账本显示所有论断 `supported` | 阻断 | **发布** `reader_ready` |
| 关键论断（D3）`contradicted` 或 `insufficient` | 阻断 | **阻断**，原因 `EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED` |
| 非关键论断有缺口，缺口比例 ≤ 该报告类型的上限（见 §1.1） | 阻断 | **发布** `reader_ready_with_gaps`，缺口句在正文旁有可见标注，缺口清单写入 `gap_summary.gaps` |
| 缺口比例 > 上限 | 阻断 | 阻断，原因 `EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED` |
| 运维紧急关闭带缺口发布：`REPORT_GAP_PUBLICATION_ENABLED=false` | 阻断 | 阻断，原因 `EVIDENCE_LEDGER_GAPS_NOT_ALLOWED`（默认 `true`，D6 已确认） |

### 1.1 缺口比例上限（按报告类型配置；数值已确认 2026-10-10）

| 模板（`ResearchContract.template`，`models/report_support.py:42-47`；任务上为 `task.template`） | 默认上限 |
|---|---|
| `research_landscape` 研究全景 | 0.40 |
| `experiment_planning` 实验规划 | 0.35 |
| `method_selection` 方法选型 | 0.30 |
| `reproduction_review` 复现评审 | 0.25 |
| 其他/未知 | 0.35 |

分母 = 需证据的论断数（不含过渡、教学、提问、提案句）；关键论断不在容忍范围内。配置：`REPORT_GAP_RATIO_DEFAULT`（默认 0.35）与 `REPORT_GAP_RATIO_BY_TEMPLATE`（JSON，覆盖单个模板）；取值限制 0.0–0.8。

## 2. 背景（`0d74c8c`）

- 最终门禁：`services/reader_report_pipeline.py:3015-3021`；`current_publish_blockers`（`services/report_final_gate.py:13-19`）只看 `blocking=True` 且非历史草稿字段的问题。
- 质量门禁在 `_append_snapshot` 中再次读取 `validation_issues`（`reader_report_pipeline.py:1704-1712`，传入 `reader_validation_issues`；`services/research_quality.py:94-103`），所以“被账本裁决放行”的问题必须在进入 `_append_snapshot` 前把 `blocking` 置为 `False`，否则快照仍会被标成 `BLOCKED`。
- `ValidationIssue(code, message, blocking, ...)`：`services/artifact_validation.py:23-32`。
- 失败对象：`failure_for_validation(issue_codes)`（`services/report_generation_failure.py:87-91`），码需匹配 `^[A-Z][A-Z0-9_]{2,63}$`（`:94`）。
- P1-08 已取消；`LEDGER_ADJUDICATED_CODES` 只在本任务定义（集合范围【待负责人确认】，D5），保证只有一处定义。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/evidence_gate.py` | `decide_publication`（提交 1） |
| 新建 `apps/api/mo_api/tests/unit/test_evidence_gate.py` | 5 个用例（提交 1） |
| `apps/api/mo_api/config.py` | `report_evidence_gate_mode` 增加 `"enforce"`；新增 `report_gap_publication_enabled: bool = False`（提交 2） |
| `apps/api/mo_api/services/reader_report_pipeline.py` | 抽出 `_compute_ledger`；最终门禁前按模式裁决；`_append_snapshot` 写 `publication_level`/`gap_summary`（提交 2） |
| `apps/api/mo_api/models/report_v3.py` | `GapSummary` 增加 `gaps: list[GapItem]`（提交 3，P1-11 的模型上扩展） |
| `apps/web/src/types/reportV3.ts`、`features/report/components/ReportArticle.tsx` | 缺口清单展示（提交 3） |

## 4. 逐步修改

### 提交 1：纯函数（`decide_publication` 已离线验证；`gap_ratio_for` 与第 6 个用例为 2026-10-10 按 D6 补充，实施时一并跑通）

新建 `services/evidence_gate.py`：

```python
"""Ledger-based publish decision (P1-19). Pure. Only used when
REPORT_EVIDENCE_GATE_MODE=enforce, which requires owner sign-off (D5/D6)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from .evidence_ledger import ClaimVerdict, LedgerClaim

# Sentence-level grounding/location codes the ledger adjudicates instead of the
# location contract (sentence_bindings / anchor coordinates).【待负责人确认，D5】
LEDGER_ADJUDICATED_CODES = frozenset(
    {
        "GROUNDING_CRITICAL_UNRESOLVED",
        "NARRATIVE_CLAIM_ANCHOR_INVALID",
        "CLAIM_EVIDENCE_REQUIRED",
        "NUMERIC_SOURCE_CONTEXT_MISSING",
    }
)
DEFAULT_GAP_RATIO = 0.35  # D6 confirmed incl. per-template numbers (2026-10-10)
GAP_RATIO_BY_TEMPLATE = {
    "research_landscape": 0.40,
    "experiment_planning": 0.35,
    "method_selection": 0.30,
    "reproduction_review": 0.25,
}


def gap_ratio_for(
    template: str | None,
    *,
    overrides: Mapping[str, float] | None = None,
    default: float = DEFAULT_GAP_RATIO,
) -> float:
    table = {**GAP_RATIO_BY_TEMPLATE, **(overrides or {})}
    value = table.get(template or "", default)
    return min(max(float(value), 0.0), 0.8)

Level = Literal["reader_ready", "reader_ready_with_gaps", "blocked"]


@dataclass(frozen=True)
class GateDecision:
    publish: bool
    level: Level
    reasons: tuple[str, ...] = ()
    gaps: tuple[dict[str, str], ...] = field(default_factory=tuple)
    adjudicated_codes: tuple[str, ...] = ()


def decide_publication(
    blocking_codes: Sequence[str],
    claims: Sequence[LedgerClaim],
    verdicts: Mapping[str, ClaimVerdict],
    *,
    allow_gaps: bool,
    max_gap_ratio: float = DEFAULT_GAP_RATIO,
) -> GateDecision:
    integrity = sorted({c for c in blocking_codes if c not in LEDGER_ADJUDICATED_CODES})
    adjudicated = tuple(sorted({c for c in blocking_codes if c in LEDGER_ADJUDICATED_CODES}))
    if integrity:
        return GateDecision(False, "blocked", tuple(integrity), adjudicated_codes=adjudicated)
    critical_bad = [
        c for c in claims if c.criticality == "critical" and verdicts[c.claim_key] != "supported"
    ]
    if critical_bad:
        return GateDecision(
            False, "blocked", ("EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED",), adjudicated_codes=adjudicated,
        )
    gaps = tuple(
        {
            "claim_key": c.claim_key,
            "section_key": c.section_key,
            "sentence_id": c.sentence_id,
            "verdict": verdicts[c.claim_key],
        }
        for c in claims
        if verdicts[c.claim_key] != "supported"
    )
    if not gaps:
        return GateDecision(True, "reader_ready", adjudicated_codes=adjudicated)
    if not allow_gaps:
        return GateDecision(False, "blocked", ("EVIDENCE_LEDGER_GAPS_NOT_ALLOWED",), gaps, adjudicated)
    if claims and len(gaps) / len(claims) > max_gap_ratio:
        return GateDecision(False, "blocked", ("EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED",), gaps, adjudicated)
    return GateDecision(True, "reader_ready_with_gaps", (), gaps, adjudicated)
```

新建 `tests/unit/test_evidence_gate.py`（6 个用例）：

```python
from mo_api.services.evidence_gate import decide_publication
from mo_api.services.evidence_ledger import LedgerClaim


def _claim(i: int, critical: bool = False) -> LedgerClaim:
    return LedgerClaim(
        claim_key=f"s:{i:012d}", section_key="method_comparison" if not critical else "conclusion",
        sentence_id=f"{i:012d}", block_id="lead", ordinal=0, text=f"t{i}",
        text_hash="sha256:" + "0" * 64, kind="claim",
        criticality="critical" if critical else "non_critical", support_claim_ids=(),
    )


CLAIMS = [_claim(0, critical=True)] + [_claim(i) for i in range(1, 10)]
ALL_OK = {c.claim_key: "supported" for c in CLAIMS}


def test_integrity_code_blocks_even_if_ledger_is_clean():
    d = decide_publication(["EVIDENCE_TASK_MISMATCH"], CLAIMS, ALL_OK, allow_gaps=True)
    assert (d.publish, d.level, d.reasons) == (False, "blocked", ("EVIDENCE_TASK_MISMATCH",))


def test_ledger_overrides_location_contract_codes_when_all_supported():
    d = decide_publication(["NARRATIVE_CLAIM_ANCHOR_INVALID"], CLAIMS, ALL_OK, allow_gaps=False)
    assert (d.publish, d.level) == (True, "reader_ready")
    assert d.adjudicated_codes == ("NARRATIVE_CLAIM_ANCHOR_INVALID",)


def test_critical_claim_not_supported_blocks():
    verdicts = {**ALL_OK, CLAIMS[0].claim_key: "insufficient"}
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True)
    assert d.reasons == ("EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED",)


def test_non_critical_gap_needs_sign_off_switch():
    verdicts = {**ALL_OK, CLAIMS[5].claim_key: "contradicted"}
    assert decide_publication([], CLAIMS, verdicts, allow_gaps=False).reasons == (
        "EVIDENCE_LEDGER_GAPS_NOT_ALLOWED",
    )
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True)
    assert (d.publish, d.level) == (True, "reader_ready_with_gaps")
    assert [g["verdict"] for g in d.gaps] == ["contradicted"]


def test_gap_ratio_cap():
    verdicts = {**ALL_OK, **{c.claim_key: "insufficient" for c in CLAIMS[1:4]}}  # 3/10
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True, max_gap_ratio=0.25)
    assert d.reasons == ("EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED",)
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True, max_gap_ratio=0.40)
    assert (d.publish, d.level) == (True, "reader_ready_with_gaps")


def test_gap_ratio_per_template_and_clamp():
    from mo_api.services.evidence_gate import gap_ratio_for

    assert gap_ratio_for("research_landscape") == 0.40
    assert gap_ratio_for("reproduction_review") == 0.25
    assert gap_ratio_for(None) == 0.35
    assert gap_ratio_for("method_selection", overrides={"method_selection": 0.5}) == 0.5
    assert gap_ratio_for("x", overrides={"x": 2.0}) == 0.8
```

### 提交 2：门禁接线（签字后）

以下是接线草图，**未在临时工作树中跑通**，实施时按“核对”逐条确认：

1. `config.py`：

```python
    report_evidence_gate_mode: Literal["legacy", "shadow", "enforce"] = "shadow"  # 提交 4 改为 "enforce"
    report_gap_publication_enabled: bool = True    # D6 已确认；false = 运维紧急关闭带缺口发布
    report_gap_ratio_default: float = Field(default=0.35, ge=0.0, le=0.8)
    report_gap_ratio_by_template: dict[str, float] = Field(default_factory=dict)  # JSON，覆盖 GAP_RATIO_BY_TEMPLATE
```

2. 把 P1-17 `_record_evidence_ledger` 里“抽取 → grounding 立场 → 合并 P1-18 判官结果 → summarize”的部分抽成一个方法，两处共用：

```python
    def _compute_ledger(self, *, outline, drafts, reviews):
        from .evidence_ledger import (
            CRITICAL_SECTIONS, apply_grounding_review, extract_claims, summarize,
        )
        critical_ids = [
            claim_id
            for plan in outline.chapter_plans
            if str(getattr(plan.section_key, "value", plan.section_key)) in CRITICAL_SECTIONS
            for claim_id in plan.required_claim_ids
        ]
        claims, links = extract_claims(drafts, critical_claim_ids=critical_ids)
        final_review = next((r for r in reversed(reviews) if isinstance(r, GroundingReview)), None)
        links = apply_grounding_review(claims, links, final_review)
        judged = getattr(self, "_claim_stance_links", None) or {}
        links = [judged.get((l.claim_key, l.evidence_id, l.support_claim_id), l) for l in links]
        verdicts, summary = summarize(claims, links)
        return claims, links, verdicts, summary
```

   `_record_evidence_ledger` 改为调用它（行为不变；P1-17 的 3 个挂钩测试必须仍然通过）。

3. `_generate_for_operation`：把 P1-18 的 `await self._judge_claim_stance(...)` **移到** `if current_publish_blockers(validation_issues):`（`:3015`）之前（`enforce` 需要判官结果参与裁决；`shadow` 下位置变化不影响结果）。然后把原来的

```python
        if current_publish_blockers(validation_issues):
            from .report_generation_failure import failure_for_validation

            raise ReaderReportPipelineError(...)
```

   替换为：

```python
        self._ledger_decision = None
        if get_settings().report_evidence_gate_mode == "enforce":
            from .evidence_gate import decide_publication, gap_ratio_for
            from .report_generation_failure import failure_for_validation

            blockers = current_publish_blockers(validation_issues)
            claims, _links, verdicts, _summary = self._compute_ledger(
                outline=outline, drafts=edited, reviews=reviews,
            )
            decision = decide_publication(
                [issue.code for issue in blockers], claims, verdicts,
                allow_gaps=get_settings().report_gap_publication_enabled,
                max_gap_ratio=gap_ratio_for(
                    self.context.task.template,
                    overrides=get_settings().report_gap_ratio_by_template,
                    default=get_settings().report_gap_ratio_default,
                ),
            )
            logger.info(
                "REPORT_EVIDENCE_GATE task=%s publish=%s level=%s reasons=%s adjudicated=%s gaps=%d",
                task_id, decision.publish, decision.level,
                ",".join(decision.reasons) or "-", ",".join(decision.adjudicated_codes) or "-",
                len(decision.gaps),
            )
            if not decision.publish:
                raise ReaderReportPipelineError(
                    "Reader-ready evidence ledger gate is blocked",
                    failure=failure_for_validation(
                        [*decision.reasons, *[issue.code for issue in blockers]]
                    ),
                )
            validation_issues = [
                issue.model_copy(update={"blocking": False})
                if issue.blocking and issue.code in decision.adjudicated_codes
                else issue
                for issue in validation_issues
            ]
            self._ledger_decision = decision
        if current_publish_blockers(validation_issues):
            from .report_generation_failure import failure_for_validation

            raise ReaderReportPipelineError(
                "Reader-ready deterministic validation is blocked",
                failure=failure_for_validation([issue.code for issue in validation_issues if issue.blocking]),
            )
```

   核对：

   - `rg -n "class ReaderReportPipelineError" -A12 apps/api/mo_api/services/reader_report_pipeline.py`：构造参数是否为 `(message, failure=...)`。
   - 恢复/前端对新失败码的处理：`rg -n "MODEL_OUTPUT_CONTRACT_INVALID|issue_codes" apps/api/mo_api/services/report_recovery_service.py apps/web/src`；新码只出现在 `issue_codes` 中，`code` 仍是 `MODEL_OUTPUT_CONTRACT_INVALID`，前端已有兜底文案。
   - 被放行的问题保留在 `validation_issues` 里（`blocking=False`），审计不丢失。

4. `_append_snapshot` 的 `snapshot.model_copy(update={...})`（`:1714`）中，P1-11 写入 `publication_level`/`gap_summary` 的地方改为优先使用 `self._ledger_decision`：

```python
decision = getattr(self, "_ledger_decision", None)
if decision is not None and decision.level == "reader_ready_with_gaps" and not evaluation.is_blocked:
    publication_level = PublicationLevel.READER_READY_WITH_GAPS
    gap_items = [GapItem(**gap) for gap in decision.gaps]
```

   其余情况保持 P1-11 的确定性映射。

5. 测试（`test_reader_report_pipeline.py`，用 `FakeStages` + `_PassValidator` 的变体让验证器返回一个 `NARRATIVE_CLAIM_ANCHOR_INVALID` 阻断问题，`rg -n "class _PassValidator" -A15` 参考其写法）：
   - `shadow`：仍抛 `Reader-ready deterministic validation is blocked`（行为不变）。
   - `enforce` + 账本全部 supported（monkeypatch `evidence_ledger.claim_verdict` 返回 `"supported"`）：生成快照，`publication_level == "reader_ready"`，快照 `status` 不是 `blocked`。
   - `enforce` + 关键论断 insufficient：抛错，`failure.issue_codes` 含 `EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED`。
   - `enforce` + 真实性码（如 `EVIDENCE_TASK_MISMATCH`）：抛错（不被账本放行）。
   - `enforce` + 非关键缺口（比例低于模板上限）：快照 `publication_level == "reader_ready_with_gaps"`，`gap_summary.gaps` 非空；`report_gap_publication_enabled=False` 时抛错。
   - `enforce` + 缺口比例高于模板上限（monkeypatch `report_gap_ratio_by_template={"research_landscape": 0.0}`）：抛错，`EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED`。
   - 核对：`rg -n "template" apps/api/mo_api/models/task.py` 确认任务模型上的模板字段名（`0d74c8c` 为 `template: str | None`，`:40`、`:72`）；流水线里已有 `self.context.task.template` 的用法（`reader_report_pipeline.py:1694`，缺省按 `research_landscape`）。

### 提交 3：缺口展示（签字后）

- `models/report_v3.py`：

```python
class GapItem(BaseModel):
    claim_key: str
    section_key: str
    sentence_id: str
    verdict: Literal["contradicted", "insufficient"]

# GapSummary 增加：
    gaps: list[GapItem] = Field(default_factory=list, max_length=200)
```

- 前端 `types/reportV3.ts` 同步；`ReportArticle.tsx` 在 P1-11 的 `mo-report-gaps` 区块里按章节列出缺口数与“补研究”入口（复用现有恢复/再生成动作，不新增后端动作）。正文内逐句高亮（用 `sentence_id` 定位）留作后续，因为前端目前没有句子级 DOM 标识。
- `npm run test:contracts` 若提示 OpenAPI 变化，按仓库流程更新合同快照。

## 5. 不要改动

- 默认值：提交 2–3 为 `shadow`，提交 4 改为 `enforce`（D9 已确认）；`report_gap_publication_enabled=True`（D6 已确认）；各模板缺口上限数值已确认，改值只改 `GAP_RATIO_BY_TEMPLATE` 或配置。
- 不在 `LEDGER_ADJUDICATED_CODES` 中的任何阻断码的行为。
- 质量门禁规则本身、PlanMode/审批/付费确认（R-001、R-004）。
- 不修改账本判定常量（D3/D4）——它们由负责人决定。

## 6. 测试

```bash
# 第 1 级（每次提交前，仓库根、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 0 级（每一步）：针对性
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_evidence_gate.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n 2 apps/api/mo_api/tests/unit/test_reader_report_pipeline.py apps/api/mo_api/tests/unit/test_report_final_support.py apps/api/mo_api/tests/unit/test_report_final_feedback.py
# 第 2 级（仅在触发条件满足时，每个任务一次；见 README §3）：快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
# 提交 3 前端（apps/web；Windows 用 npm.cmd）
npm run test:contracts && npm run test:unit && npm run lint && npm run build
```

### 提交 4：默认切为 `enforce`

1. `config.py`：`report_evidence_gate_mode: Literal["legacy", "shadow", "enforce"] = "enforce"`；`.env.example` 注释写明三个值：`enforce`（默认，账本裁决）、`shadow`（调试/回滚：旧门禁裁决 + 记录账本）、`legacy`（完全退回旧门禁，不写账本）。
2. **预期会有既有测试失败**：假流水线的草稿在账本里是 `insufficient`（P1-17 参考值 `critical_not_supported=8 level=blocked`），默认 `enforce` 后它们会被阻断。处理方式：在 `test_reader_report_pipeline.py`（及其他断言旧门禁结论的测试文件）加模块级 autouse 夹具，把 `report_evidence_gate_mode` 固定为 `"legacy"`，并在夹具注释写“这些用例验证旧门禁”。**不得删除或放宽任何断言**；`enforce` 行为由提交 2 的 5 个用例覆盖。新增一个用例断言默认值为 `enforce`。
3. 核对浪费：`rg -n "final_sentence_correction|section_final_precise_regeneration|_repair" apps/api/mo_api/services/reader_report_pipeline.py`，查明哪些修复阶段由 `LEDGER_ADJUDICATED_CODES` 中的坐标类码触发。若存在，**只记录到 `MO_Process.md` 并另开小任务**（`enforce` 下跳过仅为坐标类码的修复调用），本提交不改修复逻辑。
4. 可选自检（无费用）：对 `docs/maintenance` 留存的失败草稿离线跑 `decide_publication`，把“旧阻断/新发布”“旧发布/新阻断”计数写入 `MO_Process.md`。不是上线门槛，不需要人工抽检。

## 7. 验收清单

- [x] 提交 1：纯函数测试通过，无行为变化。
- [x] 提交 2/3：PR 描述引用 D6 确认记录。
- [x] 提交 4：默认 `enforce`；`shadow`/`legacy` 可回退；旧门禁用例以 `legacy` 夹具保留且断言未放宽。
- [x] 各模板缺口上限可配置，超出范围被钳制到 0.0–0.8。
- [x] `shadow` 与 `legacy` 下旧门禁结论与现状一致。
- [x] 真实性阻断码在 `enforce` 下仍阻断。
- [x] 被放行的问题以 `blocking=False` 保留，可审计。
- [x] 缺口比例上限按模板生效。

## 8. 回滚

把 `REPORT_EVIDENCE_GATE_MODE` 设为 `shadow`（旧门禁裁决，仍记录账本）或 `legacy`（完全旧门禁）立即恢复旧行为；`REPORT_GAP_PUBLICATION_ENABLED=false` 关闭带缺口发布；也可只调低某个模板的 `REPORT_GAP_RATIO_BY_TEMPLATE`。已发布的 `reader_ready_with_gaps` 快照保持原样（它们的缺口清单是可见的）。代码回退 4 个提交即可，无迁移。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-19：以证据账本裁决发布。完整代码与草图在 docs/maintenance/refactor-tasks/P1-19-ledger-publish-gate.md §4。

第 1 步（可直接做）：新建 apps/api/mo_api/services/evidence_gate.py（decide_publication、gap_ratio_for）与 tests/unit/test_evidence_gate.py（6 个用例），照抄。提交。

第 2、3 步：D6 已确认，可以实施；这两步默认 report_evidence_gate_mode 保持 shadow。第 2 步：config 模式为 legacy|shadow|enforce，加 report_gap_publication_enabled=True、report_gap_ratio_default=0.35、report_gap_ratio_by_template；门禁按 gap_ratio_for(task.template) 取上限；抽出 _compute_ledger；把 _judge_claim_stance 调用移到最终门禁前；按文档替换门禁代码；_append_snapshot 使用 _ledger_decision；按 §4 第 5 点加 5 个流水线测试。提交。第 3 步：GapItem/GapSummary.gaps 与前端缺口清单。提交。第 4 步（D9 已确认，可直接做）：按 §4“提交 4”把默认改为 enforce，旧门禁测试加 legacy 夹具（不得删改断言），核对修复阶段浪费只记录不改。提交。

约束：第 2、3 步默认 shadow，第 4 步才改为 enforce；真实性阻断码在 enforce 下也必须阻断；不改质量门禁规则、审批、付费确认；不跑 live_model。
每次提交前运行：apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2；每一步只跑本任务点名的测试文件
仅在触发第 2 级时运行一次：apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```


> 2026-10-12：默认流程已改为 [P1-26 先写后引](P1-26-write-first-citation.md)；本任务的实现仅在 `REPORT_FLOW=legacy` 下生效。
