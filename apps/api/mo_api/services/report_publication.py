"""Deterministic publication level and ledger gap summary. Never changes a gate decision."""

from __future__ import annotations

from ..models.report_v3 import GapSummary, PublicationLevel, ReportSnapshotStatus
from .evidence_ledger import LEDGER_VERSION, LedgerSummary


def publication_level_for(*, status: ReportSnapshotStatus, reader_ready: bool) -> PublicationLevel:
    if status is ReportSnapshotStatus.BLOCKED:
        return PublicationLevel.BLOCKED
    if reader_ready:
        return PublicationLevel.READER_READY
    return PublicationLevel.LEGACY


def gap_summary_from_ledger(summary: LedgerSummary | None, *, claims: int) -> GapSummary | None:
    if summary is None:
        return None
    return GapSummary(
        ledger_version=LEDGER_VERSION,
        claims=claims,
        supported=summary.verdicts["supported"],
        contradicted=summary.verdicts["contradicted"],
        insufficient=summary.verdicts["insufficient"],
        critical_not_supported=(
            summary.critical_verdicts["contradicted"] + summary.critical_verdicts["insufficient"]
        ),
        unverified_links=summary.unverified_links,
        ledger_level=PublicationLevel(summary.level),
    )
