"""Atomic reads and compare-and-swap writes for the global lens default."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlmodel import Session

from .agent_tables import LearningPreferencesTable

GLOBAL_PREFERENCE_ID = "global"


class LearningPreferencesRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self) -> LearningPreferencesTable | None:
        return self.session.get(LearningPreferencesTable, GLOBAL_PREFERENCE_ID)

    def insert(self, *, revision: int, updated_at: datetime, **values: str) -> None:
        self.session.add(
            LearningPreferencesTable(
                id=GLOBAL_PREFERENCE_ID,
                revision=revision,
                updated_at=updated_at,
                **values,
            )
        )

    def compare_and_set(self, *, expected_revision: int, updated_at: datetime, **values: str) -> bool:
        result = self.session.execute(
            update(LearningPreferencesTable)
            .where(LearningPreferencesTable.id == GLOBAL_PREFERENCE_ID)
            .where(LearningPreferencesTable.revision == expected_revision)
            .values(**values, revision=expected_revision + 1, updated_at=updated_at)
            .returning(LearningPreferencesTable.revision),
            execution_options={"synchronize_session": False},
        )
        matched = result.first()
        if isinstance(result, CursorResult):
            result.close()
        return matched is not None
