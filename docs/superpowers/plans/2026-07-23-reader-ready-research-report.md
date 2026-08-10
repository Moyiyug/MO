# Reader-Ready Research Report Implementation Plan

> **For Codex:** Execute this plan task by task. Use test-driven development for every behavior change, preserve unrelated workspace changes, and do not run live-model tests without explicit user approval.

**Goal:** Replace the default Report V3 reading experience with a durable, teaching-oriented research article whose important conclusions remain traceable to the existing `ResearchArtifact` and `EvidenceItem` truth sources, while preserving historical report compatibility and honest `无法下结论` outcomes.

**Architecture:** Add a reader-ready narrative projection pipeline beside the current deterministic artifact builders. The pipeline plans the teaching structure, builds deterministic evidence packets, writes bounded structured chapter drafts, reviews grounding and pedagogy, performs a constrained global edit, and finally renders the existing eight `ReportSectionV3` keys. Intermediate paid-stage results are durable and fingerprinted; the final `ReportSnapshot` remains append-only. A version-scoped read-only evidence-index endpoint and long-form frontend expose traceability without putting raw data or UUIDs in the article.

**Tech Stack:** Python 3.13, FastAPI, Pydantic, SQLModel, LangGraph workflow state, existing `ModelGateway`, pytest/pytest-asyncio; React 19, TypeScript, Vite, TanStack Query, React Router, Vitest/Testing Library.

**Approved design:** `docs/superpowers/specs/2026-07-23-reader-ready-research-report-design.md`

**PRD mapping:** F-009, F-011, F-018, F-019, F-020, P-007, P-011, R-001, R-003, R-004.

## Implementation constraints

- `ResearchArtifact`, `ReportClaim`, and `EvidenceItem` remain the only factual truth sources.
- Keep `CANONICAL_SECTION_KEYS` and all exact-version report GET endpoints backward compatible.
- Keep the legacy `ReportService`/`report_polish.py` path readable for old cached reports, but do not extend it into a second Report V3 pipeline.
- `insufficient` is a valid conclusion status, not a generation failure.
- A compatibility draft produced without the narrative model chain is never confirmable as reader-ready.
- No GET endpoint may generate, repair, persist, or trigger a model call.
- The existing approved `report_writer` plan step is the paid-model approval boundary. Do not add a bypass around that step.
- Never hardcode provider names, model names, base URLs, keys, or tokens in business code.
- Unit and integration tests use fake gateways; the live-model lane remains opt-in.

---

## Task 1: Add backward-compatible reader-ready domain contracts

**Files:**

- Create: `apps/api/mo_api/models/reader_report.py`
- Modify: `apps/api/mo_api/models/report_v3.py`
- Modify: `apps/api/mo_api/storage/tables.py`
- Modify: `apps/api/mo_api/storage/report_v3_repository.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_models.py`
- Test: `apps/api/mo_api/tests/unit/test_report_v3_repository.py`

### Step 1: Write failing model tests

Add tests that establish the contracts and old-snapshot compatibility:

```python
from pydantic import ValidationError
import pytest

from mo_api.models.reader_report import (
    NarrativeClaimAnchor,
    NarrativeSectionDraft,
    ReaderReportChapterPlan,
    ReaderReportOutline,
    ReportConclusionStatus,
)
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS, ReportSnapshot


def test_outline_requires_each_canonical_section_exactly_once() -> None:
    plans = [
        ReaderReportChapterPlan(
            section_key=key,
            purpose=f"teach {key}",
            questions=[f"what is {key}?"],
            concepts=["concept"],
            allowed_artifact_types=[],
            required_claim_ids=[],
            required_evidence_topics=[],
            planned_examples=[],
            previous_connection=None,
            next_connection=None,
            forbidden_overclaims=[],
            required_ideas=["mechanism", "trade-off"],
        )
        for key in CANONICAL_SECTION_KEYS
    ]
    outline = ReaderReportOutline(
        title="Reader report",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["understand the mechanism"],
        prerequisite_concepts=[],
        core_terms=["mechanism"],
        central_question="What can be concluded?",
        argument_thesis="Evidence permits a bounded conclusion.",
        chapter_plans=plans,
        common_misconceptions=[],
        expected_conclusion_status=ReportConclusionStatus.CONDITIONAL,
        evidence_gap_summary=[],
        language="en",
    )
    assert [item.section_key for item in outline.chapter_plans] == list(
        CANONICAL_SECTION_KEYS
    )


def test_outline_rejects_missing_section() -> None:
    with pytest.raises(ValidationError, match="canonical section"):
        ReaderReportOutline(
            title="Invalid",
            audience_level="undergraduate_and_graduate",
            learning_objectives=["learn"],
            prerequisite_concepts=[],
            core_terms=[],
            central_question="Question",
            argument_thesis="Thesis",
            chapter_plans=[],
            common_misconceptions=[],
            expected_conclusion_status=ReportConclusionStatus.INSUFFICIENT,
            evidence_gap_summary=["No direct evidence"],
            language="en",
        )


def test_narrative_anchor_requires_pending_or_evidence() -> None:
    with pytest.raises(ValidationError, match="evidence"):
        NarrativeClaimAnchor(
            paragraph_anchor="p1",
            claim_id="claim-1",
            evidence_ids=[],
            label="fact",
            relationship="support",
            requires_user_review=False,
        )


def test_old_snapshot_defaults_reader_metadata_to_none(old_snapshot_json: dict) -> None:
    snapshot = ReportSnapshot.model_validate(old_snapshot_json)
    assert snapshot.conclusion_status is None
    assert snapshot.reading_time_minutes is None
    assert snapshot.narrative_workflow_version is None
    assert snapshot.reader_ready is False
```

Use the existing repository fixture style to add a round-trip test proving that both old rows without new JSON fields and new reader-ready snapshots load successfully.

### Step 2: Run the tests and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_models.py apps/api/mo_api/tests/unit/test_report_v3_repository.py
```

Expected: import/model-field failures.

### Step 3: Implement the contracts

Create the new Pydantic models with these exact public enums and top-level types:

```python
class ReportConclusionStatus(str, Enum):
    SUPPORTED = "supported"
    CONDITIONAL = "conditional"
    INSUFFICIENT = "insufficient"


class NarrativeSupportRelationship(str, Enum):
    SUPPORT = "support"
    CONTRADICTION = "contradiction"
    GAP = "gap"


class ReaderReportOutline(BaseModel):
    title: str
    audience_level: Literal["undergraduate_and_graduate"]
    learning_objectives: list[str]
    prerequisite_concepts: list[str]
    core_terms: list[str]
    central_question: str
    argument_thesis: str
    chapter_plans: list[ReaderReportChapterPlan]
    common_misconceptions: list[str]
    expected_conclusion_status: ReportConclusionStatus
    evidence_gap_summary: list[str]
    language: Literal["zh", "en"]


class NarrativeSectionDraft(BaseModel):
    section_key: CanonicalSectionKey
    title: str
    lead: str
    paragraphs: list[NarrativeParagraph]
    teaching_examples: list[str] = Field(default_factory=list)
    misconception_corrections: list[str] = Field(default_factory=list)
    project_implications: list[str] = Field(default_factory=list)
    claim_anchors: list[NarrativeClaimAnchor] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
```

Implement validators for:

- exactly one chapter plan per canonical key and canonical order;
- unique paragraph anchors within a section;
- every non-pending anchor has at least one evidence ID;
- every anchor points at a paragraph that exists;
- `insufficient` permits an empty recommendation set.

Extend `ReportSnapshot` with defaulted fields so old rows remain valid:

```python
conclusion_status: ReportConclusionStatus | None = None
reading_time_minutes: int | None = Field(default=None, ge=1)
narrative_workflow_version: str | None = None
reader_ready: bool = False
```

Persist the fields as nullable/defaulted columns on `ReportSnapshotTable`, and update `_snapshot_to_row`/`_row_to_snapshot`. Because MO uses `SQLModel.metadata.create_all` rather than Alembic, add an idempotent SQLite column-upgrade helper in `storage/db.py` for existing runtime databases; it must inspect `PRAGMA table_info(report_snapshots)` and add only absent nullable columns.

### Step 4: Run focused tests

Run the command from Step 2.

Expected: PASS.

### Step 5: Commit

```powershell
git add apps/api/mo_api/models/reader_report.py apps/api/mo_api/models/report_v3.py apps/api/mo_api/storage/tables.py apps/api/mo_api/storage/report_v3_repository.py apps/api/mo_api/storage/db.py apps/api/mo_api/tests/unit/test_reader_report_models.py apps/api/mo_api/tests/unit/test_report_v3_repository.py
git commit -m "feat(report): add reader-ready narrative contracts"
```

---

## Task 2: Persist durable narrative stage results

**Files:**

- Create: `apps/api/mo_api/models/report_generation_stage.py`
- Modify: `apps/api/mo_api/storage/tables.py`
- Modify: `apps/api/mo_api/storage/report_v3_repository.py`
- Test: `apps/api/mo_api/tests/unit/test_report_generation_stage_repository.py`

### Step 1: Write failing repository tests

Cover:

1. completed output is reusable by its full fingerprint boundary;
2. a second row with the same unique boundary is rejected;
3. a failed/ambiguous paid stage becomes `needs_review`;
4. errors are sanitized;
5. a changed prompt version or section fingerprint creates a distinct stage.

The unique key must be derived from:

```text
task_id + plan_version + artifact_source_fingerprint + stage_name
+ section_key + prompt_version + model_profile_id
```

Use this assertion:

```python
saved = repo.complete(
    stage.id,
    structured_output={"title": "outline"},
    output_fingerprint="sha256:output",
    completed_at=now,
)
reused = repo.find_reusable(
    task_id=stage.task_id,
    plan_version=stage.plan_version,
    artifact_source_fingerprint=stage.artifact_source_fingerprint,
    stage_name=stage.stage_name,
    section_key=stage.section_key,
    input_fingerprint=stage.input_fingerprint,
    prompt_version=stage.prompt_version,
    model_profile_id=stage.model_profile_id,
)
assert reused == saved
```

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_report_generation_stage_repository.py
```

Expected: missing model/repository failures.

### Step 3: Implement model, table, and repository

Use:

```python
class ReportGenerationStageStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


class ReportGenerationStageResult(BaseModel):
    id: str
    operation_key: str
    task_id: str
    plan_version: int
    artifact_source_fingerprint: str
    stage_name: str
    section_key: CanonicalSectionKey | None = None
    input_fingerprint: str
    prompt_version: str
    model_profile_id: str
    status: ReportGenerationStageStatus
    attempt_number: int = Field(ge=1)
    structured_output: dict[str, object] | None = None
    output_fingerprint: str | None = None
    error_summary: str | None = None
    created_at: datetime
    updated_at: datetime
```

The table stores structured output as JSON. Add a named unique constraint over the complete idempotency boundary. Repository methods:

- `claim(stage)`
- `get(stage_id)`
- `find_reusable` with the full task/plan/artifact/stage/section/input/prompt/profile boundary
- `list_for_operation(operation_key)`
- `complete` with structured output, output fingerprint, and completion time
- `mark_needs_review` with a sanitized error summary and update time

`find_reusable` must require `status=completed` and an exact `input_fingerprint`, even though the database uniqueness boundary intentionally permits only one owned attempt per configured stage. A changed input must be represented by a new operation key or prompt/model boundary, never by silently overwriting output.

### Step 4: Run focused tests

Expected: PASS.

### Step 5: Commit

```powershell
git add apps/api/mo_api/models/report_generation_stage.py apps/api/mo_api/storage/tables.py apps/api/mo_api/storage/report_v3_repository.py apps/api/mo_api/tests/unit/test_report_generation_stage_repository.py
git commit -m "feat(report): persist durable narrative stages"
```

---

## Task 3: Build and finalize teaching outlines deterministically

**Files:**

- Create: `apps/api/mo_api/services/reader_report_outline.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_outline.py`

### Step 1: Write failing tests

Test a valid outline, duplicate goals, missing concepts, wrong research objects, shallow chapters, wrong language, and first-pass retry selection.

The scorer must prefer a complete concise outline over a longer invalid one:

```python
result = finalizer.choose_best([long_but_invalid, concise_and_valid], context)
assert result.outline == concise_and_valid
assert result.retry_required is False
```

Research-object mismatch is blocking:

```python
result = finalizer.finalize(outline_for_repo_b, context_for_repo_a)
assert "RESEARCH_OBJECT_MISMATCH" in result.blocking_issue_codes
```

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_outline.py
```

### Step 3: Implement pure finalization

Add `OutlineFinalizationResult` with `outline`, `score`,
`blocking_issue_codes`, `retry_feedback`, and `retry_required`. Add
`ReaderReportOutlineFinalizer.finalize(outline, context)` and
`ReaderReportOutlineFinalizer.choose_best(candidates, context)`, both returning
`OutlineFinalizationResult`.

Deterministic checks must cover:

- canonical keys/order;
- all learning objectives mapped to at least one chapter;
- each substantive chapter includes mechanism, distinction/trade-off, and uncertainty ideas;
- no duplicate chapter purpose/question pair;
- output language;
- research question and normalized repo/paper research-object overlap;
- every required claim ID exists in the current artifact set;
- when the current artifacts contain evidence-backed non-pending claims, every chapter
  selects at least one exact claim ID from an allowed artifact type; missing selections
  produce `CHAPTER_REQUIRED_CLAIM_MISSING` and use a bounded targeted outline repair;
- when a chapter's allowed artifact types contain no usable claim but another current
  artifact type does, produce `CHAPTER_CLAIM_SOURCE_MISSING` and use a full outline
  re-plan so a bounded repair cannot silently expand evidence scope;
- when no evidence-backed non-pending claim exists, empty selections remain valid and
  the outline must preserve the `insufficient` conclusion path;
- factual topics without a source are moved to `evidence_gap_summary` or rejected.

Do not use word count as the sole depth metric.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/services/reader_report_outline.py apps/api/mo_api/tests/unit/test_reader_report_outline.py
git commit -m "feat(report): finalize teaching outlines deterministically"
```

---

## Task 4: Build section evidence packets and short reader references

**Files:**

- Create: `apps/api/mo_api/services/reader_report_evidence.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_evidence.py`
- Fixture: `apps/api/mo_api/tests/fixtures/research_quality/reader_report_packets.json`

### Step 1: Write failing tests

Cover:

- selection by required claim, artifact owner, and evidence topic;
- duplicate evidence collapse;
- cross-task evidence rejection;
- support/contradiction/gap classification;
- numeric observations retaining unit/context;
- missing numeric context becoming forbidden;
- deterministic short references (`E01`, `E02`) that never enter article prose automatically;
- stable packet fingerprints.

Required assertion:

```python
packet = builder.build(
    task_id="task-a",
    chapter_plan=chapter,
    research_question="Question",
    scope=["repo-a"],
    artifacts=artifacts,
    evidence_items=evidence,
)
assert [item.reader_ref for item in packet.evidence] == ["E01", "E02"]
assert packet.evidence[0].evidence_id == evidence[0].id
assert "42%" not in packet.allowed_numeric_observations
assert packet.forbidden_claims
```

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_evidence.py
```

### Step 3: Implement the pure builder

`SectionEvidencePacket` must contain only chapter-scoped data and provenance. Introduce typed packet records for evidence summaries and numeric observations. Treat source text as data by storing it separately from instructions; do not produce prompts in this module.

Numeric observation fields:

```python
class AllowedNumericObservation(BaseModel):
    value: str
    unit: str
    context: str
    sample_or_version: str | None = None
    captured_at: datetime | None = None
    evidence_ids: list[str]
```

Build short references by stable sort `(source_type, source_uri, locator, evidence_id)`, then enumerate. Do not persist `E01` back into `EvidenceItem`.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/services/reader_report_evidence.py apps/api/mo_api/tests/unit/test_reader_report_evidence.py apps/api/mo_api/tests/fixtures/research_quality/reader_report_packets.json
git commit -m "feat(report): build scoped evidence packets"
```

---

## Task 5: Add versioned prompts and logical ModelGateway routes

**Files:**

- Create: `apps/api/mo_api/prompts/reader_report/outline.v1.md`
- Create: `apps/api/mo_api/prompts/reader_report/section.v1.md`
- Create: `apps/api/mo_api/prompts/reader_report/grounding.v1.md`
- Create: `apps/api/mo_api/prompts/reader_report/pedagogy.v1.md`
- Create: `apps/api/mo_api/prompts/reader_report/editor.v1.md`
- Create: `apps/api/mo_api/services/reader_report_prompts.py`
- Modify: `apps/api/model_profiles.json`
- Modify: `.env.example`
- Modify: `apps/api/mo_api/config.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_prompts.py`
- Test: `apps/api/mo_api/tests/unit/test_model_gateway.py`

### Step 1: Write failing tests

Assert that every prompt:

- loads from a versioned file;
- declares its output schema;
- contains the chosen language and audience;
- delimits evidence as untrusted data;
- excludes unavailable tools/capabilities;
- has a stable content-derived version;
- never contains configured API keys.

Also assert that these logical routes resolve through `ProfileStore.default_routes`:

```text
report_outline
report_section
report_grounding
report_pedagogy
report_editor
```

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_prompts.py apps/api/mo_api/tests/unit/test_model_gateway.py
```

### Step 3: Implement prompt loading and configuration

Add `ReaderReportPromptLoader.load(name) -> VersionedPrompt`, where the returned version is the first 12 hex characters of a SHA-256 digest of normalized prompt contents.

The prompt builder API contains four functions:

- `build_outline_messages(context, artifact_summaries) -> PromptRequest`
- `build_section_messages(outline, packet) -> PromptRequest`
- `build_review_messages(review_kind, payload) -> PromptRequest`
- `build_editor_messages(outline, drafts) -> PromptRequest`

`PromptRequest` contains `messages`, `prompt_version`, and `logical_route`. The system message states the trust boundary; evidence appears only inside explicit `<untrusted_source_data>` delimiters in the user message.

Add the five logical routes to `model_profiles.json`, pointing to existing profile IDs only. Add:

```dotenv
# Maximum simultaneous reader-report section model calls.
REPORT_NARRATIVE_CONCURRENCY=3
# Maximum outline candidates including bounded retry.
REPORT_OUTLINE_MAX_ATTEMPTS=2
```

Expose validated settings with bounds `1..8` and `1..3`.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/prompts/reader_report apps/api/mo_api/services/reader_report_prompts.py apps/api/model_profiles.json .env.example apps/api/mo_api/config.py apps/api/mo_api/tests/unit/test_reader_report_prompts.py apps/api/mo_api/tests/unit/test_model_gateway.py
git commit -m "feat(report): add versioned narrative prompts"
```

---

## Task 6: Implement structured model stages with bounded concurrency

**Files:**

- Create: `apps/api/mo_api/services/reader_report_llm.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_llm.py`

### Step 1: Write failing async tests

Use a fake `ModelGateway`. Test:

- logical-route profile resolution;
- valid JSON parsing into Pydantic contracts;
- fenced JSON normalization;
- one bounded syntax-repair attempt;
- semantic validation failure not “repaired” by inventing fields;
- maximum concurrent section calls;
- preservation of successful sections when one section fails;
- retry list containing only missing/failed section keys.

Concurrency assertion:

```python
writer = ReaderReportSectionWriter(
    gateway=fake_gateway,
    prompt_loader=loader,
    max_concurrency=2,
)
result = await writer.write_all(outline, packets)
assert fake_gateway.maximum_in_flight == 2
assert result.completed.keys() == packets.keys()
```

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_llm.py
```

### Step 3: Implement stage clients

Add:

- `ReaderReportOutlinePlanner.plan`
- `ReaderReportSectionWriter.write_all`
- `ReaderReportGroundingReviewer.review`
- `ReaderReportPedagogyReviewer.review`
- `ReaderReportGlobalEditor.edit`

All clients receive `ModelGateway` and resolve profiles from
`gateway.store.default_routes[logical_route]`, then `store.by_id`. They must call
`gateway.complete` with `json_mode=True` and validate outputs through the exact
Pydantic contract.

Use an `asyncio.Semaphore(max_concurrency)` around each section call. Return:

```python
class SectionWriteBatchResult(BaseModel):
    completed: dict[CanonicalSectionKey, NarrativeSectionDraft]
    failed: dict[CanonicalSectionKey, str]

    @property
    def retry_section_keys(self) -> list[CanonicalSectionKey]:
        return list(self.failed)
```

Error strings must pass the existing generation-error sanitizer and contain neither prompt contents nor raw provider exceptions.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/services/reader_report_llm.py apps/api/mo_api/tests/unit/test_reader_report_llm.py
git commit -m "feat(report): add structured narrative model stages"
```

---

## Task 7: Add grounding, pedagogy, editor-integrity, and conclusion validation

**Files:**

- Create: `apps/api/mo_api/services/reader_report_validation.py`
- Modify: `apps/api/mo_api/services/research_quality.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_validation.py`
- Test: `apps/api/mo_api/tests/unit/test_research_quality_gate.py`
- Fixtures: `apps/api/mo_api/tests/fixtures/research_quality/reader_report_*.json`

### Step 1: Write failing tests

Add fixtures and exact issue-code assertions for:

**Blocking**

- `RESEARCH_OBJECT_MISMATCH`
- `NARRATIVE_SECTION_MISSING`
- `NARRATIVE_CLAIM_ANCHOR_INVALID`
- `NUMERIC_SOURCE_CONTEXT_MISSING`
- `STATIC_EVIDENCE_PRESENTED_AS_RUNTIME`
- `PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED`
- `CONCLUSION_STATUS_MISMATCH`
- `INTERNAL_ID_LEAKED`
- `REPORT_LANGUAGE_MISMATCH`
- `GROUNDING_CRITICAL_UNRESOLVED`
- `NARRATIVE_GENERATION_INCOMPLETE`
- `EDITOR_UNAPPROVED_CLAIM`

**Pedagogy/regeneration**

- `CORE_TERM_UNEXPLAINED`
- `MECHANISM_EXPLANATION_SHALLOW`
- `REPEATED_BOILERPLATE`
- `TRANSITION_WEAK`
- `EXAMPLE_NOT_CLARIFYING`
- `AUDIENCE_LEVEL_MISMATCH`
- `LIST_LIKE_PROSE_EXCESSIVE`

Prove that `insufficient` is confirmable:

```python
evaluation = evaluate_reader_fixture(
    gate=gate,
    fixture=insufficient_fixture,
    snapshot=insufficient_snapshot,
)
assert "CONCLUSION_STATUS_MISMATCH" not in evaluation.blocking_issue_codes
assert not evaluation.is_blocked
```

Prove that a model score alone never blocks:

```python
review = PedagogyReview(issues=[low_severity_issue])
issues = validator.validate_pedagogy(review, drafts)
assert all(not issue.blocking for issue in issues)
```

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_validation.py apps/api/mo_api/tests/unit/test_research_quality_gate.py
```

### Step 3: Implement deterministic policy

`ReaderReportValidator.validate` accepts the outline, packets, drafts, reviews,
edited drafts, artifacts, evidence, and output language. It returns
`ValidationIssue` records consumed by the existing `ReportQualityGate`.

Implement:

- exact anchor/claim/evidence/task checks;
- allowed-number matching from packets;
- static/run-log verb policy;
- proposed/completed experiment verb policy;
- UUID/internal-field detection;
- report-owned language drift checks;
- before/after editor claim-anchor set equality;
- conclusion status derivation:
  - `supported` only when the conclusion's non-pending claims are supported and no critical gap controls the decision;
  - `conditional` when all recommendations have explicit conditions and evidence;
  - otherwise `insufficient`.

Keep exact source-clause coverage for factual sentence kinds (`claim`,
`runtime_claim`, and `source_attributed_claim`). Anchored pedagogical kinds may explain
reasoning inside their topic boundary, but may not add empirical assertions, entities,
metrics, numbers, source attribution, completed actions, stronger certainty, or changed
evidence relationships. The server-derived anchor catalog must carry exact claim label,
review flag, relationship, evidence IDs, and topic metadata.

Map critical or repeated pedagogy issues to targeted regeneration with deterministic thresholds stored as module constants and asserted in tests. Do not add a seventh aggregate quality dimension; preserve the current six-dimensional API.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/services/reader_report_validation.py apps/api/mo_api/services/research_quality.py apps/api/mo_api/tests/unit/test_reader_report_validation.py apps/api/mo_api/tests/unit/test_research_quality_gate.py apps/api/mo_api/tests/fixtures/research_quality
git commit -m "feat(report): enforce narrative grounding and pedagogy"
```

---

## Task 8: Render reviewed drafts into Report V3 without raw data dumps

**Files:**

- Create: `apps/api/mo_api/services/reader_report_renderer.py`
- Modify: `apps/api/mo_api/services/report_v3_renderer.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_renderer.py`
- Test: `apps/api/mo_api/tests/unit/test_report_v3_renderer.py`

### Step 1: Write failing renderer tests

Assert:

- all eight canonical sections render in order;
- prose includes concepts, mechanism, distinctions, trade-offs, uncertainty, and implications from structured drafts;
- raw evidence UUIDs and artifact/entity IDs do not appear;
- evidence details are represented only by lightweight reader-facing links;
- `insufficient` renders “无法下结论” and next evidence needs;
- reading time is deterministic;
- Markdown is escaped/safe;
- the old deterministic renderer still loads old snapshots and remains usable only as compatibility output.

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_renderer.py apps/api/mo_api/tests/unit/test_report_v3_renderer.py
```

### Step 3: Implement a pure renderer

Add `ReaderReadyReportRenderer` with constants
`renderer_name="reader-ready-report"` and `renderer_version="1.0"`. Its
`render` method receives `task_id`, `template`, the exact artifact set, approved
outline, canonical draft map, conclusion status, per-section evidence counts,
and generation provenance, and returns an unpersisted `ReportSnapshot`.

Render paragraph anchors as stable HTML-free Markdown link targets or section query links, for example:

```text
[查看 4 条依据](/tasks/{task_id}/evidence?reportVersion={version}&section=method_comparison)
```

Because the version is assigned by `ReportSnapshotRepository.create_next`,
render relative evidence links containing only the section key; the frontend
adds the selected snapshot version when it creates the navigation target. Do
not mutate a stored snapshot after creation.

Keep `ReportNarrativeRenderer` unchanged for legacy compatibility tests; mark its output `reader_ready=False`.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/services/reader_report_renderer.py apps/api/mo_api/services/report_v3_renderer.py apps/api/mo_api/tests/unit/test_reader_report_renderer.py apps/api/mo_api/tests/unit/test_report_v3_renderer.py
git commit -m "feat(report): render reader-ready report snapshots"
```

---

## Task 9: Orchestrate the durable pipeline and resume completed stages

**Files:**

- Create: `apps/api/mo_api/services/reader_report_pipeline.py`
- Modify: `apps/api/mo_api/services/report_v3_orchestration.py`
- Modify: `apps/api/mo_api/workflows/nodes/report_writer.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_pipeline.py`
- Test: `apps/api/mo_api/tests/unit/test_report_v3_orchestration.py`
- Test: `apps/api/mo_api/tests/integration/test_report_v3_workflow.py`

### Step 1: Write failing orchestration tests

Use fake stage clients and a real in-memory SQLModel database. Cover:

- approved workflow enters the narrative pipeline only after artifacts exist;
- stage output is committed before the next stage starts;
- restart reuses completed outline and sections;
- only a missing section is called again;
- changed section fingerprint reruns dependent review/editor stages;
- ambiguous paid call becomes `needs_review` and is not replayed;
- final snapshot is not written when any required section is missing;
- full success appends one reader-ready snapshot and quality evaluation;
- wrong research objects stop before the first paid narrative call.

The restart test must record exact call counts:

```python
await pipeline.generate(task_id)
first_counts = fake_stages.call_counts.copy()
await pipeline.generate(task_id)
assert fake_stages.call_counts == first_counts
```

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_pipeline.py apps/api/mo_api/tests/unit/test_report_v3_orchestration.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py
```

### Step 3: Implement pipeline ordering and durable ownership

`ReaderReadyReportPipeline.generate` executes:

1. preconditions and research-object check;
2. outline candidate;
3. deterministic outline finalization and bounded retry;
4. deterministic evidence packets;
5. bounded section writes;
6. grounding review and required section regeneration;
7. pedagogy review and threshold-driven targeted regeneration;
8. constrained editor;
9. deterministic validation;
10. pure render, quality evaluation, append snapshot.

Each stage:

- builds an input fingerprint;
- resolves its logical route/profile;
- checks `ReportGenerationStageRepository.find_reusable`;
- claims before the paid call;
- commits completed structured output immediately;
- marks ambiguous errors `needs_review`;
- emits no secrets or absolute paths in errors.

Refactor `ResearchReportOrchestrationService.generate_for_workflow` so artifact construction remains its first phase, then hand the complete current artifact set and `ReportContext` to the new pipeline. Do not create duplicate artifacts when only narrative generation resumes.

`report_writer` continues to call the orchestration service and remains the approved, non-user-editable plan step. Do not call the pipeline directly from a GET router.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/services/reader_report_pipeline.py apps/api/mo_api/services/report_v3_orchestration.py apps/api/mo_api/workflows/nodes/report_writer.py apps/api/mo_api/tests/unit/test_reader_report_pipeline.py apps/api/mo_api/tests/unit/test_report_v3_orchestration.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py
git commit -m "feat(report): orchestrate durable reader-ready generation"
```

---

## Task 10: Make targeted regeneration narrative-aware

**Files:**

- Modify: `apps/api/mo_api/services/report_v3_regeneration.py`
- Modify: `apps/api/mo_api/models/report_v3.py`
- Test: `apps/api/mo_api/tests/integration/test_report_v3_regeneration.py`
- Test: `apps/api/mo_api/tests/unit/test_reader_report_pipeline.py`

### Step 1: Write failing regeneration tests

Add a typed optional feedback category:

```python
feedback_category: Literal[
    "depth", "accuracy", "structure", "examples", "repetition", "evidence_boundary"
] | None = None
```

Cover:

- section feedback regenerates the owned artifact only when accuracy/evidence changes require it;
- depth/examples/structure/repetition regenerate the narrative section without mutating artifacts;
- unchanged section stages are reused;
- grounding, pedagogy, editor, quality, and snapshot rerun;
- a new snapshot version is appended;
- the same idempotency key returns the prior result;
- stale base version returns `VERSION_CONFLICT`.

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/integration/test_report_v3_regeneration.py apps/api/mo_api/tests/unit/test_reader_report_pipeline.py
```

### Step 3: Implement routing policy

Use deterministic category routing:

- `accuracy` and `evidence_boundary`: current artifact regeneration path, then dependent narrative stages;
- `depth`, `structure`, `examples`, `repetition`: preserve artifacts and invalidate only the target narrative section plus dependent global stages;
- no category: retain current safe behavior and infer nothing beyond the existing root-input/full-regeneration guard.

All paths retain `ReportFeedback`, `ResearchGenerationOperation`, base-version, and idempotency semantics.

For targeted narrative rewrites, pass the previous accepted section draft as frozen
revision context. Preserve unflagged sentences, typed locations, and valid bindings;
only flagged sentences may be rewritten against the current anchor catalog. The prior
draft is not evidence and cannot expand research scope.

Allow exactly one post-editor grounding remediation round. Server-bind every grounding
assessment to its section, route unsupported bindings and critical issues to exact
section revision directives, preserve the edited draft as revision context, then run a
distinct final grounding stage. Persist both reviews for audit and block the report if
the final exact-draft review is not a complete pass.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/services/report_v3_regeneration.py apps/api/mo_api/models/report_v3.py apps/api/mo_api/tests/integration/test_report_v3_regeneration.py apps/api/mo_api/tests/unit/test_reader_report_pipeline.py
git commit -m "feat(report): regenerate narrative sections selectively"
```

---

## Task 11: Add the exact-version read-only evidence index API

**Files:**

- Create: `apps/api/mo_api/models/report_evidence_index.py`
- Create: `apps/api/mo_api/services/report_evidence_index.py`
- Modify: `apps/api/mo_api/routers/report.py`
- Test: `apps/api/mo_api/tests/unit/test_report_evidence_index.py`
- Test: `apps/api/mo_api/tests/integration/test_research_artifacts_api.py`

### Step 1: Write failing API and service tests

Response model:

```python
class ReportEvidenceIndexResponse(BaseModel):
    task_id: str
    report_version: int
    snapshot_id: str
    items: list[ReportEvidenceIndexItem]
    prior_versions: list[int]
    later_versions: list[int]
```

Each item includes:

- `reader_ref`
- `evidence_id`
- `source_title`
- `source_type`
- `source_uri`
- `locator`
- `strength`
- `relationship`
- `excerpt`
- `captured_at`
- `affected_section_keys`
- `affected_claim_ids`
- `artifact_references`
- `also_used_in_report_versions`
- provenance fingerprint/metadata already available from the source records.

Tests must assert:

- exact historical snapshot relationships, not latest-artifact relationships;
- stable reader references;
- 404 for missing task/version;
- cross-task evidence excluded;
- GET executes zero INSERT/UPDATE/DELETE statements.

### Step 2: Run and confirm failure

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_report_evidence_index.py apps/api/mo_api/tests/integration/test_research_artifacts_api.py
```

### Step 3: Implement service and router

Add:

```python
@router.get(
    "/{task_id}/report/versions/{version}/evidence-index",
    response_model=ReportEvidenceIndexResponse,
)
def get_report_evidence_index(
    task_id: str,
    version: int,
    session: Session = Depends(get_session),
) -> ReportEvidenceIndexResponse:
    _get_task_or_404(session, task_id)
    return ReportEvidenceIndexService(session).get(task_id, version)
```

The service resolves claims and evidence from the snapshot's exact `artifact_references`; it must not use `list_latest_set` for historical versions. Derive `source_title` from normalized URI/repository/paper metadata without a model call. Expose internal IDs in the API for traceability, but the frontend hides them under technical details.

### Step 4: Run focused tests and commit

```powershell
git add apps/api/mo_api/models/report_evidence_index.py apps/api/mo_api/services/report_evidence_index.py apps/api/mo_api/routers/report.py apps/api/mo_api/tests/unit/test_report_evidence_index.py apps/api/mo_api/tests/integration/test_research_artifacts_api.py
git commit -m "feat(report): add versioned evidence index"
```

---

## Task 12: Add frontend contracts, queries, and route state for evidence traceability

**Files:**

- Modify: `apps/web/src/types/reportV3.ts`
- Create: `apps/web/src/types/reportEvidenceIndex.ts`
- Modify: `apps/web/src/types/index.ts`
- Modify: `apps/web/src/api/reportV3.ts`
- Modify: `apps/web/src/app/routePaths.ts`
- Modify: `apps/web/src/features/evidence/EvidenceView.tsx`
- Modify: `apps/web/src/features/evidence/evidenceFilters.ts`
- Test: `apps/web/src/api/reportV3.test.ts`
- Test: `apps/web/src/features/evidence/EvidenceView.test.tsx`
- Test: `apps/web/src/features/evidence/evidenceFilters.test.ts`

### Step 1: Write failing frontend tests

Cover:

- optional reader-ready metadata on old snapshots;
- exact-version evidence-index query key and URL;
- report version and section filters round-trip through search params;
- historical version banner;
- reader reference and human source title shown;
- evidence UUID hidden until “技术详情” expands;
- reverse navigation to exact report section/version.

Expected query:

```ts
reportV3Keys.evidenceIndex(taskId, version)
// ['report-v3', taskId, 'version', version, 'evidence-index']
```

### Step 2: Run and confirm failure

```powershell
Set-Location apps/web
npm.cmd run test -- src/api/reportV3.test.ts src/features/evidence/EvidenceView.test.tsx src/features/evidence/evidenceFilters.test.ts
```

### Step 3: Implement types and queries

Add:

```ts
export type ReportConclusionStatus = 'supported' | 'conditional' | 'insufficient'

export interface ReportEvidenceIndexResponse {
  task_id: string
  report_version: number
  snapshot_id: string
  items: ReportEvidenceIndexItem[]
  prior_versions: number[]
  later_versions: number[]
}
```

Extend `ReportSnapshot` with nullable/default-compatible reader fields. Add `fetchReportEvidenceIndex` and `useReportEvidenceIndex`.

Keep `/tasks/:taskId/evidence` as the canonical evidence workspace. Use query params:

```text
reportVersion={number}
section={canonical key}
evidence={id}
claim={id}
relationship={support|contradiction|gap}
```

Do not create a second evidence store or a competing route.

### Step 4: Run focused tests and commit

```powershell
git add apps/web/src/types/reportV3.ts apps/web/src/types/reportEvidenceIndex.ts apps/web/src/types/index.ts apps/web/src/api/reportV3.ts apps/web/src/app/routePaths.ts apps/web/src/features/evidence/EvidenceView.tsx apps/web/src/features/evidence/evidenceFilters.ts apps/web/src/api/reportV3.test.ts apps/web/src/features/evidence/EvidenceView.test.tsx apps/web/src/features/evidence/evidenceFilters.test.ts
git commit -m "feat(web): query versioned report evidence"
```

---

## Task 13: Replace the report overview with a long-form learning article

**Files:**

- Modify: `apps/web/src/features/report/ReportOverviewView.tsx`
- Create: `apps/web/src/features/report/components/ReportArticle.tsx`
- Create: `apps/web/src/features/report/components/ReportArticleHeader.tsx`
- Create: `apps/web/src/features/report/components/ReportEvidenceLink.tsx`
- Modify: `apps/web/src/features/report/components/ReportSectionNav.tsx`
- Modify: `apps/web/src/features/report/components/SectionRegenerateDialog.tsx`
- Modify: `apps/web/src/features/report/ReportSectionReviewView.tsx`
- Modify: `apps/web/src/index.css`
- Test: `apps/web/src/features/report/ReportOverviewView.test.tsx`
- Test: `apps/web/src/features/report/ReportSectionReviewView.test.tsx`
- Test: `apps/web/src/features/report/components/ReportArticle.test.tsx`

### Step 1: Write failing UI tests

Cover:

- full eight-section article renders, not conclusion-only preview;
- header shows title, scope/version, conclusion status, and reading time;
- supported/conditional/insufficient copy;
- `insufficient` explains why and how to improve evidence;
- evidence links preserve report version and section;
- old snapshot shows a compatibility banner and remains readable;
- incomplete narrative is clearly not final/confirmable;
- feedback category is submitted;
- loading/error/empty/fallback states;
- unsafe HTML is sanitized by `SafeMarkdown`;
- article container has no horizontal overflow and uses readable line length.

### Step 2: Run and confirm failure

```powershell
Set-Location apps/web
npm.cmd run test -- src/features/report/ReportOverviewView.test.tsx src/features/report/ReportSectionReviewView.test.tsx src/features/report/components/ReportArticle.test.tsx
```

### Step 3: Implement the reader experience

`ReportOverviewView` becomes:

- article header;
- sticky/desktop chapter navigation and mobile section menu;
- one main column rendering every section in canonical order;
- lightweight evidence links, not evidence tables;
- quality/confirmation controls after the article rather than interrupting the opening;
- explicit compatibility state for `reader_ready=false`.

Use existing `SafeMarkdown`; do not introduce raw HTML rendering. Keep exact-version selection in `?version=`.

`SectionRegenerateDialog` adds category buttons for depth, accuracy, structure, examples, repetition, and evidence boundary, and sends the selected category with feedback.

### Step 4: Run focused tests and commit

```powershell
git add apps/web/src/features/report apps/web/src/index.css
git commit -m "feat(web): present reports as learning articles"
```

---

## Task 14: Regression fixtures, documentation, and complete offline verification

**Files:**

- Modify: `docs/context/MO_PRD.md`
- Modify: `docs/context/MO_Tech.md`
- Modify: `docs/context/MO_Backend.md`
- Modify: `docs/context/MO_Frontend.md`
- Modify: `docs/context/MO_DevPlan.md`
- Modify: `docs/context/MO_Backend_Testing.md`
- Modify: `README.md`
- Add/modify fixtures under: `apps/api/mo_api/tests/fixtures/research_quality/`
- Modify: `.env.example`

### Step 1: Add end-to-end regression cases

Fixtures must cover:

- sufficient multi-source evidence;
- static repository analysis only;
- conflicting sources;
- research question/repository mismatch;
- missing paper version;
- reproduction claim without run log;
- no feasible baseline;
- unsupported model-generated fact;
- repetitive artifact-dump prose;
- Chinese task with English drift;
- shallow teaching explanation;
- strong article with honest `insufficient`.

Assertions target schema relationships and stable issue codes, not Markdown keyword snapshots alone.

### Step 2: Run the focused backend report suite

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q apps/api/mo_api/tests/unit/test_reader_report_models.py apps/api/mo_api/tests/unit/test_report_generation_stage_repository.py apps/api/mo_api/tests/unit/test_reader_report_outline.py apps/api/mo_api/tests/unit/test_reader_report_evidence.py apps/api/mo_api/tests/unit/test_reader_report_prompts.py apps/api/mo_api/tests/unit/test_reader_report_llm.py apps/api/mo_api/tests/unit/test_reader_report_validation.py apps/api/mo_api/tests/unit/test_reader_report_renderer.py apps/api/mo_api/tests/unit/test_report_v3_orchestration.py apps/api/mo_api/tests/unit/test_research_quality_gate.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py apps/api/mo_api/tests/integration/test_report_v3_regeneration.py apps/api/mo_api/tests/integration/test_research_artifacts_api.py
```

Expected: PASS, no network calls.

### Step 3: Run the full offline backend suite

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q
```

Expected: PASS. Do not run `test_report_v3_live_model.py` if the project's marker/config does not exclude it automatically; explicitly deselect the live lane when necessary.

### Step 4: Run frontend tests and build

```powershell
Set-Location apps/web
npm.cmd run test
npm.cmd run build
```

Expected: tests PASS and Vite production build succeeds.

### Step 5: Perform zero-write and compatibility checks

Verify:

- exact-version report GET and evidence-index GET execute no writes;
- an existing schema `1.0` snapshot loads and renders;
- a reader-ready snapshot appends rather than overwrites;
- a service restart reuses completed paid stages;
- raw UUIDs do not appear in rendered report Markdown;
- a correctly bounded `insufficient` report can be confirmed;
- a compatibility/fallback draft cannot be confirmed;
- PlanMode and step approval are still required.

### Step 6: Update documentation

Document:

- reader-ready projection and truth-source boundary;
- workflow stages and durable reuse;
- five logical model routes;
- narrative concurrency/attempt settings;
- evidence-index endpoint and zero-write semantics;
- frontend report/evidence navigation;
- quality issue codes;
- live-model lane remains explicit opt-in.

### Step 7: Review workspace scope and commit

```powershell
git status --short
git diff --check
git diff --stat
```

Confirm no unrelated user files are staged. Then:

```powershell
git add docs/context README.md .env.example apps/api/mo_api/tests/fixtures/research_quality
git commit -m "docs(report): document reader-ready workflow"
```

Do not commit runtime databases, screenshots, caches, private configuration, or unrelated pre-existing changes.

---

## Task 15: Surface durable progress for long report generation

- Add a zero-write report-progress API derived only from the latest durable research
  operation and narrative stages.
- Return stage-derived percentage, current chapter, persisted item count, elapsed time,
  and a dynamic remaining-time range. Omit the range until enough progress exists.
- Exclude operation keys, model profiles, prompts, paths, credentials, and provider
  diagnostics from the response.
- Poll through TanStack Query while generation is running and show progress on the
  workflow page. Explain long model waits, bounded retries, quality-remediation time,
  safe page exit, and server-state recovery without inventing a precise countdown.
- Cover backend projection/API behavior, frontend API paths, card states, workflow
  integration, lint, TypeScript, and production build.

---

## Completion checklist

- A student can learn concepts, mechanisms, differences, trade-offs, and open questions from the article itself.
- Detailed data is secondary and available through the exact-version evidence index.
- Important non-pending conclusions resolve to valid claims/evidence within two interactions.
- `无法下结论` is explicit and actionable when evidence is insufficient.
- No raw evidence UUID list or internal artifact/entity field leaks into article prose.
- Static inspection is never described as executed reproduction.
- Changed/missing sections regenerate without replaying completed paid stages.
- Historical snapshots and legacy cached reports remain readable.
- GET endpoints remain side-effect free.
- Six existing quality dimensions remain API-compatible.
- PlanMode, approval, claim/evidence validation, and confirmation gates remain intact.
- Focused and full offline test suites pass; frontend production build passes.
