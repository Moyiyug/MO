"""Effective lens defaults and conflict-safe preference writes.

Reads of a missing row return the documented default and do not insert.
A matching value does not bump the revision or write. Stale revisions conflict.
"""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from ..models.learning_preferences import (
    GLOBAL_LENS_DEFAULT,
    LearningPreferences,
    LearningPreferencesPatch,
)
from ..models.notebook import NotebookSettings
from ..storage.agent_tables import _utcnow
from ..storage.learning_preferences_repository import LearningPreferencesRepository


class SettingsConflictError(Exception):
    code = "SETTINGS_CONFLICT"
    status_code = 409
    detail = "设置已在其他页面修改，请载入最新设置后重试。"


class NotebookArchivedError(Exception):
    code = "NOTEBOOK_ARCHIVED"
    status_code = 409
    detail = "这个笔记本已归档，不能修改设置。"


def is_unique_violation(exc: BaseException) -> bool:
    origin = getattr(exc, "orig", exc)
    return "unique" in str(origin).lower()


def commit_session(session: Session) -> None:
    """Commit, rolling back first. Only a unique-key race becomes a settings conflict."""

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if is_unique_violation(exc):
            raise SettingsConflictError() from None
        raise


def parse_stored_settings(raw: dict | None) -> NotebookSettings:
    """Read stored JSON. A missing lens is balanced; one illegal lens does not wipe the rest."""

    data = dict(raw or {})
    try:
        return NotebookSettings.model_validate(data)
    except ValidationError:
        data.pop("lens", None)
        try:
            return NotebookSettings.model_validate(data)
        except ValidationError:
            return NotebookSettings()


class LearningPreferencesService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repository = LearningPreferencesRepository(session)

    def read(self) -> LearningPreferences:
        row = self.repository.get()
        if row is None:
            return LearningPreferences(lens=GLOBAL_LENS_DEFAULT, revision=0)
        return LearningPreferences.model_validate({"lens": row.lens, "revision": row.revision})

    def patch(self, payload: LearningPreferencesPatch) -> LearningPreferences:
        row = self.repository.get()
        current_lens = row.lens if row is not None else GLOBAL_LENS_DEFAULT
        current_revision = row.revision if row is not None else 0
        if payload.expected_revision != current_revision:
            raise SettingsConflictError()
        if payload.lens == current_lens:
            return LearningPreferences.model_validate({"lens": current_lens, "revision": current_revision})
        now = _utcnow()
        if row is None:
            self.repository.insert(lens=payload.lens, revision=1, updated_at=now)
            commit_session(self.session)
            return LearningPreferences(lens=payload.lens, revision=1)
        if not self.repository.compare_and_set(
            lens=payload.lens,
            expected_revision=payload.expected_revision,
            updated_at=now,
        ):
            self.session.rollback()
            raise SettingsConflictError()
        commit_session(self.session)
        return LearningPreferences(lens=payload.lens, revision=payload.expected_revision + 1)
