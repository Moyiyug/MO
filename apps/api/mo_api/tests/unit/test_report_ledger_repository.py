"""Evidence ledger repository: order, uniqueness, and snapshot isolation."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from mo_api.storage.report_ledger_repository import ReportLedgerRepository
from mo_api.storage.tables import ReportLedgerClaimTable, ReportLedgerLinkTable


def _claim(claim_id: str, snapshot_id: str, claim_key: str, section_key: str, block_id: str, ordinal: int) -> ReportLedgerClaimTable:
    return ReportLedgerClaimTable(
        id=claim_id,
        snapshot_id=snapshot_id,
        task_id="task-1",
        section_key=section_key,
        claim_key=claim_key,
        sentence_id=claim_key.split(":", 1)[-1],
        block_id=block_id,
        ordinal=ordinal,
        text_hash="hash-" + claim_id,
        kind="finding",
        criticality="critical",
        verdict="supported",
    )


def _link(link_id: str, snapshot_id: str, claim_key: str, evidence_id: str, stance: str) -> ReportLedgerLinkTable:
    return ReportLedgerLinkTable(
        id=link_id,
        snapshot_id=snapshot_id,
        task_id="task-1",
        claim_key=claim_key,
        evidence_id=evidence_id,
        support_claim_id="support-1",
        relationship="support",
        origin="model_anchor",
        stance=stance,
    )


def test_lists_are_ordered_isolated_and_counted(engine):
    with Session(engine) as session:
        repo = ReportLedgerRepository(session)
        repo.add_claims([
            _claim("c-late", "snap-1", "b:s1", "b", "a", 1),
            _claim("c-early", "snap-1", "a:s1", "a", "b", 0),
            _claim("c-other", "snap-2", "a:s1", "a", "a", 0),
        ])
        repo.add_links([
            _link("l-2", "snap-1", "b:s1", "e2", "supports"),
            _link("l-1", "snap-1", "a:s1", "e1", "supports"),
            _link("l-3", "snap-1", "a:s1", "e3", "unverified"),
            _link("l-other", "snap-2", "a:s1", "e9", "refutes"),
        ])
        session.commit()
        claims = repo.list_claims("snap-1")
        links = repo.list_links("snap-1")
        assert [row.id for row in claims] == ["c-early", "c-late"]
        assert [row.id for row in links] == ["l-1", "l-3", "l-2"]
        assert len(links) == 3
        assert repo.stance_counts("snap-1") == {"supports": 2, "unverified": 1}
        assert repo.list_claims("snap-2")[0].id == "c-other"
        assert [row.id for row in repo.list_links("snap-1")] == ["l-1", "l-3", "l-2"]


def test_duplicate_claim_key_is_rejected(engine):
    with Session(engine) as session:
        repo = ReportLedgerRepository(session)
        repo.add_claims([
            _claim("c1", "snap-1", "a:s1", "a", "b", 0),
            _claim("c2", "snap-1", "a:s1", "a", "b", 1),
        ])
        with pytest.raises(IntegrityError):
            session.flush()


def test_other_snapshot_rows_are_not_listed(engine):
    with Session(engine) as session:
        repo = ReportLedgerRepository(session)
        repo.add_claims([
            _claim("c1", "snap-1", "a:s1", "a", "b", 0),
            _claim("c2", "snap-2", "a:s1", "a", "a", 0),
        ])
        repo.add_links([
            _link("l1", "snap-1", "a:s1", "e1", "supports"),
            _link("l2", "snap-2", "a:s1", "e1", "supports"),
        ])
        session.commit()
        assert [row.id for row in repo.list_claims("snap-1")] == ["c1"]
        assert [row.id for row in repo.list_links("snap-1")] == ["l1"]
