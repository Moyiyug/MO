"""Repo workflow / mechanism explainer (P4). Pure models; server owns locations."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field, model_validator

SCHEMA_VERSION = "mechanism-v1"
Language = Literal["python", "cpp", "c", "other"]
Phase = Literal[
    "build", "query", "train", "predict", "forward", "load", "generate", "persist", "other"
]
StepStatus = Literal["confirmed", "unconfirmed", "template"]
BindingKind = Literal["pybind11", "swig", "ctypes", "cpython", "cython", "pure_python", "unknown"]
UncoveredReason = Literal["cap_files", "cap_functions", "side_branch", "parse_failed", "binding_unresolved"]
EdgeKind = Literal["call", "next", "loop", "branch"]


class CodeLocation(BaseModel):
    path: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    symbol: str | None = None
    language: Language = "other"

    @model_validator(mode="after")
    def _ordered(self) -> "CodeLocation":
        if self.end_line < self.start_line:
            raise ValueError("end_line < start_line")
        return self

    @property
    def locator(self) -> str:
        return f"{self.path}#L{self.start_line}-L{self.end_line}"


class UncoveredItem(BaseModel):
    what: str = Field(min_length=1, max_length=160)
    reason: UncoveredReason
    hint: CodeLocation | None = None


class MechanismStep(BaseModel):
    step_id: str
    order: int = Field(ge=1)
    phase: Phase
    title: str = Field(max_length=40)
    what: str = Field(max_length=240)
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    why: str = Field(default="", max_length=320)
    params: list[str] = Field(default_factory=list)
    locations: list[CodeLocation] = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    status: StepStatus
    note: str | None = Field(default=None, max_length=160)


class MechanismEdge(BaseModel):
    source: str
    target: str
    kind: EdgeKind = "next"
    label: str | None = Field(default=None, max_length=20)


class MechanismPath(BaseModel):
    path_id: str
    phase: Phase
    title: str = Field(max_length=60)
    entry: CodeLocation
    steps: list[MechanismStep] = Field(default_factory=list)
    edges: list[MechanismEdge] = Field(default_factory=list)
    analogy: str | None = Field(default=None, max_length=160)
    uncovered: list[UncoveredItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _edges_reference_steps(self) -> "MechanismPath":
        ids = {s.step_id for s in self.steps}
        for edge in self.edges:
            if edge.source not in ids or edge.target not in ids:
                raise ValueError(f"edge references unknown step: {edge.source}->{edge.target}")
        return self


class ParamCard(BaseModel):
    name: str
    meaning: str = Field(max_length=160)
    effect_up: str = Field(max_length=120)
    effect_down: str = Field(max_length=120)
    typical: str | None = Field(default=None, max_length=60)
    locations: list[CodeLocation] = Field(default_factory=list)
    status: StepStatus = "confirmed"


class Highlight(BaseModel):
    title: str = Field(max_length=40)
    explanation: str = Field(max_length=300)
    step_ids: list[str] = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class Misconception(BaseModel):
    wrong: str = Field(max_length=120)
    right: str = Field(max_length=200)
    step_ids: list[str] = Field(min_length=1)


class TokenUsage(BaseModel):
    prompt: int = 0
    completion: int = 0


class Coverage(BaseModel):
    files_read: int = 0
    functions_traced: int = 0
    llm_calls: int = 0
    cost_tokens: TokenUsage = Field(default_factory=TokenUsage)
    capped: bool = False


class RepoMechanism(BaseModel):
    source_uri: str
    repo_name: str
    snapshot_ref: str | None = None
    languages: list[str] = Field(default_factory=list)
    binding_kind: BindingKind = "unknown"
    one_line: str | None = Field(default=None, max_length=160)
    signature_map: str = ""
    paths: list[MechanismPath] = Field(default_factory=list)
    params: list[ParamCard] = Field(default_factory=list)
    highlights: list[Highlight] = Field(default_factory=list, max_length=3)
    misconceptions: list[Misconception] = Field(default_factory=list, max_length=4)
    coverage: Coverage = Field(default_factory=Coverage)
    status: Literal["ok", "partial", "skipped", "failed"] = "ok"
    skip_reason: str | None = None
    # Shown on the repo card: the repo was over the ingest budget and only core code was read.
    size_note: str | None = Field(default=None, max_length=120)

    def step(self, step_id: str) -> MechanismStep | None:
        return next((s for p in self.paths for s in p.steps if s.step_id == step_id), None)


class PhaseAlignment(BaseModel):
    phase: Phase
    step_pairs: list[tuple[str | None, str | None]] = Field(default_factory=list)
    note: str | None = None


class MechanismExplainer(BaseModel):
    schema_version: Literal["mechanism-v1"] = SCHEMA_VERSION
    repos: list[RepoMechanism] = Field(default_factory=list, max_length=2)
    alignments: list[PhaseAlignment] = Field(default_factory=list)
    generated_at: str | None = None
