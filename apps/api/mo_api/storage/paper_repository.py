"""Cached paper records, cards, and per-task scout results."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlmodel import Session, select

from mo_api.models.paper import CARD_VERSION, PaperCard, PaperRecord, PaperScoutResult
from mo_api.storage.tables import PaperCardTable, PaperRecordTable, PaperScoutResultTable


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PaperRepository:
    def __init__(self, engine):
        self.engine = engine

    def get_record(self, paper_key: str) -> tuple[PaperRecord, str | None, str | None] | None:
        with Session(self.engine) as session:
            row = session.get(PaperRecordTable, paper_key)
            if row is None:
                return None
            return (PaperRecord.model_validate_json(row.record_json), row.fulltext_kind, row.fulltext)

    def upsert_record(
        self,
        record: PaperRecord,
        *,
        fulltext_kind: str | None = None,
        fulltext: str | None = None,
    ) -> None:
        stored_text = None if fulltext is None else fulltext[: _fulltext_limit()]
        now = _utcnow()
        with Session(self.engine) as session:
            row = session.get(PaperRecordTable, record.ids.key)
            if row is None:
                session.add(
                    PaperRecordTable(
                        paper_key=record.ids.key,
                        record_json=record.model_dump_json(),
                        fulltext_kind=fulltext_kind if stored_text is not None else None,
                        fulltext=stored_text,
                        fetched_at=now,
                        updated_at=now,
                    )
                )
            else:
                row.record_json = record.model_dump_json()
                row.updated_at = now
                if stored_text is not None:
                    row.fulltext = stored_text
                    row.fulltext_kind = fulltext_kind
                session.add(row)
            session.commit()

    def get_card(self, paper_key: str, card_version: str, input_fingerprint: str) -> PaperCard | None:
        with Session(self.engine) as session:
            row = session.exec(
                select(PaperCardTable).where(
                    PaperCardTable.paper_key == paper_key,
                    PaperCardTable.card_version == card_version,
                    PaperCardTable.input_fingerprint == input_fingerprint,
                )
            ).first()
            if row is None:
                return None
            return PaperCard.model_validate_json(row.card_json)

    def save_card(self, card: PaperCard, input_fingerprint: str) -> None:
        if card.status == "template":
            return
        with Session(self.engine) as session:
            existing = session.exec(
                select(PaperCardTable).where(
                    PaperCardTable.paper_key == card.paper_key,
                    PaperCardTable.card_version == card.card_version,
                    PaperCardTable.input_fingerprint == input_fingerprint,
                )
            ).first()
            if existing is not None:
                return
            session.add(
                PaperCardTable(
                    id=uuid4().hex,
                    paper_key=card.paper_key,
                    card_version=card.card_version or CARD_VERSION,
                    input_fingerprint=input_fingerprint,
                    card_json=card.model_dump_json(),
                    created_at=_utcnow(),
                )
            )
            session.commit()

    def latest_result(self, task_id: str, plan_version: int | None) -> PaperScoutResult | None:
        with Session(self.engine) as session:
            statement = select(PaperScoutResultTable).where(PaperScoutResultTable.task_id == task_id)
            if plan_version is None:
                statement = statement.where(PaperScoutResultTable.plan_version.is_(None))
            else:
                statement = statement.where(PaperScoutResultTable.plan_version == plan_version)
            row = session.exec(statement.order_by(PaperScoutResultTable.created_at.desc())).first()
            if row is None:
                return None
            return PaperScoutResult.model_validate_json(row.result_json)

    def save_result(
        self,
        task_id: str,
        plan_version: int | None,
        fingerprint: str,
        result: PaperScoutResult,
    ) -> None:
        with Session(self.engine) as session:
            statement = select(PaperScoutResultTable).where(
                PaperScoutResultTable.task_id == task_id,
                PaperScoutResultTable.fingerprint == fingerprint,
            )
            if plan_version is None:
                statement = statement.where(PaperScoutResultTable.plan_version.is_(None))
            else:
                statement = statement.where(PaperScoutResultTable.plan_version == plan_version)
            if session.exec(statement).first() is not None:
                return
            session.add(
                PaperScoutResultTable(
                    id=uuid4().hex,
                    task_id=task_id,
                    plan_version=plan_version,
                    fingerprint=fingerprint,
                    result_json=result.model_dump_json(),
                    created_at=_utcnow(),
                )
            )
            session.commit()


def _fulltext_limit() -> int:
    from mo_api.config import get_settings

    return int(get_settings().paper_scout_fulltext_chars)
