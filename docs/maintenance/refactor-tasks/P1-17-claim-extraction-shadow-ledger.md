# P1-17 论断抽取与证据账本落库（复用 grounding 判定为基线；P1-19 合入前只记录）

> 阶段：P1。对应：主文档 ARCH-001（证据账本）；决定清单见 [2026-10-10 证据账本调研](../2026-10-10-evidence-ledger-research-and-decisions.md)。
> 前置：P1-10 提交 1（`services/sentence_units.py`）、P1-16（账本表）。规模：M（2 个提交）。基线：`master` `0d74c8c`。
> **2026-10-10（D9 已确认：不设影子期）**：本任务是账本的计算与落库基础，不再承担“积累影子期数据”的目的；`shadow` 只是 P1-19 合入前的临时默认，P1-19 合入后默认改为 `enforce`。离线回放（§6 末尾）仍可选做，用于自检，不是上线门槛。
> **不调用任何模型、不改变任何发布结论。** 立场主路径是 P1-18 的 DeepSeek 判官（D1 已确认 B）；本任务的 grounding 复用是**影子基线与回退**，P1-18 上线后仍保留。 默认值标注【待负责人确认 Dn】的，只改常量即可，不改结构。

## 1. 目标

1. 新建纯函数模块 `services/evidence_ledger.py`：
   - `extract_claims(drafts)`：服务器切句（P1-10 `sentence_units`），每个“需要证据”的句子成为一条论断 `LedgerClaim`（D2：一句一论断）；该句锚点中的每个 `evidence_id` 成为一条候选链接 `LedgerLink(stance="unverified")`。
   - `apply_grounding_review(claims, links, review)`：**立场基线/回退（零费用）**：把现有 grounding 评审对每个锚点的 `supported/unsupported` 映射为 `supports/neutral`。
   - `claim_verdict(links)` / `summarize(claims, links)`：汇总为 `supported / contradicted / insufficient`，以及影子发布档位。
   - `ledger_rows(...)`：转成 P1-16 的表行。
2. 叙事快照写入后（`_append_snapshot` 内 `create_next` 之后），在 `try/except` 中写账本行并记一行 `REPORT_EVIDENCE_LEDGER` 日志。失败只记 `REPORT_EVIDENCE_LEDGER_SKIPPED`，快照照常。
3. 新配置 `REPORT_EVIDENCE_GATE_MODE=legacy|shadow`（`legacy` = 旧门禁且不写账本；默认 `shadow`；P1-19 再加 `enforce` 并改为默认）。

为什么这样就能替代“坐标契约”的判定部分：论断键 `claim_key = section_key:sentence_id` 完全由服务器从**最终正文**算出，不依赖模型给的 `location`；模型给的锚点只作为“候选链接”，是否成立由立场判定决定。P1-20 再把写作阶段的坐标去掉。

## 2. 背景（`0d74c8c`）

- 快照写入：`services/reader_report_pipeline.py:1591` `_append_snapshot(task_id, outline, packets, drafts, reviews, validation_issues)`；`create_next` 在 `:1730-1733`，之后是 `ReportQualityEvaluationRepository(...).add(evaluation)`（`:1734`）。`reviews` 是 `Sequence[GroundingReview | PedagogyReview]`，最后一个 `GroundingReview` 就是最终门禁用过的评审（`:2832-3011` 中 `final_grounding` 每次更新都会 `reviews.append`）。
- 最终门禁：`:3015-3021`（只有门禁通过才会进入 `_append_snapshot`）；质量门禁 `evaluation.is_blocked` 决定 `status=BLOCKED`（`:1716-1720`）。
- grounding 评审的逐锚点结论：`GroundingBindingAssessment(section_key, location, sentence_hash, claim_id, evidence_ids, relationship, status)`（`models/reader_report.py:410-420`），由服务器按顺序绑定（`services/reader_report_llm.py:1815-1840`）。`sentence_hash` 与 `narrative_sentence_hash(text)`（`services/reader_report_validation.py:1257`）同一算法，所以评审后**又被改写**的句子会对不上 → 链接保持 `unverified`，这是有意的保守行为。
- 需要证据的句子种类：`CLAIM`、`RUNTIME_CLAIM`、`SOURCE_ATTRIBUTED_CLAIM`（`models/reader_report.py:38-46`）。没有标注的句子按 `CLAIM` 处理（保守）。
- 锚点 `relationship=gap`（`models/reader_report.py:21-24`）表示“声明缺证据”，不生成链接。
- 大纲章节计划 `ReaderReportChapterPlan.required_claim_ids`（`models/reader_report.py:83-96`）。
- `reader_report_pipeline.py` 目前没有 `logger`（P1-08 已取消，由本任务加；先 `rg -n "^logger" apps/api/mo_api/services/reader_report_pipeline.py` 确认，已有就不要重复加）。
- `config.py:117` `report_reader_contract_mode`（含义不同，**不要复用**）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/services/evidence_ledger.py` | 纯函数（下方代码照抄） |
| `apps/api/mo_api/services/reader_report_pipeline.py` | 新方法 `_record_evidence_ledger`；在 `_append_snapshot` 的 `create_next(...)` 之后调用一次；如无则加 `logger` |
| `apps/api/mo_api/config.py` | `report_evidence_gate_mode: Literal["legacy", "shadow"] = "shadow"`（放在 `report_reader_contract_mode` 下一行） |
| `.env.example`、`README.md` 配置表、`docs/context/MO_Backend.md` 报告章节 | 说明新开关与日志 |
| 新建 `apps/api/mo_api/tests/unit/test_evidence_ledger.py` | 纯函数测试 |
| `apps/api/mo_api/tests/unit/test_reader_report_pipeline.py` | 末尾追加 3 个挂钩测试 |

## 4. 逐步修改

以下代码已在 `0d74c8c` 的临时工作树中（叠加 P1-10 提交 1 的 `sentence_units.py` 与 P1-16 的表/仓储）实测：新增 7 个纯函数测试 + 3 个挂钩测试通过（2026-10-10 按 D3 追加 `is_critical` 与 8 个参数化用例：判定函数已用真实 `iter_numeric_mentions` 单独验证，8 例结果与期望一致；并入完整测试文件后需实施时再跑一次），`test_reader_report_pipeline.py`、`test_report_final_support.py` 原有用例全部通过。

### 提交 1a + 1b：纯函数模块（分两个提交）

> 拆分（2026-10-10 粒度审计）：**提交 1a** = 下面模块代码从开头到 `extract_claims` 结束（“提交 1b 从这里开始”注释标记之前）+ 测试文件中标记之前的用例；**提交 1b** = 标记之后的模块代码与用例。1a 时导入区整段照抄；若 lint 报未使用导入（F401），把只在 1b 用到的导入（如 `Counter`、`ReportLedgerClaimTable`）挪到 1b 再加。每个提交都要跑针对性测试与快速层。

新建 `services/evidence_ledger.py`：

```python
"""Report evidence ledger (ARCH-001, 2026-10-10 decision).

Claims are extracted from server-split report sentences, linked to evidence
fragments, and each link carries a stance. Pure functions: no I/O, no model
calls, never changes a gate decision by itself.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal
from uuid import uuid4

from ..models.reader_report import (
    GroundingReview,
    NarrativeSectionDraft,
    NarrativeSentenceKind,
    NarrativeSupportRelationship,
)
from ..storage.tables import ReportLedgerClaimTable, ReportLedgerLinkTable
from .reader_report_evidence import iter_numeric_mentions
from .reader_report_validation import narrative_sentence_hash
from .sentence_units import sentence_units

Stance = Literal["supports", "refutes", "neutral", "unverified"]
ClaimVerdict = Literal["supported", "contradicted", "insufficient"]
Criticality = Literal["critical", "non_critical"]
LedgerLevel = Literal["reader_ready", "reader_ready_with_gaps", "blocked"]

LEDGER_VERSION = "ledger-v1"
EVIDENCE_KINDS = frozenset(
    {
        NarrativeSentenceKind.CLAIM,
        NarrativeSentenceKind.RUNTIME_CLAIM,
        NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM,
    }
)
# D3 confirmed 2026-10-10: every evidence-required sentence in these chapters is critical.
CRITICAL_SECTIONS = frozenset({"conclusion", "decision_path"})
# D3: in method_comparison only numeric-metric claims and "X better than Y" judgments are
# critical; pure method descriptions are not.
CONDITIONAL_CRITICAL_SECTIONS = frozenset({"method_comparison"})
_NON_METRIC_UNITS = frozenset({"year", "version"})
_COMPARATIVE_RE = re.compile(
    r"(优于|劣于|好于|差于|胜过|超过|不如|领先|落后|高于|低于|快于|慢于|强于|弱于|"
    r"比.{1,24}?(更|还)?(高|低|快|慢|好|差|强|弱|准|稳|省|小|大|少|多)|"
    r"\b(better|worse|outperform\w*|underperform\w*|faster|slower|beats?|superior|inferior)\b)",
    re.IGNORECASE,
)


def has_metric_number(text: str) -> bool:
    """A measured value with a unit (%, ms, GB, x ...); years and versions are not metrics."""
    return any(unit not in _NON_METRIC_UNITS for _, unit, _ in iter_numeric_mentions(text))


def is_comparative_judgment(text: str) -> bool:
    return bool(_COMPARATIVE_RE.search(text))


def is_critical(section: str, text: str, support_ids: Iterable[str], critical_ids: set[str]) -> bool:
    if section in CRITICAL_SECTIONS or critical_ids & set(support_ids):
        return True
    if section in CONDITIONAL_CRITICAL_SECTIONS:
        return has_metric_number(text) or is_comparative_judgment(text)
    return False
# 【待负责人确认 D4】confidence floors; None confidence (grounding review) counts as trusted.
SUPPORTS_MIN_CONFIDENCE = 0.5
REFUTES_MIN_CONFIDENCE = 0.5


@dataclass(frozen=True)
class LedgerClaim:
    claim_key: str
    section_key: str
    sentence_id: str
    block_id: str
    ordinal: int
    text: str
    text_hash: str
    kind: str
    criticality: Criticality
    support_claim_ids: tuple[str, ...]


@dataclass(frozen=True)
class LedgerLink:
    claim_key: str
    evidence_id: str
    support_claim_id: str
    relationship: str
    origin: str = "model_anchor"
    stance: Stance = "unverified"
    confidence: float | None = None
    judge: str | None = None


@dataclass(frozen=True)
class LedgerSummary:
    verdicts: Counter
    critical_verdicts: Counter
    level: LedgerLevel
    unverified_links: int


def _section(draft: NarrativeSectionDraft) -> str:
    return str(getattr(draft.section_key, "value", draft.section_key))


def extract_claims(
    drafts: Mapping[str, NarrativeSectionDraft],
    *,
    critical_claim_ids: Iterable[str] = (),
) -> tuple[list[LedgerClaim], list[LedgerLink]]:
    """One claim per evidence-required sentence; candidate links from its anchors."""
    critical_ids = set(critical_claim_ids)
    claims: list[LedgerClaim] = []
    links: list[LedgerLink] = []
    for draft in drafts.values():
        section = _section(draft)
        kinds = {s.location.model_dump_json(): s.kind for s in draft.sentence_annotations}
        anchors: dict[str, list] = {}
        for anchor in draft.claim_anchors:
            if anchor.location is not None:
                anchors.setdefault(anchor.location.model_dump_json(), []).append(anchor)
        for unit in sentence_units(draft):
            key = unit.location.model_dump_json()
            kind = kinds.get(key)
            if kind is not None and kind not in EVIDENCE_KINDS:
                continue
            unit_anchors = anchors.get(key, [])
            support_ids = tuple(sorted({a.claim_id for a in unit_anchors}))
            critical = is_critical(section, unit.text, support_ids, critical_ids)
            claim_key = f"{section}:{unit.sentence_id}"
            claims.append(
                LedgerClaim(
                    claim_key=claim_key,
                    section_key=section,
                    sentence_id=unit.sentence_id,
                    block_id=unit.block_id,
                    ordinal=unit.ordinal,
                    text=unit.text,
                    text_hash=narrative_sentence_hash(unit.text),
                    kind=(kind or NarrativeSentenceKind.CLAIM).value,
                    criticality="critical" if critical else "non_critical",
                    support_claim_ids=support_ids,
                )
            )
            seen: set[tuple[str, str]] = set()
            for anchor in unit_anchors:
                if anchor.relationship is NarrativeSupportRelationship.GAP:
                    continue  # a gap anchor declares missing evidence
                for evidence_id in anchor.evidence_ids:
                    if (evidence_id, anchor.claim_id) in seen:
                        continue
                    seen.add((evidence_id, anchor.claim_id))
                    links.append(
                        LedgerLink(
                            claim_key=claim_key,
                            evidence_id=evidence_id,
                            support_claim_id=anchor.claim_id,
                            relationship=anchor.relationship.value,
                        )
                    )
    return claims, links


# ---- 提交 1b 从这里开始 ----
def apply_grounding_review(
    claims: Sequence[LedgerClaim],
    links: Sequence[LedgerLink],
    review: GroundingReview | None,
) -> list[LedgerLink]:
    """Stance source A (zero cost): reuse grounding binding assessments.

    supported -> supports; unsupported -> neutral (the reviewer cannot tell
    refutes from neutral). Links whose sentence text changed after the review
    (hash mismatch) stay unverified.
    """
    if review is None:
        return list(links)
    claim_by_hash = {claim.text_hash: claim.claim_key for claim in claims}
    judged: dict[tuple[str, str, str], str] = {}
    for item in review.binding_assessments:
        claim_key = claim_by_hash.get(item.sentence_hash)
        if claim_key is None:
            continue
        for evidence_id in item.evidence_ids:
            judged[(claim_key, evidence_id, item.claim_id)] = item.status
    result: list[LedgerLink] = []
    for link in links:
        status = judged.get((link.claim_key, link.evidence_id, link.support_claim_id))
        if status is None:
            result.append(link)
            continue
        result.append(
            replace(
                link,
                stance="supports" if status == "supported" else "neutral",
                confidence=None,
                judge="grounding_review_v1",
            )
        )
    return result


def claim_verdict(links: Sequence[LedgerLink]) -> ClaimVerdict:
    def trusted(link: LedgerLink, floor: float) -> bool:
        return link.confidence is None or link.confidence >= floor

    if any(l.stance == "refutes" and trusted(l, REFUTES_MIN_CONFIDENCE) for l in links):
        return "contradicted"
    if any(l.stance == "supports" and trusted(l, SUPPORTS_MIN_CONFIDENCE) for l in links):
        return "supported"
    return "insufficient"


def summarize(
    claims: Sequence[LedgerClaim],
    links: Sequence[LedgerLink],
    *,
    integrity_codes: Sequence[str] = (),
) -> tuple[dict[str, ClaimVerdict], LedgerSummary]:
    """Shadow level. Conservative until D5/D6 are signed: any critical claim that
    is not supported blocks; non-critical gaps give reader_ready_with_gaps."""
    by_claim: dict[str, list[LedgerLink]] = {}
    for link in links:
        by_claim.setdefault(link.claim_key, []).append(link)
    verdicts = {c.claim_key: claim_verdict(by_claim.get(c.claim_key, [])) for c in claims}
    total: Counter = Counter(verdicts.values())
    critical: Counter = Counter(
        verdicts[c.claim_key] for c in claims if c.criticality == "critical"
    )
    if integrity_codes or critical["contradicted"] or critical["insufficient"]:
        level: LedgerLevel = "blocked"
    elif total["contradicted"] or total["insufficient"]:
        level = "reader_ready_with_gaps"
    else:
        level = "reader_ready"
    unverified = sum(1 for link in links if link.stance == "unverified")
    return verdicts, LedgerSummary(total, critical, level, unverified)


def ledger_rows(
    *,
    snapshot_id: str,
    task_id: str,
    claims: Sequence[LedgerClaim],
    links: Sequence[LedgerLink],
    verdicts: Mapping[str, ClaimVerdict],
) -> tuple[list[ReportLedgerClaimTable], list[ReportLedgerLinkTable]]:
    claim_rows = [
        ReportLedgerClaimTable(
            id=str(uuid4()),
            snapshot_id=snapshot_id,
            task_id=task_id,
            ledger_version=LEDGER_VERSION,
            section_key=c.section_key,
            claim_key=c.claim_key,
            sentence_id=c.sentence_id,
            block_id=c.block_id,
            ordinal=c.ordinal,
            text_hash=c.text_hash,
            kind=c.kind,
            criticality=c.criticality,
            verdict=verdicts[c.claim_key],
            support_claim_ids=list(c.support_claim_ids),
        )
        for c in claims
    ]
    link_rows = [
        ReportLedgerLinkTable(
            id=str(uuid4()),
            snapshot_id=snapshot_id,
            task_id=task_id,
            claim_key=l.claim_key,
            evidence_id=l.evidence_id,
            support_claim_id=l.support_claim_id,
            relationship=l.relationship,
            origin=l.origin,
            stance=l.stance,
            confidence=l.confidence,
            judge=l.judge,
        )
        for l in links
    ]
    return claim_rows, link_rows
```

核对（不一致时以代码为准，调整上面的导入）：

- `rg -n "def sentence_units|class SentenceUnit" apps/api/mo_api/services/sentence_units.py`（P1-10 提交 1）。字段需有 `sentence_id`、`block_id`、`ordinal`、`location`、`text`。
- `rg -n "class ReportLedgerClaimTable|class ReportLedgerLinkTable" apps/api/mo_api/storage/tables.py`（P1-16）。

新建 `tests/unit/test_evidence_ledger.py`：

```python
import pytest
from sqlmodel import Session

from mo_api.models.reader_report import (
    GroundingBindingAssessment,
    GroundingReview,
    NarrativeSentenceKind,
)
from mo_api.services.evidence_ledger import (
    LedgerLink,
    apply_grounding_review,
    claim_verdict,
    extract_claims,
    is_critical,
    ledger_rows,
    summarize,
)
from mo_api.storage.report_ledger_repository import ReportLedgerRepository
from mo_api.tests.unit.test_reader_report_validation import _draft


def _claim_anchor(draft):
    claim_location = next(
        s.location for s in draft.sentence_annotations if s.kind is NarrativeSentenceKind.CLAIM
    )
    return next(a for a in draft.claim_anchors if a.location == claim_location)


def _review(draft, claim, status):
    anchor = _claim_anchor(draft)
    return GroundingReview(
        status="pass",
        summary="ok",
        binding_assessments=[
            GroundingBindingAssessment(
                section_key="conclusion",
                location=anchor.location,
                sentence_hash=claim.text_hash,
                claim_id=anchor.claim_id,
                evidence_ids=anchor.evidence_ids,
                relationship=anchor.relationship,
                status=status,
                rationale="r",
            )
        ],
    )


def test_only_evidence_required_sentences_become_claims():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    assert [c.kind for c in claims] == ["claim"]
    assert claims[0].criticality == "critical"  # conclusion is a critical section (D3)
    assert claims[0].claim_key.startswith("conclusion:")
    assert [(l.evidence_id, l.stance) for l in links] == [("e1", "unverified")]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A 方法在 ImageNet 上达到 85.2% 的准确率。", True),
        ("显存占用 12 GB。", True),
        ("A 比 B 快约两倍。", True),
        ("A 优于 B。", True),
        ("A outperforms B on GLUE.", True),
        ("A 的核心思想是把注意力分解为两步。", False),
        ("该方法发表于 2023 年。", False),
        ("依赖 PyTorch 2.1.0。", False),
    ],
)
def test_method_comparison_criticality(text, expected):
    assert is_critical("method_comparison", text, (), set()) is expected
    assert is_critical("research_landscape", text, (), set()) is False
    assert is_critical("conclusion", text, (), set()) is True


def test_claim_keys_are_unique_and_stable():
    draft = _draft("conclusion").model_copy(deep=True)
    for annotation in draft.sentence_annotations:
        annotation.kind = NarrativeSentenceKind.CLAIM
    first, _ = extract_claims({"conclusion": draft})
    second, _ = extract_claims({"conclusion": draft.model_copy(deep=True)})
    assert [c.claim_key for c in first] == [c.claim_key for c in second]
    assert len({c.claim_key for c in first}) == len(first) == 8


# ---- 提交 1b 从这里开始 ----
def test_grounding_review_supported_maps_to_supports():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    judged = apply_grounding_review(claims, links, _review(draft, claims[0], "supported"))
    assert [(l.stance, l.judge) for l in judged] == [("supports", "grounding_review_v1")]
    verdicts, summary = summarize(claims, judged)
    assert set(verdicts.values()) == {"supported"}
    assert summary.level == "reader_ready"


def test_unsupported_or_unjudged_critical_claim_blocks_in_shadow():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    judged = apply_grounding_review(claims, links, _review(draft, claims[0], "unsupported"))
    assert [l.stance for l in judged] == ["neutral"]
    assert summarize(claims, judged)[1].level == "blocked"
    assert summarize(claims, links)[1].unverified_links == 1


def test_integrity_codes_always_block():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    judged = apply_grounding_review(claims, links, _review(draft, claims[0], "supported"))
    assert summarize(claims, judged, integrity_codes=["EVIDENCE_TASK_MISMATCH"])[1].level == "blocked"


def test_verdict_precedence_and_thresholds():
    refute = LedgerLink("k", "e1", "c", "support", stance="refutes", confidence=0.9)
    support = LedgerLink("k", "e2", "c", "support", stance="supports", confidence=0.99)
    weak = LedgerLink("k", "e3", "c", "support", stance="supports", confidence=0.3)
    assert claim_verdict([refute, support]) == "contradicted"
    assert claim_verdict([support]) == "supported"
    assert claim_verdict([weak]) == "insufficient"
    assert claim_verdict([]) == "insufficient"


def test_ledger_rows_round_trip(engine):
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    verdicts, _ = summarize(claims, links)
    claim_rows, link_rows = ledger_rows(
        snapshot_id="s1", task_id="t1", claims=claims, links=links, verdicts=verdicts
    )
    with Session(engine) as session:
        repo = ReportLedgerRepository(session)
        repo.add_claims(claim_rows)
        repo.add_links(link_rows)
        session.commit()
        assert [r.verdict for r in repo.list_claims("s1")] == ["insufficient"]
        assert repo.stance_counts("s1") == {"unverified": 1}
        assert repo.list_claims("other") == []
```

注意：测试用 `test_reader_report_validation._draft("conclusion")`：8 个句子中只有段落句是 `claim`，其余为 `transition/teaching/limitation/question`，每句都有一个指向 `e1` 的锚点。

### 提交 2：配置与流水线挂钩

1. `config.py` 在 `report_reader_contract_mode` 下一行加：

```python
    report_evidence_gate_mode: Literal["legacy", "shadow"] = "shadow"
```

2. `reader_report_pipeline.py`：
   - 若没有 `logger`：在 `from __future__ import annotations` 后加 `import logging`；在 `_T = TypeVar("_T")` 下一行加 `logger = logging.getLogger(__name__)`。
   - 在 `async def _append_snapshot(` **之前**插入新方法：

```python
    def _record_evidence_ledger(
        self,
        *,
        task_id: str,
        snapshot_id: str,
        outline: ReaderReportOutline,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        reviews: Sequence[GroundingReview | PedagogyReview],
        quality_blocked: bool,
    ) -> None:
        """Shadow evidence ledger (P1-17). Observation only: never raises."""
        if get_settings().report_evidence_gate_mode == "legacy":
            return
        try:
            from ..storage.report_ledger_repository import ReportLedgerRepository
            from .evidence_ledger import (
                CRITICAL_SECTIONS,
                apply_grounding_review,
                extract_claims,
                ledger_rows,
                summarize,
            )

            critical_ids = [
                claim_id
                for plan in outline.chapter_plans
                if str(getattr(plan.section_key, "value", plan.section_key)) in CRITICAL_SECTIONS
                for claim_id in plan.required_claim_ids
            ]
            claims, links = extract_claims(drafts, critical_claim_ids=critical_ids)
            final_review = next(
                (item for item in reversed(reviews) if isinstance(item, GroundingReview)),
                None,
            )
            links = apply_grounding_review(claims, links, final_review)
            verdicts, summary = summarize(claims, links)
            claim_rows, link_rows = ledger_rows(
                snapshot_id=snapshot_id,
                task_id=task_id,
                claims=claims,
                links=links,
                verdicts=verdicts,
            )
            repository = ReportLedgerRepository(self.session)
            repository.add_claims(claim_rows)
            repository.add_links(link_rows)
            logger.info(
                "REPORT_EVIDENCE_LEDGER task=%s snapshot=%s claims=%d supported=%d "
                "contradicted=%d insufficient=%d critical_not_supported=%d "
                "unverified_links=%d level=%s quality_blocked=%s",
                task_id,
                snapshot_id,
                len(claims),
                summary.verdicts["supported"],
                summary.verdicts["contradicted"],
                summary.verdicts["insufficient"],
                summary.critical_verdicts["contradicted"] + summary.critical_verdicts["insufficient"],
                summary.unverified_links,
                summary.level,
                quality_blocked,
            )
        except Exception:  # observation only; must never block a snapshot
            logger.warning("REPORT_EVIDENCE_LEDGER_SKIPPED task=%s", task_id, exc_info=True)
```

   - 在 `_append_snapshot` 中 `snapshot = ReportSnapshotRepository(self.session).create_next(...)` 语句**之后**、`ReportQualityEvaluationRepository(self.session).add(evaluation)` **之前**插入：

```python
            self._record_evidence_ledger(
                task_id=task_id,
                snapshot_id=snapshot.id,
                outline=outline,
                drafts=drafts,
                reviews=reviews,
                quality_blocked=evaluation.is_blocked,
            )
```

   要点：账本行与快照在同一事务（之后的 `self.session.flush()`/`commit` 一起提交）；构造异常发生在 `add` 之前，不会污染会话。`ReaderReportOutline`、`PedagogyReview`、`GroundingReview`、`Mapping`、`Sequence`、`get_settings` 在该文件已导入（`rg -n "ReaderReportOutline,|PedagogyReview,|^from ..config import get_settings" apps/api/mo_api/services/reader_report_pipeline.py` 确认）。

3. `test_reader_report_pipeline.py` 末尾追加：

```python
@pytest.mark.asyncio
async def test_snapshot_writes_shadow_evidence_ledger(engine, caplog):
    from mo_api.storage.report_ledger_repository import ReportLedgerRepository

    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        with caplog.at_level("INFO", logger="mo_api.services.reader_report_pipeline"):
            snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    with Session(engine) as session:
        claims = ReportLedgerRepository(session).list_claims(snapshot.id)
        links = ReportLedgerRepository(session).list_links(snapshot.id)
    assert claims, "every narrative snapshot gets ledger claims"
    assert {row.snapshot_id for row in claims} == {snapshot.id}
    assert all(link.stance in {"supports", "neutral", "unverified"} for link in links)
    assert any("REPORT_EVIDENCE_LEDGER " in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_evidence_ledger_failure_never_blocks_snapshot(engine, monkeypatch, caplog):
    import mo_api.services.evidence_ledger as ledger

    def boom(*_args, **_kwargs):
        raise RuntimeError("ledger down")

    monkeypatch.setattr(ledger, "extract_claims", boom)
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    assert any("REPORT_EVIDENCE_LEDGER_SKIPPED" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_evidence_ledger_legacy_writes_nothing(engine, monkeypatch):
    from mo_api.config import get_settings
    from mo_api.storage.report_ledger_repository import ReportLedgerRepository

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "legacy")
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    with Session(engine) as session:
        assert ReportLedgerRepository(session).list_claims(snapshot.id) == []
```

4. `.env.example` 在报告配置附近加：

```text
# 证据账本（P1-17）：shadow=每份叙事快照写 report_ledger_* 表并记 REPORT_EVIDENCE_LEDGER 日志（不改变发布）；off=不写
REPORT_EVIDENCE_GATE_MODE=shadow
```

`README.md` 配置说明与 `docs/context/MO_Backend.md` 报告章节各加一句同样含义的说明。

## 5. 不要改动

- 最终门禁（`:3015-3021`）、质量门禁、`status`/`reader_ready` 计算、快照内容。
- 任何提示词、模型调用、`_PROMPT_ROUTES`。
- grounding 评审的判定逻辑（只读取它的结果）。
- 日志不得包含句子原文、证据原文、模型输出（只记计数、档位、id）。
- `CRITICAL_SECTIONS`/`CONDITIONAL_CRITICAL_SECTIONS`/比较句正则（D3 已确认）与阈值常量（D4 待确认）；改值需负责人确认。

## 6. 测试

```bash
# 第 1 级（每次提交前，仓库根、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 0 级（每一步）：针对性
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_evidence_ledger.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n 2 apps/api/mo_api/tests/unit/test_reader_report_pipeline.py apps/api/mo_api/tests/unit/test_report_final_support.py
# 第 2 级（仅在触发条件满足时，每个任务一次；见 README §3）：快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```

参考：在假流水线（`FakeStages`）上影子日志为 `claims=32 ... insufficient=32 critical_not_supported=8 level=blocked`——假草稿没有句子标注和锚点，所以全部按论断处理且无链接，这是预期的保守结果，不代表真实报告。

离线回放（可选，无费用）：对 `docs/maintenance` 已留存的失败草稿（2026-10-01、2026-10-09）调用 `extract_claims` + `summarize`，把各档计数写入 `MO_Process.md`，作为 D9 的基线数据。

## 7. 验收清单

- [ ] 新测试通过；原有报告流水线测试结果不变。
- [ ] 每份叙事快照有账本行；`REPORT_EVIDENCE_LEDGER` 日志一行、无原文。
- [ ] 账本失败不影响快照；`off` 时不写任何行。
- [ ] 没有任何模型调用新增（`git diff` 中无 `complete_recipe`、无新提示词）。
- [ ] `MO_Process.md` 记录；注明 D2/D3/D4 默认值待负责人确认。

## 8. 回滚

`REPORT_EVIDENCE_GATE_MODE=legacy` 立即停止写入；或回退 2 个提交（账本表保留无害）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-17（第 N 步，共 2 步）：证据账本落库（P1-19 合入前只记录）——把报告中需要证据的句子抽成论断，链接到锚点里的证据，并复用现有 grounding 评审结果作为立场，只写账本表和一行日志，不改变任何发布结论，不调用模型。完整代码在 docs/maintenance/refactor-tasks/P1-17-claim-extraction-shadow-ledger.md §4，请照抄。前置：services/sentence_units.py（P1-10 第 1 步）与 report_ledger_* 表（P1-16）必须已存在，否则停止并报告。

第 1 步（分 1a、1b 两个提交，按文档中的“提交 1b 从这里开始”标记切分）：新建 apps/api/mo_api/services/evidence_ledger.py 与 tests/unit/test_evidence_ledger.py（7 个用例 + 1 个参数化用例），，照抄文档代码。运行通过后提交。
第 2 步：config.py 加 report_evidence_gate_mode: Literal["legacy","shadow"] = "shadow"；reader_report_pipeline.py 如无 logger 则加；在 _append_snapshot 之前加 _record_evidence_ledger 方法；在 _append_snapshot 中 create_next(...) 之后、ReportQualityEvaluationRepository(...).add(evaluation) 之前调用它。test_reader_report_pipeline.py 末尾加 3 个测试。同步 .env.example、README.md、docs/context/MO_Backend.md。提交。

约束：不改最终门禁、质量门禁、快照内容、提示词、grounding 判定；日志不含原文；不改 CRITICAL_SECTIONS 与阈值；不跑 live_model 测试。
每次提交前运行：apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2；每一步只跑本任务点名的测试文件
仅在触发第 2 级时运行一次：apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
```
