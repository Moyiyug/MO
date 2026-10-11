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
