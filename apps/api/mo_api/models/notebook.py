"""Notebook (= Agent conversation) sources and notes schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .learning_preferences import Lens, NOTEBOOK_LENS_DEFAULT

SourceKind = Literal["task", "repo", "url", "text", "file", "note", "paper"]
StudioKind = Literal["study_guide", "principles", "call_paths", "glossary", "faq", "quiz", "practices"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class NotebookSource(BaseModel):
    id: str
    notebook_id: str
    ref: str  # "S1"
    ordinal: int
    kind: SourceKind
    title: str
    status: Literal["ready", "failed"]
    enabled: bool
    task_id: str | None = None
    task_status: str | None = None
    url: str | None = None
    mime_type: str | None = None
    char_count: int = 0
    chunk_count: int = 0
    error_message: str | None = None
    # Repo sources: "task_analysis" (reused MO analysis) or "github" (live fetch).
    origin: str | None = None
    paper: dict[str, Any] | None = None  # kind=paper: paper_key, authors, year, fulltext, pages, sections
    duplicate: bool = False  # add_paper: already in this notebook
    created_at: datetime
    updated_at: datetime


class NotebookSourceChunk(BaseModel):
    id: str
    ref: str  # "S1.3"
    chunk_index: int
    text: str
    # Code location / section: path, start_line, end_line, symbol, language, section
    meta: dict = Field(default_factory=dict)


class NotebookSourceFile(BaseModel):
    path: str
    language: str
    text: str
    start_line: int = 1
    truncated: bool = False
    complete: bool = True


class NotebookSourceDetail(NotebookSource):
    chunks: list[NotebookSourceChunk] = Field(default_factory=list)
    summary: str | None = None


class NotebookSourceCreate(BaseModel):
    kind: Literal["task", "repo", "url", "text", "paper"]
    task_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)] | None = None
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)] | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=400_000)] | None = None


class NotebookSourceUpdate(BaseModel):
    enabled: bool | None = None
    title: Title | None = None


class NotebookNote(BaseModel):
    id: str
    notebook_id: str
    title: str
    content: str
    origin: Literal["manual", "message", "studio"]
    kind: StudioKind | None = None
    status: Literal["ready", "generating", "failed"] = "ready"
    source_message_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    meta: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class NotebookNoteCreate(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100_000)] | None = None
    source_message_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None = None
    origin: Literal["manual", "message", "studio"] = "manual"


class NotebookNoteUpdate(BaseModel):
    title: Title | None = None
    # Only client-owned progress keys are accepted (quiz answers); see NotebookService.update_note.
    progress: dict | None = None
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100_000)] | None = None


class NotebookSummary(BaseModel):
    id: str
    title: str
    status: str
    source_count: int
    note_count: int
    message_count: int
    task_titles: list[str] = Field(default_factory=list)
    kind: str = "notebook"
    created_at: datetime
    updated_at: datetime


class NotebookPage(BaseModel):
    items: list[NotebookSummary]
    total: int


class NotebookRename(BaseModel):
    title: Title


class TaskOption(BaseModel):
    """A task as users see it: by name/topic, status and time — never asked to type its id."""

    task_id: str
    title: str
    goal: str
    status: str
    updated_at: datetime | None = None
    has_report: bool = False
    detail: str | None = None


class RepoOption(BaseModel):
    """An already-analyzed repository the user can add without network access."""

    repo_url: str
    repo_name: str
    task_id: str
    task_title: str
    analyzed_at: datetime | None = None
    has_call_paths: bool = False


StudioIntent = Literal["experiment", "repository"]


class StudioRequest(BaseModel):
    kind: StudioKind
    focus: Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)] | None = None
    intent: StudioIntent | None = None


_Goal = Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)]
_Focus = Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)]
_Level = Literal["beginner", "intermediate", "expert"]
_ChatMode = Literal["default", "tutor"]
_ResponseLength = Literal["shorter", "default", "longer"]
# dsh-style reasoning effort for agent turns. auto = per-skill default (fast unless the skill
# needs deep reasoning); off/low/high/max map to DeepSeek thinking disabled / effort low|high|max.
ThinkingChoice = Literal["auto", "off", "low", "high", "max"]


class NotebookSettings(BaseModel):
    """Learning goal + chat configuration; applies to everything in this notebook.

    ``lens`` defaults to balanced so a stored object that omits the field reads as
    the legacy notebook. New notebooks copy the global default explicitly.
    """

    goal: _Goal = ""
    level: _Level = "intermediate"
    focus: _Focus = ""
    chat_mode: _ChatMode = "default"
    response_length: _ResponseLength = "default"
    # Guided learning view is open: chat turns use the guided-tutor skill (no skill routing).
    guided: bool = False
    lens: Lens = NOTEBOOK_LENS_DEFAULT
    # Sticky per conversation: changing it re-bills the history once (cache miss).
    thinking: ThinkingChoice = "auto"


class NotebookSettingsResponse(NotebookSettings):
    """Read model. ``revision`` is concurrency metadata and is not a prompt field."""

    revision: int = Field(ge=0)


class NotebookSettingsPatch(BaseModel):
    """Field patch. Only keys the client sent are applied."""

    model_config = ConfigDict(extra="forbid")

    goal: _Goal | None = None
    level: _Level | None = None
    focus: _Focus | None = None
    chat_mode: _ChatMode | None = None
    response_length: _ResponseLength | None = None
    guided: bool | None = None
    lens: Lens | None = None
    thinking: ThinkingChoice | None = None
    expected_revision: int = Field(ge=0)

    @model_validator(mode="after")
    def _require_a_change(self) -> NotebookSettingsPatch:
        business = self.model_fields_set - {"expected_revision"}
        if not business:
            raise ValueError("请至少修改一个字段。")
        for name in business:
            if getattr(self, name) is None:
                raise ValueError("字段不能为空。")
        return self


class NotebookSettingsPut(BaseModel):
    """Legacy whole-object write. ``lens`` changes only when the field is sent."""

    model_config = ConfigDict(extra="forbid")

    goal: _Goal = ""
    level: _Level = "intermediate"
    focus: _Focus = ""
    chat_mode: _ChatMode = "default"
    response_length: _ResponseLength = "default"
    guided: bool = False
    lens: Lens | None = None
    thinking: ThinkingChoice | None = None
    expected_revision: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _lens_requires_revision(self) -> NotebookSettingsPut:
        if "lens" not in self.model_fields_set:
            return self
        if self.lens is None or "expected_revision" not in self.model_fields_set or self.expected_revision is None:
            raise ValueError("修改关注视角时必须提供 expected_revision。")
        return self


class RepoTreeNode(BaseModel):
    key: str
    kind: Literal["overview", "call_path", "file", "readme", "design", "params", "modules", "paper", "other"]
    label: str
    group: str
    enabled: bool
    refs: list[str] = Field(default_factory=list)
    path: str | None = None
    role: str | None = None
    is_entry: bool = False
    symbols: list[str] = Field(default_factory=list)
    callers: list[str] = Field(default_factory=list)
    callees: list[str] = Field(default_factory=list)


class RepoTree(BaseModel):
    source_id: str
    ref: str
    title: str
    origin: str | None = None
    nodes: list[RepoTreeNode]


class RepoTreeUpdate(BaseModel):
    disabled_nodes: list[Annotated[str, StringConstraints(max_length=600)]] = Field(default_factory=list, max_length=500)


class GuideFile(BaseModel):
    path: str
    reason: str
    ref: str | None = None


class NotebookGuide(BaseModel):
    title: str
    summary: str
    source_count: int
    enabled_count: int
    read_first: list[GuideFile] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    has_repo: bool = False


ConceptTerm = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ConceptMastery(BaseModel):
    """Mastery of one concept in a notebook; shared by flashcards, quiz and guided learning."""

    concept_key: str
    term: str
    status: Literal["mastered", "review"]
    attempts: int
    mastered_count: int
    review_count: int
    last_source: str | None = None
    last_note_id: str | None = None
    score: float = 0.0
    misconceptions: list[str] = Field(default_factory=list)
    last_seen: datetime


class ConceptMasteryUpdate(BaseModel):
    term: ConceptTerm
    status: Literal["mastered", "review"]
    source: Literal["flashcard", "quiz", "guided"] = "flashcard"
    note_id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None = None


class ConceptMasteryReset(BaseModel):
    terms: list[ConceptTerm] = Field(default_factory=list, max_length=200)


class GuidedStart(BaseModel):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)] = ""
    level: Literal["intro", "mainline", "modify"] = "mainline"


class GuidedAction(BaseModel):
    action: Literal["begin", "retry", "next", "skip", "hint", "reveal", "answer", "restart"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
