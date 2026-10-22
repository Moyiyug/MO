"""Effective lens defaults and conflict-safe preference writes.

Reads of a missing row return the documented default and do not insert.
A matching value does not bump the revision or write. Stale revisions conflict.
"""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from ..models.learning_preferences import (
    GLOBAL_DEFAULTS,
    PREFERENCE_FIELDS,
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

    def _current(self) -> tuple[dict[str, str], int, bool]:
        row = self.repository.get()
        if row is None:
            return dict(GLOBAL_DEFAULTS), 0, False
        values = {name: getattr(row, name, None) or GLOBAL_DEFAULTS[name] for name in PREFERENCE_FIELDS}
        return values, row.revision, True

    def read(self) -> LearningPreferences:
        values, revision, _exists = self._current()
        return LearningPreferences.model_validate({**values, "revision": revision})

    def patch(self, payload: LearningPreferencesPatch) -> LearningPreferences:
        current, revision, exists = self._current()
        if payload.expected_revision != revision:
            raise SettingsConflictError()
        changes = {
            name: getattr(payload, name)
            for name in payload.model_fields_set
            if name in PREFERENCE_FIELDS and getattr(payload, name) is not None
        }
        merged = {**current, **changes}
        if merged == current:
            return LearningPreferences.model_validate({**current, "revision": revision})
        now = _utcnow()
        if not exists:
            self.repository.insert(revision=1, updated_at=now, **merged)
            commit_session(self.session)
            return LearningPreferences.model_validate({**merged, "revision": 1})
        if not self.repository.compare_and_set(expected_revision=revision, updated_at=now, **merged):
            self.session.rollback()
            raise SettingsConflictError()
        commit_session(self.session)
        return LearningPreferences.model_validate({**merged, "revision": revision + 1})
