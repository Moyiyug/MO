"""Global default lens for notebooks created after the change. Local writes only."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlmodel import Session

from ..models.learning_preferences import LearningPreferences, LearningPreferencesPatch
from ..services.learning_preferences import LearningPreferencesService, SettingsConflictError
from ..storage.db import get_session
from .settings import require_local

router = APIRouter(
    prefix="/api/settings/learning-preferences",
    tags=["settings"],
    dependencies=[Depends(require_local)],
)


def _conflict(exc: SettingsConflictError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": exc.code, "detail": exc.detail})


@router.get("", response_model=LearningPreferences)
def read_learning_preferences(session: Session = Depends(get_session)) -> LearningPreferences:
    return LearningPreferencesService(session).read()


@router.patch("", response_model=LearningPreferences)
def patch_learning_preferences(
    payload: LearningPreferencesPatch,
    session: Session = Depends(get_session),
) -> LearningPreferences:
    try:
        return LearningPreferencesService(session).patch(payload)
    except SettingsConflictError as exc:
        return _conflict(exc)  # type: ignore[return-value]
