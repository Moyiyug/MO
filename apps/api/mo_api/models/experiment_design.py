"""Declared experiment conditions and the separate, server-owned review."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
_Factor = Annotated[str, StringConstraints(max_length=200)]
_References = Annotated[list[_Text], Field(max_length=12)]


class ExperimentDesign(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Annotated[int, Field(ge=1, le=1)] = 1
    objective: _Text
    total_samples: int | None = Field(None, ge=1)
    held_out_samples: int | None = Field(None, ge=0)
    disjoint_query_base: bool | None = None
    planned_base_sizes: list[int] = Field(default_factory=list, max_length=12)
    evaluation_goal: Literal["same_corpus_accuracy", "corpus_coverage", "other"] = "other"
    candidate_scope: _Text | None = None
    truth_scope: _Text | None = None
    returned_k: int | None = Field(None, ge=1)
    truth_k: int | None = Field(None, ge=1)
    varied_factors: list[_Factor] = Field(default_factory=list, max_length=12)
    claimed_single_factor: bool | None = None
    evidence_refs: dict[str, _References] = Field(default_factory=dict, max_length=13)

    @model_validator(mode="after")
    def _evidence_fields(self) -> "ExperimentDesign":
        unknown = self.evidence_refs.keys() - (type(self).model_fields.keys() - {"schema_version", "evidence_refs"})
        if unknown:
            raise ValueError("evidence_refs keys must name declared experiment conditions")
        self.varied_factors = list(dict.fromkeys(value.strip() for value in self.varied_factors if value.strip()))
        self.evidence_refs = {key: sorted(set(refs)) for key, refs in self.evidence_refs.items()}
        return self


class DesignIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    field: str
    severity: Literal["block", "question", "note"]
    message: str


class ExperimentReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    design_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_binding: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: Literal["blocked", "needs_information", "conditionally_consistent"]
    issues: list[DesignIssue] = Field(default_factory=list)
    checked_fields: list[str] = Field(default_factory=list)
    unconfirmed_fields: list[str] = Field(default_factory=list)
