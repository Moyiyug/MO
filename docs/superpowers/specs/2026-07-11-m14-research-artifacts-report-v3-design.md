# M14 Research Artifacts and Report V3 Design

**Date:** 2026-07-11
**Status:** Approved design
**Scope:** Backend domain, persistence, API, workflow integration, and offline regression suite
**PRD:** F-011, F-018, F-019, F-020, P-007, P-011, R-001, R-003, R-004

## 1. Scope Decision

M14 delivers the complete backend contract for versioned research artifacts and
Report V3. The full ResearchArtifactsPage, Report V3 page, and route migration
remain M16 work. M14 exposes typed APIs that M16 can consume without adding a
second request or state system.

The implementation uses an additive V3 pipeline:

- versioned typed artifacts are the domain truth;
- report Markdown is a rendered snapshot;
- legacy reports remain a read-only fallback during migration;
- deterministic builders always produce a valid baseline;
- ModelGateway enhancement is optional and must pass the same validators;
- critical evidence failures block confirmation regardless of aggregate score.

The user explicitly approved live model calls for M14 verification on
2026-07-11. Live tests are an opt-in integration lane in addition to, not a
replacement for, deterministic offline regression tests.

## 2. Goals

1. Persist six typed, versioned research artifact families with provenance.
2. Build Report V3 from explicit artifact versions inside the durable
   `report_writer` workflow node.
3. Validate schema, claims, evidence references, critical research gaps, and
   reproducibility language before a report can be confirmed.
4. Persist report snapshots, feedback, quality evaluations, and regeneration
   history without overwriting prior versions.
5. Support artifact- and section-targeted regeneration with optimistic version
   checks and durable idempotency.
6. Keep current report read/export clients working through a compatibility
   projection.
7. Establish 24 representative offline regression fixtures across all four
   report templates.
8. Exercise the configured real ModelGateway path with bounded live integration
   tests after the offline suite is green.

## 3. Non-Goals

- M16 page, layout, and route implementation.
- M15 conversation, skill, and tool runtime.
- Event sourcing or a new database framework.
- Autonomous web/model calls outside the approved task workflow.
- Unbounded live-model test matrices or assertions tied to exact prose.
- Converting a legacy V2 Markdown report into fabricated typed artifacts.
- Replacing EvidenceItem, Task, Plan, ModelGateway, or the M13 execution control
  plane.

## 4. Current-State Constraints

The design must build on the current worktree, including the uncommitted M13
durability changes:

- `report_writer` is the real workflow completion boundary.
- `ReportGenerationOperationRepository` prevents ambiguous paid retries.
- `reports.task_id` is unique and current regeneration overwrites the row.
- `ReportService` currently owns context aggregation, synthesis, section
  building, polishing, rendering, persistence, and state transitions.
- `ResearchQuality` is a compatibility summary, not the F-020 six-dimensional
  evaluation contract.
- GET report endpoints are side-effect free.

M14 must not undo or bypass these boundaries. It replaces overwrite semantics
with new append-only V3 tables and reduces the legacy service to compatibility
responsibilities.

## 5. Architecture

```text
ResearchContextService
        |
        v
ArtifactBuilderRegistry
        |
        v
ClaimEvidenceValidator
        |
        v
ReportNarrativeRenderer
        |
        v
ReportQualityGate
        |
        v
ResearchReportOrchestrationService
        |
        +--> ResearchArtifactRepository
        +--> ReportSnapshotRepository
        +--> ReportQualityEvaluationRepository
        +--> ReportFeedbackRepository
        +--> ResearchGenerationOperationRepository
```

The orchestration service is the transaction and state boundary. Builders,
validators, evaluators, renderers, and compatibility mappers are pure or
side-effect-limited components that can be tested independently.

## 6. Domain Models

### 6.1 Artifact Envelope

`ResearchArtifact` contains:

| Field | Type | Rule |
|---|---|---|
| `id` | string | immutable identifier |
| `task_id` | string | owning task |
| `artifact_type` | `ArtifactType` | one of the six canonical types |
| `version` | positive integer | monotonic within task and type |
| `schema_version` | string | initial value `1.0` |
| `payload` | discriminated payload union | validated from artifact type |
| `claims` | list of `ReportClaim` | common claim/evidence surface |
| `evidence_ids` | list of string | de-duplicated artifact-level evidence |
| `provenance` | `ArtifactProvenance` | complete authoring lineage |
| `created_at` | UTC datetime | server generated |
| `supersedes_id` | optional string | previous version of the same type |

`ArtifactType` values:

```text
research_brief
research_landscape
evidence_map
method_assessment
experiment_plan
decision_memo
```

`ArtifactProvenance` contains builder name/version, authoring source,
plan version, input artifact versions, input evidence IDs, source fingerprint,
optional ModelGateway profile ID, generation reason, and warnings. It stores a
profile identifier rather than a hard-coded model name or secret.

Authoring sources are `deterministic_builder`, `model_enhanced`,
`targeted_regeneration`, and `user_revision`.

### 6.2 Typed Payloads

`ResearchBriefPayload`:

- research question;
- objectives;
- scope;
- assumptions;
- constraints;
- inclusion and exclusion criteria;
- success criteria;
- unknowns.

`ResearchLandscapePayload`:

- method families;
- repository, paper, web, and approach entities;
- typed relationships among entities;
- field-level gaps;
- source coverage summary.

`EvidenceMapPayload`:

- claim/evidence links;
- contradictions with both evidence sides;
- coverage gaps;
- source-strength summary;
- unresolved questions.

`MethodAssessmentPayload`:

- one assessment per method or approach;
- conceptual contribution;
- empirical support;
- implementation maturity;
- reproducibility;
- transferability;
- limitations;
- comparison evidence.

`ExperimentPlanPayload`:

- hypotheses and rationales;
- baselines;
- independent, dependent, and controlled variables;
- datasets;
- metrics;
- ablations;
- resource requirements;
- falsification criteria;
- expected outputs;
- execution risks.

`DecisionMemoPayload`:

- decision scope;
- scenario recommendations;
- alternatives;
- decision triggers;
- limitations;
- required next checks;
- confidence statement.

All recommendation claims remain `recommendation`, include evidence IDs, and
require user review. Missing support becomes a `pending` claim or a structured
coverage gap; it is never promoted to fact.

### 6.3 Report Snapshot

`ReportSnapshot` contains:

- `id`, `task_id`, and monotonic `version`;
- `schema_version` and report template;
- explicit `{artifact_type: artifact_id/version}` references;
- canonical V3 sections;
- rendered Markdown;
- pending warnings and dependency warnings;
- `draft | blocked | confirmed` status;
- `quality_evaluation_id`;
- provenance, creation time, and `supersedes_id`.

Canonical V3 section keys are:

```text
conclusion
problem_framing
research_landscape
method_comparison
gaps_and_contradictions
experiment_plan
decision_path
limitations_and_references
```

Each section declares one primary artifact owner. Section regeneration uses
that mapping and never treats edited Markdown as domain truth.

### 6.4 Quality Evaluation

`ReportQualityEvaluation` contains:

- snapshot and task identity;
- evaluator version;
- deterministic gate result;
- one `QualityDimensionResult` per F-020 dimension;
- aggregate score for display only;
- blocking issues;
- non-blocking issues and evaluator warnings;
- creation time.

Each dimension result stores `score`, `reasons`, and stable `issue_codes`.

### 6.5 Feedback and Operations

`ReportFeedback` contains target kind, target artifact or section key, base
version, text, idempotency key, authoring source, creation time, and the artifact
and snapshot versions that applied it.

`ResearchGenerationOperation` contains operation key, task, target, base
version, owner, status, input fingerprint, result artifact/snapshot IDs,
timestamps, and a sanitized error summary. Its state machine is
`running -> completed | needs_review` and follows M13 single-owner semantics.

## 7. Persistence

M14 adds the following tables without altering legacy rows:

### `research_artifacts`

- indexed `task_id`, `artifact_type`, and `created_at`;
- JSON payload, claims, evidence IDs, and provenance;
- unique `(task_id, artifact_type, version)`;
- indexed `supersedes_id`.

### `report_snapshots`

- indexed `task_id`, status, and creation time;
- JSON artifact references, sections, warnings, and provenance;
- Markdown text;
- unique `(task_id, version)`;
- indexed `supersedes_id`.

### `report_quality_evaluations`

- indexed task and snapshot IDs;
- JSON dimension results, blockers, and warnings;
- unique `(report_snapshot_id, evaluator_version)`.

### `report_feedback`

- indexed task, target kind, and target key;
- unique idempotency key;
- applied artifact/snapshot references.

### `research_generation_operations`

- primary operation key;
- indexed task, owner, status, and result references;
- sanitized error summary only.

New repository write methods use `session.flush()` and leave commit control to
the orchestration service. This allows artifacts, snapshot, evaluation, and
operation completion to be committed atomically. Read methods never mutate or
backfill data.

The existing `init_db` path creates new tables and indexes idempotently. Because
M14 adds tables rather than columns, existing SQLite databases need no lossy
rewrite. Legacy reports remain readable until a V3 snapshot is generated.

## 8. Artifact Builders

The builder dependency order is:

```text
ResearchBrief
  |--> ResearchLandscape
  |--> EvidenceMap
          |--> MethodAssessment
                  |--> ExperimentPlan
                          |--> DecisionMemo
```

Inputs by builder:

| Builder | Primary inputs |
|---|---|
| ResearchBrief | Task, approved Plan, clarification answers, permissions |
| ResearchLandscape | RepoCards, paper/web evidence, ResearchBrief |
| EvidenceMap | all EvidenceItems, known claims, ResearchBrief |
| MethodAssessment | Landscape, EvidenceMap, Comparison, Reproducibility |
| ExperimentPlan | Brief, MethodAssessment, EvidenceMap, resource constraints |
| DecisionMemo | all previous artifacts and their quality state |

Every builder first produces a deterministic valid payload. An optional
`ArtifactModelEnhancer` may request structured output through ModelGateway.
Enhanced output is accepted only after Pydantic validation, evidence-reference
validation, and label-boundary validation. Failure keeps the deterministic
result and adds a provenance warning and quality issue.

Builders do not persist independently. They return candidate artifacts to the
orchestration service so a failed pipeline cannot leave a partial committed
version set.

## 9. Generation Pipeline

Full generation performs:

1. Load a stable `ResearchContext` and compute its source fingerprint.
2. Claim a durable V3 operation keyed by task, plan version, and fingerprint.
3. Reuse an already-completed operation on checkpoint resume.
4. Build all six candidate artifacts in dependency order.
5. Validate schemas, claims, evidence references, and provenance.
6. Render canonical sections and Markdown from explicit candidate versions.
7. Run deterministic critical gates, then optional rubric/model evaluation.
8. Flush artifacts, snapshot, evaluation, and operation result in one
   transaction.
9. Let `report_writer` return the snapshot ID to the execute graph.

A critical quality failure does not discard the research output. The pipeline
persists a blocked draft for user review, and the task enters the normal report
review path. Construction failures such as invalid schema, dangling task
identity, or an unresolvable version reference fail the workflow node.

Rendering is pure: it accepts artifact values and returns sections/Markdown.
Rendering never updates an artifact, feedback record, task state, or evidence
record.

## 10. Deterministic Quality Gate

Critical checks run before aggregate or model scoring:

1. all six required artifact types exist and validate;
2. every non-pending claim has evidence IDs;
3. every referenced evidence item exists and belongs to the task;
4. model inference is not labeled fact;
5. reproduction success claims reference run-log evidence;
6. contradictions and coverage gaps are represented structurally;
7. ExperimentPlan includes hypothesis, baseline, metric, resources, and
   falsification criteria;
8. DecisionMemo recommendations include evidence, alternatives, limitations,
   and decision triggers;
9. snapshot artifact references exist and are immutable.

The six scored dimensions are:

- research-question coverage;
- claim/evidence support and citation association;
- cross-source synthesis;
- uncertainty and contradiction handling;
- experiment and actionability quality;
- source quality and provenance.

`aggregate_score` never overrides a blocker. A blocked snapshot remains
reviewable and exportable as a draft but cannot transition the task to `DONE`.
Low scores without critical blockers remain reviewable and can be confirmed by
the user.

Confirmation reloads the requested snapshot and its evaluation, verifies that
artifact references still match, and reruns deterministic checks before the
task state transition. Failure returns `409 QUALITY_GATE_BLOCKED` with stable
issue codes and actionable summaries.

Legacy `ResearchQuality` is derived from the latest persisted evaluation for
the existing response model. It is not independently authored or persisted as
the quality source of truth.

## 11. Targeted Regeneration

Artifact regeneration requires:

- target artifact type;
- exact base version;
- non-empty feedback;
- client idempotency key.

The service checks that the base version is still latest, persists feedback,
claims an operation, rebuilds only the target artifact, re-renders a new
snapshot, and evaluates the new snapshot. Other artifact references remain on
their prior versions.

Section regeneration maps a section key to one primary artifact type and uses
the same operation. The mapping is:

| Section | Primary artifact |
|---|---|
| conclusion | DecisionMemo |
| problem_framing | ResearchBrief |
| research_landscape | ResearchLandscape |
| method_comparison | MethodAssessment |
| gaps_and_contradictions | EvidenceMap |
| experiment_plan | ExperimentPlan |
| decision_path | DecisionMemo |
| limitations_and_references | EvidenceMap |

If feedback changes the research question, scope, source set, or approved
constraints, targeted regeneration returns `FULL_REGENERATION_REQUIRED`. It
does not silently rebuild dependent artifacts. Full regeneration creates one
new version of every artifact and one new snapshot.

Version comparison returns structured differences with `path`, change type,
before value, and after value. Markdown diff is not the version contract.

## 12. API Contract

### Artifact reads

```text
GET /api/tasks/{task_id}/artifacts
GET /api/tasks/{task_id}/artifacts/{artifact_type}?version=N
GET /api/tasks/{task_id}/artifacts/{artifact_type}/versions
GET /api/tasks/{task_id}/artifacts/{artifact_type}/compare?from_version=N&to_version=M
```

The index returns latest version, available versions, provenance summary,
evidence coverage, blocker count, and the current snapshot reference. Reads are
strictly side-effect free.

### Report version reads

```text
GET /api/tasks/{task_id}/report/versions
GET /api/tasks/{task_id}/report/versions/{version}
GET /api/tasks/{task_id}/report/quality
```

### Regeneration writes

```text
POST /api/tasks/{task_id}/artifacts/{artifact_type}/regenerate
POST /api/tasks/{task_id}/report/sections/{section_key}/regenerate
```

Both use a typed request with `base_version`, `feedback`, and
`idempotency_key`. Responses include the new artifact, snapshot summary,
evaluation summary, and preserved feedback ID.

### Existing compatibility routes

- `GET /report` projects the latest V3 snapshot to the current `Report` model;
- when no V3 snapshot exists, it reads the legacy `reports` row;
- `POST /generate-report` reuses the workflow snapshot and advances review;
- `POST /regenerate-report` performs explicit full V3 regeneration;
- `POST /confirm-report` confirms the latest or explicitly requested snapshot;
- `POST /export` exports snapshot Markdown.

Compatibility projection is one-way and read-only. It does not recreate
artifacts from legacy sections or write a second current report.

## 13. Error Contract

Stable service/API codes:

| Code | HTTP | Meaning |
|---|---:|---|
| `ARTIFACT_NOT_FOUND` | 404 | requested artifact/version is absent |
| `REPORT_SNAPSHOT_NOT_FOUND` | 404 | requested snapshot is absent |
| `ARTIFACT_VALIDATION_FAILED` | 422 | candidate payload or claim is invalid |
| `VERSION_CONFLICT` | 409 | base version is stale |
| `IDEMPOTENCY_CONFLICT` | 409 | key is reused with different input |
| `FULL_REGENERATION_REQUIRED` | 409 | feedback changes root research context |
| `QUALITY_GATE_BLOCKED` | 409 | critical blockers prevent confirmation |
| `REPORT_NOT_READY` | 409 | task state cannot generate or confirm |
| `GENERATION_NEEDS_REVIEW` | 409 | prior paid attempt is ambiguous |

Errors expose stable issue codes, sanitized summaries, and a next action. They
never expose absolute paths, stack traces, secrets, tokens, or raw model output.

## 14. State and Approval Rules

- PlanMode and plan approval remain prerequisites for ExecuteMode.
- `report_writer` runs only in the approved execute graph.
- Existing step approval and paid-model policy remain in force.
- Targeted or full regeneration is an explicit POST action and is never
  triggered by GET.
- A final recommendation remains user-reviewable.
- `REPORT_DRAFT -> REVIEW_REQUIRED -> DONE` continues through the existing task
  state machine.
- A blocked quality evaluation prevents `REVIEW_REQUIRED -> DONE`.

## 15. Test Strategy

Implementation follows red-green-refactor. New production behavior is preceded
by a focused failing test.

### Unit coverage

- all six payload schemas and envelope discrimination;
- artifact, snapshot, feedback, evaluation, and operation repositories;
- monotonic version allocation and optimistic conflicts;
- each deterministic builder;
- claim/evidence and run-log validators;
- all critical issue codes and six quality dimensions;
- renderer purity and compatibility projection;
- structured version comparison;
- root-context-change detection.

### Integration coverage

- artifact and report version read APIs;
- full workflow V3 generation;
- checkpoint/resume without duplicate versions or model calls;
- artifact-targeted regeneration;
- section-targeted regeneration;
- feedback persistence across failed and successful attempts;
- stale base version and idempotency conflict responses;
- blocked and successful confirmation;
- legacy GET/export compatibility;
- deletion of all new task-owned records.

### Quality regression set

Create 24 offline fixture cases: each of
`research_landscape`, `reproduction_review`, `method_selection`, and
`experiment_planning` is combined with:

1. sufficient evidence;
2. missing evidence;
3. conflicting sources;
4. unclear repository/paper version relationship;
5. reproduction claim without run log;
6. no feasible baseline.

Each fixture stores typed context input, expected critical issue codes, expected
claim/evidence relationships, and minimum dimension scores. Tests assert domain
objects and issue codes rather than Markdown keywords. The regression lane
mocks all external/model capabilities and requires no network or paid API.

### Live model integration lane

Live tests use an explicit pytest marker and environment opt-in so ordinary
`pytest` remains deterministic. The lane uses the configured ModelGateway
profile and real credentials from environment/config only; it never embeds or
prints model names, keys, base URLs, tokens, or raw sensitive responses.

The bounded live suite covers:

1. one artifact enhancement call with structured output validation;
2. one malformed/partial-output recovery path where practical through a
   controlled gateway wrapper;
3. one complete Report V3 generation from fixture evidence;
4. post-model claim/evidence validation and quality-gate enforcement;
5. provenance recording of the profile identifier and evaluator version.

Assertions target schemas, evidence associations, issue codes, and successful
snapshot persistence rather than exact generated wording. Each call has the
existing ModelGateway timeout/retry limits, and the suite records sanitized
latency/usage metadata when the provider returns it. The explicit approval in
this design permits these M14 live calls; future unrelated paid or long-running
tests still require their own approval.

## 16. Migration and Rollout

1. Add models, tables, repositories, and repository tests.
2. Add builders, validators, renderer, and quality gate behind service-level
   interfaces.
3. Add V3 orchestration and switch `report_writer` to it while retaining the
   M13 durable operation boundary.
4. Add read APIs, regeneration APIs, feedback, comparison, and confirmation
   enforcement.
5. Add 24 regression fixtures and complete integration coverage.
6. Run the bounded real-model integration lane through ModelGateway.
7. Update backend/context/testing documentation and mark M14 complete only
   after the full backend suite and approved live lane pass.

Existing V2 reports are not bulk transformed. They remain available through
the fallback until the user explicitly runs V3 generation. This avoids
inventing provenance or evidence that did not exist in the original data.

## 17. Acceptance Mapping

| Requirement | Evidence of completion |
|---|---|
| F-018 typed/versioned artifacts | schema, repository, builder, and API tests for all six types |
| F-018 provenance/evidence | persisted provenance and evidence-reference tests |
| F-019 real resumable report node | execute workflow resume/idempotency integration tests |
| F-019 GET side-effect free | repository count/state assertions around every GET |
| F-019 versions/feedback/regeneration | version, feedback, and targeted regeneration integration tests |
| F-019 Markdown does not mutate artifacts | renderer purity and read-only API tests |
| F-020 deterministic-first gate | call-order and critical blocker tests |
| F-020 six dimensions | persisted dimension-result tests |
| F-020 evaluator version | evaluation repository/API assertions |
| F-020 20-30 regression cases | 24 committed offline fixtures and parametrized tests |
| ModelGateway live behavior | approved, bounded live integration test output |
| R-003 claim/evidence integrity | schema plus cross-reference validator tests |
| R-004 approval and paid retry safety | workflow approval and durable operation tests |

## 18. Design Self-Review Result

- No placeholder requirements remain.
- The design has one domain truth: versioned artifacts and snapshots.
- All six artifact types, six quality dimensions, four templates, and 24
  fixtures have explicit coverage.
- Offline regression remains deterministic, while approved live calls verify
  the real ModelGateway integration without making prose brittle.
- Legacy compatibility is one-way and cannot mutate V3 state.
- M14 backend scope is separated from M15 conversation and M16 UI work.
- Critical evidence failures cannot be hidden by aggregate or model scoring.
