from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

BriefKey = Literal["question", "understanding", "method", "results", "conclusion", "next_steps"]
BriefText = Annotated[str, StringConstraints(max_length=12000)]


class BriefPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int = Field(ge=0)
    sections: dict[BriefKey, BriefText | None]


class BriefSection(BaseModel):
    key: BriefKey
    title: str
    content: str
    generated_content: str
    edited: bool


class ResearchBrief(BaseModel):
    version: int
    updated_at: str | None
    sections: list[BriefSection]
    markdown: str
    evidence_ids: list[str]
    warnings: list[str]
