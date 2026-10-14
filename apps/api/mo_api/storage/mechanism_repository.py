"""Persisted mechanism explanations. The caller owns the transaction."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlmodel import Session, select

from ..models.mechanism import SCHEMA_VERSION, RepoMechanism
from .tables import MechanismExplainerTable


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MechanismRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def save(
        self,
        task_id: str,
        plan_version: int | None,
        repo: RepoMechanism,
        fingerprint: str,
    ) -> str:
        """Insert one explanation. The same fingerprint returns the existing id."""
        existing = self._find(task_id, plan_version, repo.source_uri, fingerprint)
        if existing is not None:
            return existing.id
        row = MechanismExplainerTable(
            id=uuid4().hex,
            task_id=task_id,
            plan_version=plan_version,
            source_uri=repo.source_uri,
            snapshot_ref=repo.snapshot_ref,
            schema_version=SCHEMA_VERSION,
            input_fingerprint=fingerprint,
            status=repo.status,
            payload=repo.model_dump_json(),
            created_at=_utcnow(),
        )
        self.session.add(row)
        self.session.flush()
        return row.id

    def latest(
        self, task_id: str, plan_version: int | None, source_uri: str
    ) -> RepoMechanism | None:
        statement = (
            self._scoped(task_id, plan_version)
            .where(MechanismExplainerTable.source_uri == source_uri)
            .order_by(MechanismExplainerTable.created_at.desc())
        )
        row = self.session.exec(statement).first()
        if row is None:
            return None
        return RepoMechanism.model_validate_json(row.payload)

    def list_for_task(self, task_id: str, plan_version: int | None) -> list[RepoMechanism]:
        """Newest row for each source URI in this task and plan version."""
        rows = self.session.exec(
            self._scoped(task_id, plan_version).order_by(MechanismExplainerTable.created_at.desc())
        )
        seen: set[str] = set()
        chosen: list[RepoMechanism] = []
        for row in rows:
            if row.source_uri in seen:
                continue
            seen.add(row.source_uri)
            chosen.append(RepoMechanism.model_validate_json(row.payload))
        return chosen

    def _find(
        self,
        task_id: str,
        plan_version: int | None,
        source_uri: str,
        fingerprint: str,
    ) -> MechanismExplainerTable | None:
        statement = self._scoped(task_id, plan_version).where(
            MechanismExplainerTable.source_uri == source_uri,
            MechanismExplainerTable.input_fingerprint == fingerprint,
        )
        return self.session.exec(statement).first()

    def _scoped(self, task_id: str, plan_version: int | None):
        statement = select(MechanismExplainerTable).where(MechanismExplainerTable.task_id == task_id)
        if plan_version is None:
            return statement.where(MechanismExplainerTable.plan_version.is_(None))
        return statement.where(MechanismExplainerTable.plan_version == plan_version)
