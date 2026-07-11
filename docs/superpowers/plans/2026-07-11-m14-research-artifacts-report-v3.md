# M14 Research Artifacts and Report V3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver six versioned research artifacts, deterministic quality gates, versioned Report V3 snapshots, targeted regeneration with feedback, and offline plus bounded live-model verification.

**Architecture:** Add append-only V3 domain tables and focused repositories. Build artifacts with deterministic builders and optional ModelGateway enhancement, render immutable snapshots, run deterministic gates before scoring, and commit artifacts/snapshot/evaluation atomically inside the durable `report_writer` boundary. Existing report routes become one-way compatibility projections.

**Tech Stack:** Python 3.13, FastAPI 0.136, Pydantic 2, SQLModel/SQLite, LangGraph 1.2, pytest/pytest-asyncio, existing ModelGateway.

## Global Constraints

- Preserve R-001, R-003, and R-004.
- The user approved bounded real ModelGateway calls for M14 verification on 2026-07-11.
- Default pytest remains offline; live tests require an explicit marker and environment opt-in.
- Do not hardcode model names, base URLs, keys, tokens, or runtime paths.
- GET routes are side-effect free; Markdown never mutates artifacts.
- Critical gates run before aggregate/model scoring and cannot be overridden by total score.
- Keep M13 execution leases, interrupts, checkpoints, and ambiguous-paid-retry protection intact.
- Preserve unrelated worktree changes. M15 conversation and M16 UI/routes are out of scope.

## Planned File Map

Create:

```text
apps/api/mo_api/models/research_artifact.py
apps/api/mo_api/models/report_v3.py
apps/api/mo_api/models/research_generation.py
apps/api/mo_api/storage/research_artifact_repository.py
apps/api/mo_api/storage/report_v3_repository.py
apps/api/mo_api/services/artifact_builders.py
apps/api/mo_api/services/artifact_validation.py
apps/api/mo_api/services/research_quality.py
apps/api/mo_api/services/report_v3_renderer.py
apps/api/mo_api/services/report_v3_compatibility.py
apps/api/mo_api/services/report_v3_orchestration.py
apps/api/mo_api/services/report_v3_regeneration.py
apps/api/mo_api/routers/artifacts.py
```

Modify only at existing ownership boundaries: `storage/tables.py`,
`storage/repositories.py`, `services/report_context.py`, `services/report_service.py`,
`routers/report.py`, `workflows/nodes/report_writer.py`, `workflows/state.py`,
`main.py`, task deletion, test fixtures, pytest config, and context docs.

---

## Task 1: Typed domain models

**Files:**
- Create: `apps/api/mo_api/models/research_artifact.py`
- Create: `apps/api/mo_api/models/report_v3.py`
- Create: `apps/api/mo_api/models/research_generation.py`
- Test: `apps/api/mo_api/tests/unit/test_research_artifact_models.py`

**Interfaces:**
- `ArtifactType`, `AuthoringSource`, six typed payloads, `ArtifactProvenance`, `ResearchArtifact`.
- `ReportSnapshot`, `ReportQualityEvaluation`, `ReportFeedback`, regeneration requests.
- `ResearchGenerationOperation` and operation status.

- [ ] **Step 1: Write failing schema tests**

```python
def test_research_brief_artifact_validates_payload():
    artifact = ResearchArtifact(
        id="a1",
        task_id="t1",
        artifact_type=ArtifactType.RESEARCH_BRIEF,
        version=1,
        payload=ResearchBriefPayload(
            research_question="Which method is reproducible?",
            objectives=["compare methods"],
            scope=["public repositories"],
            assumptions=[],
            constraints=["no GPU"],
            inclusion_criteria=["documented setup"],
            exclusion_criteria=["private datasets"],
            success_criteria=["evidence-backed decision"],
            unknowns=["runtime cost"],
        ),
        provenance=_provenance(),
        created_at=datetime.now(timezone.utc),
    )
    assert artifact.payload.research_question.startswith("Which")


def test_quality_requires_all_six_dimensions():
    with pytest.raises(ValueError, match="quality dimensions"):
        _quality(dimensions=[])
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_research_artifact_models.py -q
```

Expected: import failure because the new model modules do not exist.

- [ ] **Step 3: Implement exact enums and envelopes**

```python
class ArtifactType(str, Enum):
    RESEARCH_BRIEF = "research_brief"
    RESEARCH_LANDSCAPE = "research_landscape"
    EVIDENCE_MAP = "evidence_map"
    METHOD_ASSESSMENT = "method_assessment"
    EXPERIMENT_PLAN = "experiment_plan"
    DECISION_MEMO = "decision_memo"


class ResearchArtifact(BaseModel):
    id: str
    task_id: str
    artifact_type: ArtifactType
    version: int = Field(ge=1)
    schema_version: str = "1.0"
    payload: ArtifactPayload
    claims: list[ReportClaim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    provenance: ArtifactProvenance
    created_at: datetime
    supersedes_id: str | None = None
```

Implement every approved payload field with nested Pydantic models, not untyped dictionaries. Add model validators for artifact-type/payload matching, unique artifact references, and exactly six quality dimensions.

- [ ] **Step 4: Implement typed write requests**

```python
class RegenerateArtifactRequest(BaseModel):
    base_version: int = Field(ge=1)
    feedback: str = Field(min_length=1, max_length=4000)
    idempotency_key: str = Field(min_length=8, max_length=200)


class ConfirmReportRequest(BaseModel):
    snapshot_version: int | None = Field(default=None, ge=1)
```

`ReportQualityEvaluation` exposes these derived interfaces so all later tasks use
one stable contract:

```python
@property
def is_blocked(self) -> bool:
    return bool(self.blocking_issues)

@property
def blocking_issue_codes(self) -> list[str]:
    return [issue.code for issue in self.blocking_issues]

def score_for(self, dimension: QualityDimension) -> float:
    return next(item.score for item in self.dimensions if item.dimension is dimension)
```

- [ ] **Step 5: Verify GREEN and commit**

Run the Step 2 command; expect all tests to pass.

```powershell
git add -- apps/api/mo_api/models/research_artifact.py apps/api/mo_api/models/report_v3.py apps/api/mo_api/models/research_generation.py apps/api/mo_api/tests/unit/test_research_artifact_models.py
git commit -m "feat: add typed research artifact models"
```

---

## Task 2: Append-only persistence and task deletion

**Files:**
- Modify: `apps/api/mo_api/storage/tables.py`
- Create: `apps/api/mo_api/storage/research_artifact_repository.py`
- Create: `apps/api/mo_api/storage/report_v3_repository.py`
- Modify: `apps/api/mo_api/storage/repositories.py`
- Test: `apps/api/mo_api/tests/unit/test_research_artifact_repository.py`
- Test: `apps/api/mo_api/tests/unit/test_report_v3_repository.py`
- Modify: `apps/api/mo_api/tests/unit/test_task_delete.py`

**Interfaces:** Append-only artifact/snapshot repositories; quality, feedback, and generation-operation repositories; orchestration-owned commits.

- [ ] **Step 1: Write failing version tests**

```python
def test_artifact_versions_append_and_preserve_history(engine):
    with Session(engine) as session:
        repo = ResearchArtifactRepository(session)
        first = repo.create_next(_candidate("t1", ArtifactType.RESEARCH_BRIEF))
        session.commit()
        second = repo.create_next(
            _candidate("t1", ArtifactType.RESEARCH_BRIEF),
            expected_base_version=1,
        )
        session.commit()
        assert [a.version for a in repo.list_versions(
            "t1", ArtifactType.RESEARCH_BRIEF
        )] == [2, 1]
        assert second.supersedes_id == first.id


def test_stale_base_version_is_rejected(engine):
    with Session(engine) as session:
        repo = ResearchArtifactRepository(session)
        repo.create_next(_candidate("t1", ArtifactType.EVIDENCE_MAP))
        session.commit()
        with pytest.raises(ArtifactVersionConflict):
            repo.create_next(
                _candidate("t1", ArtifactType.EVIDENCE_MAP),
                expected_base_version=0,
            )
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_research_artifact_repository.py apps/api/mo_api/tests/unit/test_report_v3_repository.py -q
```

- [ ] **Step 3: Add five tables with unique constraints**

Add `research_artifacts`, `report_snapshots`, `report_quality_evaluations`,
`report_feedback`, and `research_generation_operations`. Enforce unique
`(task_id, artifact_type, version)`, `(task_id, version)`,
`(snapshot_id, evaluator_version)`, feedback idempotency key, and operation key.

- [ ] **Step 4: Implement repositories without internal commits**

```python
class ResearchArtifactRepository:
    def create_next(
        self,
        candidate: ArtifactCandidate,
        *,
        expected_base_version: int | None = None,
    ) -> ResearchArtifact:
        latest = self.get_latest(task_id=candidate.task_id, artifact_type=candidate.artifact_type)
        latest_version = latest.version if latest is not None else 0
        if expected_base_version is not None and expected_base_version != latest_version:
            raise ArtifactVersionConflict(candidate.task_id, candidate.artifact_type)
        artifact = candidate.to_artifact(
            version=latest_version + 1,
            supersedes_id=latest.id if latest is not None else None,
        )
        self.session.add(_artifact_to_row(artifact))
        self.session.flush()
        return artifact

    def get_latest(
        self, task_id: str, artifact_type: ArtifactType
    ) -> ResearchArtifact | None:
        row = self.session.exec(
            select(ResearchArtifactTable)
            .where(ResearchArtifactTable.task_id == task_id)
            .where(ResearchArtifactTable.artifact_type == artifact_type.value)
            .order_by(ResearchArtifactTable.version.desc())
        ).first()
        return _row_to_artifact(row) if row is not None else None

    def list_versions(
        self, task_id: str, artifact_type: ArtifactType
    ) -> list[ResearchArtifact]:
        rows = self.session.exec(
            select(ResearchArtifactTable)
            .where(ResearchArtifactTable.task_id == task_id)
            .where(ResearchArtifactTable.artifact_type == artifact_type.value)
            .order_by(ResearchArtifactTable.version.desc())
        ).all()
        return [_row_to_artifact(row) for row in rows]
```

`ArtifactCandidate.to_artifact()` and the two row mapping helpers are implemented
in the same repository module; they copy the validated candidate data and never
accept raw unvalidated JSON.

Convert concurrent unique-constraint loss into typed version conflicts. The operation repository returns completed same-fingerprint results and blocks ambiguous prior attempts before model calls.

- [ ] **Step 5: Extend task bundle deletion**

Add all five table types to `TaskRepository.delete_bundle()` and seed/assert them in `test_delete_task_removes_associated_storage`.

- [ ] **Step 6: Verify GREEN and commit**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_research_artifact_repository.py apps/api/mo_api/tests/unit/test_report_v3_repository.py apps/api/mo_api/tests/unit/test_task_delete.py -q
git add -- apps/api/mo_api/storage/tables.py apps/api/mo_api/storage/research_artifact_repository.py apps/api/mo_api/storage/report_v3_repository.py apps/api/mo_api/storage/repositories.py apps/api/mo_api/tests/unit/test_research_artifact_repository.py apps/api/mo_api/tests/unit/test_report_v3_repository.py apps/api/mo_api/tests/unit/test_task_delete.py
git commit -m "feat: persist versioned research artifacts"
```

---

## Task 3: Stable research context and deterministic builders

**Files:**
- Modify: `apps/api/mo_api/services/report_context.py`
- Create: `apps/api/mo_api/services/artifact_builders.py`
- Test: `apps/api/mo_api/tests/unit/test_artifact_builders.py`

**Interfaces:** Stable SHA-256 source fingerprint; registry with six builders; injected optional enhancer.

- [ ] **Step 1: Write failing builder tests**

```python
@pytest.mark.parametrize("artifact_type", list(ArtifactType))
def test_registry_builds_all_artifact_types(artifact_type, report_context):
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    assert built[artifact_type].artifact_type is artifact_type
    assert built[artifact_type].provenance.source_fingerprint


def test_experiment_plan_has_falsification_criteria(report_context):
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    assert all(
        h.falsification_criteria
        for h in built[ArtifactType.EXPERIMENT_PLAN].payload.hypotheses
    )
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_artifact_builders.py -q
```

- [ ] **Step 3: Add stable fingerprint and DAG**

```python
BUILD_ORDER = (
    ArtifactType.RESEARCH_BRIEF,
    ArtifactType.RESEARCH_LANDSCAPE,
    ArtifactType.EVIDENCE_MAP,
    ArtifactType.METHOD_ASSESSMENT,
    ArtifactType.EXPERIMENT_PLAN,
    ArtifactType.DECISION_MEMO,
)


def source_fingerprint(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"
```

Fingerprint task input, approved plan/version, evidence content hashes, RepoCard IDs, comparison/reproducibility IDs, and report-seed timestamps.

- [ ] **Step 4: Implement deterministic-first builders and optional enhancer**

```python
class ArtifactModelEnhancer(Protocol):
    async def enhance(
        self, candidate: ArtifactCandidate, *, output_language: str
    ) -> ArtifactCandidate:
        pass
```

Validate enhanced structured output with the same Pydantic and evidence rules. On gateway/parse/validation failure, keep the deterministic candidate and add a sanitized provenance warning.

- [ ] **Step 5: Verify GREEN and commit**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_artifact_builders.py -q
git add -- apps/api/mo_api/services/report_context.py apps/api/mo_api/services/artifact_builders.py apps/api/mo_api/tests/unit/test_artifact_builders.py
git commit -m "feat: build deterministic research artifacts"
```

---

## Task 4: Claim/evidence validation and F-020 quality gate

**Files:**
- Create: `apps/api/mo_api/services/artifact_validation.py`
- Create: `apps/api/mo_api/services/research_quality.py`
- Test: `apps/api/mo_api/tests/unit/test_artifact_validation.py`
- Test: `apps/api/mo_api/tests/unit/test_research_quality_gate.py`

**Interfaces:** `ValidationIssue`; `ClaimEvidenceValidator`; six-dimensional `ReportQualityGate`; `QualityGateBlocked`.

- [ ] **Step 1: Write failing blocker tests**

```python
def test_missing_evidence_reference_blocks_confirmation(artifact_set, evidence):
    result = _evaluate_with_claim(
        artifact_set,
        evidence,
        ReportClaim(
            id="c1",
            claim="Method A is reproducible",
            label=ClaimLabel.FACT,
            evidence_ids=["missing"],
        ),
    )
    assert result.is_blocked
    assert "EVIDENCE_REFERENCE_MISSING" in result.blocking_issue_codes


def test_total_score_cannot_hide_falsification_blocker(artifact_set, evidence):
    result = _evaluate_without_falsification(artifact_set, evidence)
    assert result.aggregate_score > 0
    assert result.is_blocked
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_artifact_validation.py apps/api/mo_api/tests/unit/test_research_quality_gate.py -q
```

- [ ] **Step 3: Implement stable blocking issue codes**

Implement `REQUIRED_ARTIFACT_MISSING`, `CLAIM_EVIDENCE_REQUIRED`,
`EVIDENCE_REFERENCE_MISSING`, `EVIDENCE_TASK_MISMATCH`,
`MODEL_INFERENCE_LABELED_FACT`, `REPRODUCTION_RUN_LOG_REQUIRED`,
`FALSIFICATION_CRITERIA_REQUIRED`, all required experiment fields, all required
decision fields, and `SNAPSHOT_ARTIFACT_REFERENCE_INVALID`.

- [ ] **Step 4: Implement six deterministic dimensions**

Return score 0-100, reasons, and issue codes for question coverage, claim/evidence support, cross-source synthesis, uncertainty/contradictions, actionability, and source quality/provenance. Aggregate is the mean; `is_blocked` depends only on blocking issues.

- [ ] **Step 5: Verify GREEN and commit**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_artifact_validation.py apps/api/mo_api/tests/unit/test_research_quality_gate.py -q
git add -- apps/api/mo_api/services/artifact_validation.py apps/api/mo_api/services/research_quality.py apps/api/mo_api/tests/unit/test_artifact_validation.py apps/api/mo_api/tests/unit/test_research_quality_gate.py
git commit -m "feat: enforce research quality gates"
```

---

## Task 5: Pure renderer and legacy compatibility mapper

**Files:**
- Create: `apps/api/mo_api/services/report_v3_renderer.py`
- Create: `apps/api/mo_api/services/report_v3_compatibility.py`
- Modify: `apps/api/mo_api/models/report.py`
- Test: `apps/api/mo_api/tests/unit/test_report_v3_renderer.py`

- [ ] **Step 1: Write failing purity/projection tests**

```python
def test_renderer_does_not_mutate_artifacts(artifact_set):
    before = {k: v.model_dump(mode="json") for k, v in artifact_set.items()}
    rendered = ReportNarrativeRenderer().render(
        task_id="t1",
        template="method_selection",
        artifacts=artifact_set,
        output_language="zh",
    )
    assert len(rendered.sections) == 8
    assert before == {k: v.model_dump(mode="json") for k, v in artifact_set.items()}


def test_legacy_projection_keeps_claim_labels(snapshot, evaluation):
    report = ReportV3CompatibilityMapper().to_legacy(snapshot, evaluation)
    assert report.id == snapshot.id
    assert report.report_version == "v3"
    assert {c.label for s in report.sections for c in s.claims}
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_report_v3_renderer.py -q
```

- [ ] **Step 3: Implement eight canonical sections and ownership mapping**

```python
SECTION_ARTIFACT_OWNER = {
    "conclusion": ArtifactType.DECISION_MEMO,
    "problem_framing": ArtifactType.RESEARCH_BRIEF,
    "research_landscape": ArtifactType.RESEARCH_LANDSCAPE,
    "method_comparison": ArtifactType.METHOD_ASSESSMENT,
    "gaps_and_contradictions": ArtifactType.EVIDENCE_MAP,
    "experiment_plan": ArtifactType.EXPERIMENT_PLAN,
    "decision_path": ArtifactType.DECISION_MEMO,
    "limitations_and_references": ArtifactType.EVIDENCE_MAP,
}
```

Render labels, evidence references, contradictions, gaps, limitations, and falsification criteria as sanitized Markdown text. Mapper reads only snapshot/evaluation and never writes legacy rows.

- [ ] **Step 4: Verify GREEN and commit**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_report_v3_renderer.py -q
git add -- apps/api/mo_api/services/report_v3_renderer.py apps/api/mo_api/services/report_v3_compatibility.py apps/api/mo_api/models/report.py apps/api/mo_api/tests/unit/test_report_v3_renderer.py
git commit -m "feat: render report v3 snapshots"
```

---

## Task 6: Transactional orchestration and durable workflow node

**Files:**
- Create: `apps/api/mo_api/services/report_v3_orchestration.py`
- Modify: `apps/api/mo_api/services/report_service.py`
- Modify: `apps/api/mo_api/workflows/nodes/report_writer.py`
- Modify: `apps/api/mo_api/workflows/state.py`
- Test: `apps/api/mo_api/tests/unit/test_report_v3_orchestration.py`
- Test: `apps/api/mo_api/tests/integration/test_report_v3_workflow.py`

- [ ] **Step 1: Write failing atomicity/resume tests**

```python
@pytest.mark.asyncio
async def test_workflow_persists_one_complete_version_set(engine):
    snapshot = await _generate_workflow(engine, "t1")
    with Session(engine) as session:
        artifacts = ResearchArtifactRepository(session).list_latest_set("t1")
        assert set(artifacts) == set(ArtifactType)
        assert {a.version for a in artifacts.values()} == {1}
        assert ReportSnapshotRepository(session).get_latest("t1").id == snapshot.id


@pytest.mark.asyncio
async def test_resume_reuses_completed_operation(engine, gateway):
    first = await _generate_workflow(engine, "t1", gateway)
    second = await _generate_workflow(engine, "t1", gateway)
    assert second.id == first.id
    assert _artifact_counts(engine, "t1") == {kind: 1 for kind in ArtifactType}
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_report_v3_orchestration.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py -q
```

- [ ] **Step 3: Implement operation-first, single-transaction generation**

```python
operation_key = (
    f"{task_id}:workflow:v3:plan:{context.plan_version}:"
    f"{context.source_fingerprint()}"
)
```

Claim before model calls. Build/validate/render/evaluate in memory. Flush six artifacts, snapshot, evaluation, and completed operation, then commit once. On failure rollback and mark the operation `needs_review` in a new short transaction. Reuse completed results; reject ambiguous attempts before awaiting the gateway.

- [ ] **Step 4: Connect `report_writer`**

```python
snapshot = await ResearchReportOrchestrationService(session).generate_for_workflow(task_id)
return {"report_id": snapshot.id, "report_snapshot_id": snapshot.id}
```

Keep report existence gate and exception propagation. `ReportService.generate_for_workflow()` temporarily delegates and projects to `Report`.

- [ ] **Step 5: Verify GREEN and commit**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_report_v3_orchestration.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py -q
git add -- apps/api/mo_api/services/report_v3_orchestration.py apps/api/mo_api/services/report_service.py apps/api/mo_api/workflows/nodes/report_writer.py apps/api/mo_api/workflows/state.py apps/api/mo_api/tests/unit/test_report_v3_orchestration.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py
git commit -m "feat: orchestrate durable report v3 generation"
```

---

## Task 7: Side-effect-free read APIs and structured version comparison

**Files:**
- Create: `apps/api/mo_api/routers/artifacts.py`
- Modify: `apps/api/mo_api/routers/report.py`
- Modify: `apps/api/mo_api/main.py`
- Test: `apps/api/mo_api/tests/integration/test_research_artifacts_api.py`

- [ ] **Step 1: Write failing API tests**

```python
@pytest.mark.asyncio
async def test_artifact_gets_do_not_write(client, seeded_v3_task, engine):
    before = _v3_counts(engine, seeded_v3_task)
    assert (await client.get(f"/api/tasks/{seeded_v3_task}/artifacts")).status_code == 200
    assert (await client.get(
        f"/api/tasks/{seeded_v3_task}/artifacts/research_brief?version=1"
    )).status_code == 200
    assert before == _v3_counts(engine, seeded_v3_task)


@pytest.mark.asyncio
async def test_compare_returns_structured_paths(client, task_with_two_briefs):
    response = await client.get(
        f"/api/tasks/{task_with_two_briefs}/artifacts/research_brief/compare"
        "?from_version=1&to_version=2"
    )
    assert response.status_code == 200
    assert response.json()["differences"][0]["path"].startswith("payload.")
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_research_artifacts_api.py -q
```

- [ ] **Step 3: Implement typed read routes**

```text
GET /api/tasks/{task_id}/artifacts
GET /api/tasks/{task_id}/artifacts/{artifact_type}?version=N
GET /api/tasks/{task_id}/artifacts/{artifact_type}/versions
GET /api/tasks/{task_id}/artifacts/{artifact_type}/compare?from_version=N&to_version=M
GET /api/tasks/{task_id}/report/versions
GET /api/tasks/{task_id}/report/versions/{version}
GET /api/tasks/{task_id}/report/quality
```

Recursive comparison emits `path`, `added|removed|changed`, `before`, and `after`. Reads never backfill or evaluate.

- [ ] **Step 4: Verify GREEN and commit**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_research_artifacts_api.py -q
git add -- apps/api/mo_api/routers/artifacts.py apps/api/mo_api/routers/report.py apps/api/mo_api/main.py apps/api/mo_api/tests/integration/test_research_artifacts_api.py
git commit -m "feat: expose research artifact versions"
```

---

## Task 8: Targeted regeneration, feedback, compatibility, and confirmation

**Files:**
- Create: `apps/api/mo_api/services/report_v3_regeneration.py`
- Modify: `apps/api/mo_api/services/report_service.py`
- Modify: `apps/api/mo_api/routers/artifacts.py`
- Modify: `apps/api/mo_api/routers/report.py`
- Test: `apps/api/mo_api/tests/integration/test_report_v3_regeneration.py`
- Modify: `apps/api/mo_api/tests/integration/test_report_generation.py`

- [ ] **Step 1: Write failing targeted version tests**

```python
@pytest.mark.asyncio
async def test_targeted_regeneration_only_versions_target(client, seeded_v3_task):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/artifacts/method_assessment/regenerate",
        json={
            "base_version": before["method_assessment"],
            "feedback": "Separate evidence from maturity.",
            "idempotency_key": "method-regen-0001",
        },
    )
    assert response.status_code == 200
    after = await _artifact_versions(client, seeded_v3_task)
    assert after["method_assessment"] == before["method_assessment"] + 1
    assert all(
        after[key] == value
        for key, value in before.items()
        if key != "method_assessment"
    )


@pytest.mark.asyncio
async def test_blocked_snapshot_cannot_confirm(client, blocked_v3_task):
    response = await client.post(f"/api/tasks/{blocked_v3_task}/confirm-report", json={})
    assert response.status_code == 409
    assert response.json()["error"] == "QUALITY_GATE_BLOCKED"
```

- [ ] **Step 2: Verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_report_v3_regeneration.py apps/api/mo_api/tests/integration/test_report_generation.py -q
```

- [ ] **Step 3: Implement feedback-first targeted regeneration**

Persist feedback and claim idempotency before enhancement. Verify latest equals base version. Rebuild one target artifact, then create one snapshot/evaluation. Section regeneration uses `SECTION_ARTIFACT_OWNER`. Root question/scope/source changes return `FULL_REGENERATION_REQUIRED` instead of cascading.

- [ ] **Step 4: Implement compatibility and confirmation gate**

`GET /report` projects latest V3 and falls back to legacy only when no snapshot exists. Export uses snapshot Markdown. Full regenerate versions all six artifacts. Confirm reloads exact referenced artifacts and reruns deterministic gates before `REVIEW_REQUIRED -> DONE`.

Map stable errors: `ARTIFACT_NOT_FOUND`, `REPORT_SNAPSHOT_NOT_FOUND`,
`VERSION_CONFLICT`, `IDEMPOTENCY_CONFLICT`, `FULL_REGENERATION_REQUIRED`,
`QUALITY_GATE_BLOCKED`, `REPORT_NOT_READY`, and `GENERATION_NEEDS_REVIEW`.

- [ ] **Step 5: Verify GREEN and commit**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_report_v3_regeneration.py apps/api/mo_api/tests/integration/test_report_generation.py -q
git add -- apps/api/mo_api/services/report_v3_regeneration.py apps/api/mo_api/services/report_service.py apps/api/mo_api/routers/artifacts.py apps/api/mo_api/routers/report.py apps/api/mo_api/tests/integration/test_report_v3_regeneration.py apps/api/mo_api/tests/integration/test_report_generation.py
git commit -m "feat: add targeted report regeneration"
```

---

## Task 9: Twenty-four offline fixtures and approved live-model lane

**Files:**
- Create: `apps/api/mo_api/tests/fixtures/research_quality/` (24 JSON files)
- Create: `apps/api/mo_api/tests/unit/test_research_quality_regression.py`
- Create: `apps/api/mo_api/tests/integration/test_report_v3_live_model.py`
- Modify: `apps/api/mo_api/tests/conftest.py`
- Modify: `pytest.ini`

The regression test module defines `QualityRegressionCase` with `case_id`, one
of the four template literals, typed context input, expected blocker codes,
expected claim/evidence links, and six minimum dimension scores. Its
`build_fixture_artifacts()` helper validates fixture context into the same
artifact models used by production before calling the quality gate.

- [ ] **Step 1: Add parametrized offline regression test**

```python
@pytest.mark.parametrize("case_path", sorted(FIXTURE_DIR.glob("*.json")))
def test_quality_regression_case(case_path):
    case = QualityRegressionCase.model_validate_json(
        case_path.read_text(encoding="utf-8")
    )
    artifacts, evidence = build_fixture_artifacts(case)
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id=case.case_id,
        snapshot_id=f"snapshot-{case.case_id}",
        artifacts=artifacts,
        evidence_items=evidence,
    )
    assert set(result.blocking_issue_codes) == set(case.expected_blocking_issue_codes)
    for dimension, minimum in case.minimum_dimension_scores.items():
        assert result.score_for(dimension) >= minimum
```

- [ ] **Step 2: Create the exact 4 x 6 fixture matrix**

Templates: `research_landscape`, `reproduction_review`, `method_selection`,
`experiment_planning`. Conditions: sufficient evidence, missing evidence,
conflicting sources, unclear repo/paper version, reproduction without run log,
and no feasible baseline. Each JSON stores typed context, evidence, expected
claim links, blocker codes, and six minimum scores.

- [ ] **Step 3: Verify 24 offline cases GREEN**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_research_quality_regression.py -q
```

Expected: `24 passed`.

- [ ] **Step 4: Register and isolate live tests**

```ini
markers =
    live_model: approved ModelGateway calls; requires MO_RUN_LIVE_MODEL_TESTS=1
```

```python
pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_LIVE_MODEL_TESTS") != "1",
        reason="set MO_RUN_LIVE_MODEL_TESTS=1 for approved live tests",
    ),
]
```

When the marker is present, the autouse fixture skips only fake-gateway monkeypatches; temporary SQLite and all non-model isolation remain.

- [ ] **Step 5: Add bounded live assertions**

Call one structured artifact enhancement and one full V3 report through configured ModelGateway. Assert schemas, evidence associations, snapshot persistence, profile ID provenance, and evaluator version; never assert exact prose or print raw profiles/keys/base URLs.

- [ ] **Step 6: Verify default skip and approved live lane**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_research_quality_regression.py apps/api/mo_api/tests/integration/test_report_v3_live_model.py -q
$env:MO_RUN_LIVE_MODEL_TESTS='1'
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_report_v3_live_model.py -m live_model -q
```

Default run: 24 passes and live skipped. Approved live run: structured enhancement and full report pass, or reports an actionable configuration error without exposing values.

- [ ] **Step 7: Commit Task 9**

```powershell
git add -- pytest.ini apps/api/mo_api/tests/conftest.py apps/api/mo_api/tests/fixtures/research_quality apps/api/mo_api/tests/unit/test_research_quality_regression.py apps/api/mo_api/tests/integration/test_report_v3_live_model.py
git commit -m "test: add report v3 quality regressions"
```

---

## Task 10: Documentation, full regression, and completion audit

**Files:**
- Modify: `docs/context/MO_Backend.md`
- Modify: `docs/context/MO_Backend_Testing.md`
- Modify: `docs/context/MO_DevPlan.md`
- Modify `.env.example`/`README.md` only if configuration/setup actually changes.

- [ ] **Step 1: Document implemented contracts**

Document V3 models/tables/services, routes, errors, critical gates, regeneration,
legacy fallback, default offline tests, and approved live marker. Keep M16 UI
explicitly pending.

- [ ] **Step 2: Run focused M14 verification**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_research_artifact_models.py apps/api/mo_api/tests/unit/test_research_artifact_repository.py apps/api/mo_api/tests/unit/test_report_v3_repository.py apps/api/mo_api/tests/unit/test_artifact_builders.py apps/api/mo_api/tests/unit/test_artifact_validation.py apps/api/mo_api/tests/unit/test_research_quality_gate.py apps/api/mo_api/tests/unit/test_report_v3_renderer.py apps/api/mo_api/tests/unit/test_report_v3_orchestration.py apps/api/mo_api/tests/unit/test_research_quality_regression.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py apps/api/mo_api/tests/integration/test_research_artifacts_api.py apps/api/mo_api/tests/integration/test_report_v3_regeneration.py apps/api/mo_api/tests/integration/test_report_generation.py apps/api/mo_api/tests/unit/test_task_delete.py -q
```

- [ ] **Step 3: Run complete backend and live verification**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q
$env:MO_RUN_LIVE_MODEL_TESTS='1'
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_report_v3_live_model.py -m live_model -q
```

Use at least a 300-second timeout. Do not claim live success if configuration is missing.

- [ ] **Step 4: Run static checks**

```powershell
rg -n "TBD|TODO|F1\b|F2\b|api[_-]?key\s*=" apps/api/mo_api docs/context
git diff --check
git status --short
```

- [ ] **Step 5: Audit every acceptance criterion**

Produce an evidence table for F-018 (six typed versions/provenance/evidence),
F-019 (resumable node, read-only GET, snapshots/feedback/regeneration), F-020
(deterministic-first gate, six dimensions, evaluator version, 24 fixtures),
R-003, and R-004. Cite exact files and passing tests; missing evidence means the
milestone remains incomplete.

- [ ] **Step 6: Update DevPlan status and commit docs**

Record exact offline/live counts and deviations, then:

```powershell
git add -- docs/context/MO_Backend.md docs/context/MO_Backend_Testing.md docs/context/MO_DevPlan.md
git commit -m "docs: complete M14 report v3 milestone"
```

## Plan Self-Review

- All approved design requirements map to a task.
- Six artifact types and six F-020 dimensions use consistent names.
- Full, targeted artifact, and targeted section generation have explicit tests.
- Critical gates are rechecked at confirmation.
- Legacy reads are one-way and cannot mutate V3 state.
- The 24-case matrix is four templates by six conditions.
- Offline tests remain deterministic; approved live calls are bounded and explicit.
- M15 and M16 remain out of scope.
- Every task has RED, implementation, GREEN, and scoped commit steps.
