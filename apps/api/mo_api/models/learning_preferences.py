"""Global learning-preference values and the frozen lens snapshot."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Lens = Literal["engineering", "balanced", "implementation"]
GLOBAL_LENS_DEFAULT: Lens = "engineering"
NOTEBOOK_LENS_DEFAULT: Lens = "balanced"


class LensSnapshot(BaseModel):
    """Frozen lens for one Chat turn, Studio note, or Guided session."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    lens: Lens = NOTEBOOK_LENS_DEFAULT


Level = Literal["beginner", "intermediate", "expert"]
ResponseLength = Literal["shorter", "default", "longer"]
ChatMode = Literal["default", "tutor"]
GLOBAL_DEFAULTS: dict[str, str] = {
    "lens": GLOBAL_LENS_DEFAULT,
    "level": "intermediate",
    "response_length": "default",
    "chat_mode": "default",
}
PREFERENCE_FIELDS = tuple(GLOBAL_DEFAULTS)


class LearningPreferences(BaseModel):
    lens: Lens
    level: Level = "intermediate"
    response_length: ResponseLength = "default"
    chat_mode: ChatMode = "default"
    revision: int = Field(ge=0)


class LearningPreferencesPatch(BaseModel):
    """Field patch: only the keys the client sent change."""

    model_config = ConfigDict(extra="forbid")

    lens: Lens | None = None
    level: Level | None = None
    response_length: ResponseLength | None = None
    chat_mode: ChatMode | None = None
    expected_revision: int = Field(ge=0)

    @model_validator(mode="after")
    def _one_real_change(self) -> "LearningPreferencesPatch":
        sent = [name for name in self.model_fields_set if name != "expected_revision"]
        if not sent:
            raise ValueError("at least one preference is required")
        if any(getattr(self, name) is None for name in sent):
            raise ValueError("a preference cannot be null")
        return self
