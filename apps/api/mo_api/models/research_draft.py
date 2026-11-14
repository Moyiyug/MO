from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ProposalMode = Literal["guided", "discussion"]
ResearchField = Literal["question", "context", "hypothesis", "comparison", "metric", "constraints", "open_questions"]
ResearchValue = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class ResearchPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version: int = Field(ge=0)
    values: dict[ResearchField, ResearchValue] = Field(default_factory=dict)
    pins: dict[ResearchField, bool] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=300)
    suggested: dict[ResearchField, ResearchValue] = Field(default_factory=dict)


class ResearchUndo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version: int = Field(ge=0)
    change_id: str = Field(pattern=r"^[0-9a-f]{32}$")
