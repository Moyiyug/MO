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
