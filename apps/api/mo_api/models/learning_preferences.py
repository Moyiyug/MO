"""Global learning-preference values and the frozen lens snapshot."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Lens = Literal["engineering", "balanced", "implementation"]
GLOBAL_LENS_DEFAULT: Lens = "engineering"
NOTEBOOK_LENS_DEFAULT: Lens = "balanced"


class LensSnapshot(BaseModel):
    """Frozen lens for one Chat turn, Studio note, or Guided session."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    lens: Lens = NOTEBOOK_LENS_DEFAULT


class LearningPreferences(BaseModel):
    lens: Lens
    revision: int = Field(ge=0)


class LearningPreferencesPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lens: Lens
    expected_revision: int = Field(ge=0)
