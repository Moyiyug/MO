"""Evidence ledger persistence. Caller owns the transaction."""

from __future__ import annotations

from collections import Counter

from sqlmodel import Session, select

from .tables import ReportLedgerClaimTable, ReportLedgerLinkTable


class ReportLedgerRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_claims(self, rows: list[ReportLedgerClaimTable]) -> None:
        for row in rows:
            self.session.add(row)

    def add_links(self, rows: list[ReportLedgerLinkTable]) -> None:
        for row in rows:
            self.session.add(row)

    def list_claims(self, snapshot_id: str) -> list[ReportLedgerClaimTable]:
        statement = (
            select(ReportLedgerClaimTable)
            .where(ReportLedgerClaimTable.snapshot_id == snapshot_id)
            .order_by(
                ReportLedgerClaimTable.section_key,
                ReportLedgerClaimTable.block_id,
                ReportLedgerClaimTable.ordinal,
            )
        )
        return list(self.session.exec(statement))

    def list_links(self, snapshot_id: str) -> list[ReportLedgerLinkTable]:
        statement = (
            select(ReportLedgerLinkTable)
            .where(ReportLedgerLinkTable.snapshot_id == snapshot_id)
            .order_by(ReportLedgerLinkTable.claim_key, ReportLedgerLinkTable.evidence_id)
        )
        return list(self.session.exec(statement))

    def stance_counts(self, snapshot_id: str) -> Counter:
        return Counter(link.stance for link in self.list_links(snapshot_id))
