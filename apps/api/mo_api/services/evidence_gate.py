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
    # Paper-only research (no repository object): user decision 2026-10-23.
    "literature_review": 0.40,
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
