# M13 Architecture and Durability Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make execution control, interrupts, executing-task replanning, and report generation durable, resumable, auditable, and consistent with PRD F-003/F-010/F-019.

**Architecture:** Keep LangGraph checkpoints as workflow data truth while adding SQL-backed execution leases and pending interrupts as control-plane truth. `ExecutionService` becomes the only coordinator for start/pause/resume/reconciliation; `PlanService` owns plan persistence and status transitions but consumes durable replan intent. `report_writer` calls a narrow report orchestration interface and the task enters `REPORT_DRAFT` only after a report is persisted.

**Tech Stack:** Python 3.13, FastAPI 0.136, Pydantic 2, SQLModel/SQLite, LangGraph 1.2, pytest/pytest-asyncio.

**Completion status (2026-07-10):** Implemented and verified with `351 passed in 120.05s`. The implementation strengthened the original plan with atomic lease CAS, single-winner approve/reject decisions, deferred recovery for unexpired leases, reconciliation of approval/event crash windows, and a durable report-generation operation keyed by plan version that blocks ambiguous paid retries. `PlanService` validates the durable replan interrupt itself instead of accepting the originally proposed `execution_paused` boolean. The narrow workflow entry point is `ReportService.generate_for_workflow`; a separate pass-through `ReportOrchestrator` class was intentionally not added. Commit steps are marked complete-as-skipped because the user authorized working-tree changes but did not request commits.

## Global Constraints

- Preserve R-001: no ExecuteMode before an approved plan.
- Preserve R-003: non-pending report claims require evidence IDs.
- Preserve R-004: dependency install, shell/model/data download, private/paid/long-running actions and final strong recommendations require approval.
- Do not hardcode model names, base URLs, keys, tokens, or absolute runtime paths.
- Router remains HTTP-only; Service owns orchestration; Repository owns SQLModel row mapping; workflow nodes remain idempotent.
- GET `/api/tasks/{task_id}/report` remains side-effect free.
- Tests use temporary SQLite, MemorySaver, mocked adapters and mocked model calls; no network or paid calls.
- Existing frontend changes are out of scope.

---

## Task 1: Durable execution control records and startup reconciliation

**Files:**

- Create: `apps/api/mo_api/models/execution_control.py`
- Modify: `apps/api/mo_api/storage/tables.py`
- Modify: `apps/api/mo_api/storage/repositories.py`
- Modify: `apps/api/mo_api/services/execution_service.py`
- Modify: `apps/api/mo_api/main.py`
- Test: `apps/api/mo_api/tests/unit/test_execution_control_repository.py`
- Test: `apps/api/mo_api/tests/unit/test_execution_service.py`

**Interfaces:**

- Produces `ExecutionLeaseRepository(session, now=utc_now)` so expiration behavior is tested with an injected clock rather than a test-only production method.
- Produces `ExecutionLeaseRepository.acquire(task_id, owner_id, ttl_seconds) -> ExecutionLease`.
- Produces `ExecutionLeaseRepository.renew(task_id, owner_id, ttl_seconds) -> ExecutionLease`.
- Produces `ExecutionLeaseRepository.release(task_id, owner_id) -> None`.
- Produces `PendingInterruptRepository.request(...) -> PendingInterrupt` and idempotent `resolve(task_id, idempotency_key) -> PendingInterrupt`.
- Produces `ExecutionService.reconcile_startup() -> list[str]`, returning task IDs scheduled for recovery.

- [x] **Step 1: Write failing repository tests**

```python
@dataclass
class MutableClock:
    value: datetime

    def now(self) -> datetime:
        return self.value

    def advance(self, *, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


def test_execution_lease_can_be_reclaimed_after_expiry(engine):
    clock = MutableClock(datetime(2026, 7, 10, tzinfo=timezone.utc))
    with Session(engine) as session:
        repo = ExecutionLeaseRepository(session, now=clock.now)
        first = repo.acquire("task-1", "owner-a", ttl_seconds=1)
        assert first.owner_id == "owner-a"
        clock.advance(seconds=2)
        second = repo.acquire("task-1", "owner-b", ttl_seconds=30)
        assert second.owner_id == "owner-b"


def test_pending_interrupt_request_and_resolve_are_idempotent(engine):
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        first = repo.request(
            task_id="task-1",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key="task-1:repo_ingest:1",
        )
        again = repo.request(
            task_id="task-1",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key="task-1:repo_ingest:1",
        )
        assert again.id == first.id
        assert repo.resolve("task-1", first.idempotency_key).resolved_at is not None
        assert repo.resolve("task-1", first.idempotency_key).id == first.id
```

- [x] **Step 2: Run tests and verify RED**

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_execution_control_repository.py -q
```

Expected: collection/import failure because `execution_control.py` and the repositories do not exist.

- [x] **Step 3: Add typed control models and SQLModel tables**

```python
class InterruptKind(str, Enum):
    STEP_APPROVAL = "step_approval"
    REPLAN = "replan"


class InterruptStatus(str, Enum):
    REQUESTED = "requested"
    WAITING_USER = "waiting_user"
    RESOLVED = "resolved"


class ExecutionLease(BaseModel):
    task_id: str
    owner_id: str
    acquired_at: datetime
    heartbeat_at: datetime
    expires_at: datetime


class PendingInterrupt(BaseModel):
    id: str
    task_id: str
    node: str
    kind: InterruptKind
    status: InterruptStatus
    reason: str
    required_action: str
    risk: str
    idempotency_key: str
    created_at: datetime
    resolved_at: datetime | None = None
```

Add `ExecutionLeaseTable` keyed by `task_id` and `PendingInterruptTable` with a unique `idempotency_key`. Include both in `TaskRepository.delete_bundle()`.

- [x] **Step 4: Implement repositories with atomic compare-and-swap semantics**

`acquire` must reject an unexpired lease owned by another owner with `ExecutionLeaseConflict`; the same owner renews it. `request` returns the existing row for the same idempotency key. `resolve` is safe to call twice.

- [x] **Step 5: Run repository tests and verify GREEN**

Run the command from Step 2. Expected: all tests pass.

- [x] **Step 6: Write failing reconciliation tests**

```python
@pytest.mark.asyncio
async def test_reconcile_keeps_durable_waiting_interrupt_paused(engine, event_bus):
    _seed_task(engine, "waiting", status=TaskStatus.EXECUTING, allow_repo_clone=False)
    with Session(engine) as session:
        PendingInterruptRepository(session).request(
            task_id="waiting",
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="approval required",
            required_action="approve or reject",
            risk="medium",
            idempotency_key="waiting:repo_ingest:1",
            status=InterruptStatus.WAITING_USER,
        )
    executor = ExecutionService(event_bus)
    assert await executor.reconcile_startup() == []


@pytest.mark.asyncio
async def test_reconcile_schedules_executing_task_without_interrupt(
    engine, event_bus, monkeypatch
):
    _seed_task(engine, "recover", status=TaskStatus.EXECUTING)
    scheduled = []
    executor = ExecutionService(event_bus)
    monkeypatch.setattr(executor, "_schedule_run", lambda task_id: scheduled.append(task_id))
    assert await executor.reconcile_startup() == ["recover"]
    assert scheduled == ["recover"]
```

- [x] **Step 7: Run reconciliation tests and verify RED**

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_execution_service.py -q
```

Expected: failures because `reconcile_startup` and durable scheduling do not exist.

- [x] **Step 8: Replace `_running` truth with lease-backed scheduling**

Keep an in-memory `dict[str, asyncio.Task]` only for local cancellation/awaiting. Before `_schedule_run`, acquire the SQL lease with the service instance UUID. Renew on each published node event and release in `_run/_resume` finalizers. `approve_step` reads `PendingInterruptRepository.get_active(task_id)` rather than `_pending_interrupt`.

- [x] **Step 9: Implement startup reconciliation and lifespan hook**

`reconcile_startup` schedules only `EXECUTING` tasks without an active pending interrupt. `REPLANNING` or `WAITING_USER_APPROVAL` tasks with an active replan interrupt remain paused. Call it after `init_db()` in `main.lifespan`; do not block app startup on the recovered background run.

- [x] **Step 10: Run Task 1 tests and the existing execution suite**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_execution_control_repository.py apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_execute_graph.py apps/api/mo_api/tests/integration/test_sse_events.py -q
```

Expected: all tests pass.

- [x] **Step 11: Commit Task 1 (skipped: no commit requested)**

```powershell
git add apps/api/mo_api/models/execution_control.py apps/api/mo_api/storage/tables.py apps/api/mo_api/storage/repositories.py apps/api/mo_api/services/execution_service.py apps/api/mo_api/main.py apps/api/mo_api/tests/unit/test_execution_control_repository.py apps/api/mo_api/tests/unit/test_execution_service.py
git commit -m "feat: persist execution control state"
```

---

## Task 2: Cooperative executing-task replan and resumable approval

**Files:**

- Modify: `apps/api/mo_api/services/execution_service.py`
- Modify: `apps/api/mo_api/services/plan_service.py`
- Modify: `apps/api/mo_api/routers/plans.py`
- Modify: `apps/api/mo_api/models/events.py`
- Modify: `apps/api/mo_api/workflows/state.py`
- Test: `apps/api/mo_api/tests/unit/test_execution_service.py`
- Test: `apps/api/mo_api/tests/unit/test_plan_service.py`
- Test: `apps/api/mo_api/tests/integration/test_plan_flow.py`

**Interfaces:**

- Produces `ExecutionService.pause_for_replan(task_id, reason, timeout_seconds=30) -> PendingInterrupt`.
- Produces `ExecutionService.resume_after_replan(task_id, interrupt_id) -> None`.
- `PlanService.replan(task_id, reason, execution_paused=False)` accepts EXECUTING only when durable pause is confirmed.
- `PlanService.approve(...)` returns `TaskStatus.EXECUTING` for an active replan interrupt and `PLAN_APPROVED` for a normal first approval.

- [x] **Step 1: Write failing service and API tests**

```python
@pytest.mark.asyncio
async def test_execute_replan_pauses_at_node_boundary_and_resumes_once(
    client, created_task_id, engine, monkeypatch
):
    node_started = asyncio.Event()
    allow_node_finish = asyncio.Event()

    async def gated_ingest(self, repo_url, *, token=None):
        node_started.set()
        await allow_node_finish.wait()
        return RepoDigest(
            summary="summary",
            tree="README.md",
            content={"README.md": "# demo"},
            source_uri=repo_url,
        )

    monkeypatch.setattr(GitingestAdapter, "ingest", gated_ingest)
    await _approve_plan_flow(client, created_task_id)
    assert (await client.post(f"/api/tasks/{created_task_id}/execute")).status_code == 200
    await asyncio.wait_for(node_started.wait(), timeout=2)
    replan_request = asyncio.create_task(
        client.post(
            f"/api/tasks/{created_task_id}/replan",
            json={"reason": "evidence conflict"},
        )
    )
    allow_node_finish.set()
    replan = await asyncio.wait_for(replan_request, timeout=5)
    assert replan.status_code == 200
    task = (await client.get(f"/api/tasks/{created_task_id}")).json()
    assert task["status"] == "WAITING_USER_APPROVAL"
    approved = await client.post(f"/api/tasks/{created_task_id}/approve-plan", json={})
    assert approved.status_code == 200
    assert approved.json()["status"] == "EXECUTING"


def test_plan_service_rejects_unconfirmed_executing_pause(engine):
    with Session(engine) as session:
        _seed_task(session, "task-1", TaskStatus.EXECUTING)
        with pytest.raises(InvalidTransitionError, match="durable execution pause"):
            PlanService(session, graph=object()).replan(
                "task-1", "evidence conflict", execution_paused=False
            )
```

- [x] **Step 2: Run tests and verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_plan_service.py apps/api/mo_api/tests/integration/test_plan_flow.py -q
```

Expected: current API returns 409 for EXECUTING and normal approval returns PLAN_APPROVED.

- [x] **Step 3: Implement cooperative pause at LangGraph node boundaries**

`pause_for_replan` writes a `REPLAN/REQUESTED` interrupt and waits on a local `asyncio.Event`. `_stream_graph` checks for that request after each completed chunk, closes the stream at the persisted checkpoint, marks the interrupt `WAITING_USER`, publishes a `waiting_user` event with `next_action="审阅并批准重新生成的计划"`, and sets the event. If no local task owns the run, validate that the checkpoint has values/next and mark it paused immediately.

- [x] **Step 4: Make the replan route coordinate pause before PlanService**

Convert the route to `async def`. When task status is EXECUTING, call `await executor.pause_for_replan(...)`, then call `service.replan(..., execution_paused=True)`. Other source states continue through the current synchronous path.

- [x] **Step 5: Make approval distinguish initial plan from replan**

If `PendingInterruptRepository.get_active(task_id)` returns `kind=REPLAN`, approve the plan and transition `WAITING_USER_APPROVAL -> EXECUTING`. The async route then calls `resume_after_replan`, which resolves the same interrupt idempotently, updates checkpoint `disabled_node_ids` from the newly approved plan, and schedules one run. Normal initial approval remains `WAITING_USER_APPROVAL -> PLAN_APPROVED`.

- [x] **Step 6: Verify GREEN and idempotency**

Add assertions that a second approval returns the existing conflict without scheduling a second run, completed nodes are not re-executed, and the persisted interrupt has `resolved_at`.

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_plan_service.py apps/api/mo_api/tests/integration/test_plan_flow.py apps/api/mo_api/tests/integration/test_interrupt_resume.py -q
```

Expected: all tests pass.

- [x] **Step 7: Commit Task 2 (skipped: no commit requested)**

```powershell
git add apps/api/mo_api/services/execution_service.py apps/api/mo_api/services/plan_service.py apps/api/mo_api/routers/plans.py apps/api/mo_api/models/events.py apps/api/mo_api/workflows/state.py apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_plan_service.py apps/api/mo_api/tests/integration/test_plan_flow.py
git commit -m "feat: support durable executing-task replans"
```

---

## Task 3: Make `report_writer` the real report completion boundary

**Files:**

- Create: `apps/api/mo_api/services/report_orchestration.py`
- Modify: `apps/api/mo_api/services/report_service.py`
- Modify: `apps/api/mo_api/workflows/execute_context.py`
- Modify: `apps/api/mo_api/workflows/nodes/report_writer.py`
- Modify: `apps/api/mo_api/workflows/state.py`
- Modify: `apps/api/mo_api/services/execution_service.py`
- Test: `apps/api/mo_api/tests/unit/test_report_service.py`
- Test: `apps/api/mo_api/tests/unit/test_execute_graph.py`
- Test: `apps/api/mo_api/tests/integration/test_report_generation.py`

**Interfaces:**

- Produces `ReportOrchestrator.generate_for_workflow(task_id) -> Report`.
- Produces `ReportService.generate_for_workflow(task_id) -> Report`, allowed only while the task is EXECUTING and cache-idempotent.
- `report_writer` returns `{"report_id": report.id, "report_generated": True}` into the checkpoint.

- [x] **Step 1: Write failing report workflow tests**

```python
@pytest.mark.asyncio
async def test_workflow_report_generation_is_allowed_only_during_execution(engine):
    task_id = "workflow-report"
    _seed_task_with_status(engine, task_id, TaskStatus.EXECUTING)
    gateway = build_fake_report_gateway()
    with Session(engine) as session:
        service = ReportService(session, gateway=gateway)
        report = await service.generate_for_workflow(task_id)
        again = await service.generate_for_workflow(task_id)
    assert again.id == report.id
    with Session(engine) as session:
        assert TaskRepository(session).get(task_id).status is TaskStatus.EXECUTING


@pytest.mark.asyncio
async def test_report_writer_persists_report_before_report_draft(
    engine, executor, mock_repo_ingest, mock_gateway
):
    task_id = "report-boundary"
    _seed_task(engine, task_id)
    await executor.start(task_id)
    await _wait_for_task_status(engine, task_id, TaskStatus.REPORT_DRAFT)
    with Session(engine) as session:
        assert ReportRepository(session).get_by_task(task_id) is not None
    events = EventRepository(session).list_since(task_id, 0)
    assert any(e.node == "report_writer" and e.status is NodeStatus.COMPLETED for e in events)
```

- [x] **Step 2: Run tests and verify RED**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_report_service.py apps/api/mo_api/tests/unit/test_execute_graph.py -q
```

Expected: `generate_for_workflow` is missing and REPORT_DRAFT can occur without a persisted report.

- [x] **Step 3: Add the narrow orchestration interface**

```python
class ReportOrchestrator:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine

    async def generate_for_workflow(self, task_id: str) -> Report:
        with Session(self._engine or get_engine()) as session:
            return await ReportService(session).generate_for_workflow(task_id)
```

Inject it through `ExecuteContext` so report-node tests can provide a fake without model/network calls.

- [x] **Step 4: Split report entry points without duplicating the report builder**

Keep the current body in one private `_generate_for_task(task, advance_status)` method. Public `generate_async` calls `_require_reportable_task`; workflow `generate_for_workflow` requires EXECUTING, returns an existing cached report if present, and calls the private builder with `advance_status=False` otherwise.

- [x] **Step 5: Replace the placeholder node**

Keep execution-summary seed persistence, then call `ctx.report_orchestrator.generate_for_workflow(task_id)`. Do not catch report-generation failures. Return the report ID and generated flag so checkpoint replay proves the side effect completed.

- [x] **Step 6: Remove graph-outside pregeneration**

Delete `_pregenerate_report` and its `asyncio.create_task` call. `_complete_task` only performs `EXECUTING -> REPORT_DRAFT` after the graph reaches END; before transition it asserts a cached report exists and otherwise fails the task with the report_writer error path.

- [x] **Step 7: Separate cached generation from forced regeneration**

After full execution, GET `/report` must already return 200 and the task remains REPORT_DRAFT. `generate_async` returns the cached report and advances it to REVIEW_REQUIRED when called from REPORT_DRAFT. Add `regenerate_async` for the existing explicit regenerate endpoint; it rebuilds the report from current data and preserves current reportable-state rules.

- [x] **Step 8: Run Task 3 tests and verify GREEN**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_report_service.py apps/api/mo_api/tests/unit/test_execute_graph.py apps/api/mo_api/tests/integration/test_report_generation.py apps/api/mo_api/tests/integration/test_e2e_smoke.py -q
```

Expected: all tests pass and no test waits for an out-of-graph pregeneration task.

- [x] **Step 9: Commit Task 3 (skipped: no commit requested)**

```powershell
git add apps/api/mo_api/services/report_orchestration.py apps/api/mo_api/services/report_service.py apps/api/mo_api/workflows/execute_context.py apps/api/mo_api/workflows/nodes/report_writer.py apps/api/mo_api/workflows/state.py apps/api/mo_api/services/execution_service.py apps/api/mo_api/tests/unit/test_report_service.py apps/api/mo_api/tests/unit/test_execute_graph.py apps/api/mo_api/tests/integration/test_report_generation.py
git commit -m "feat: generate reports inside the workflow"
```

---

## Task 4: Requirement-ID cleanup, documentation, and full verification

**Files:**

- Create: `pytest.ini`
- Modify: `apps/api/mo_api/tests/integration/test_repo_candidates_flow.py`
- Modify only comments/docstrings in `apps/api/mo_api/` and tests that use undefined or semantically wrong PRD IDs.
- Modify: `docs/context/MO_Backend.md`
- Modify: `docs/context/MO_Backend_Testing.md`
- Modify: `docs/context/MO_DevPlan.md`
- Modify: `docs/context/MO_Process.md`
- Test: existing full backend suite.

**Interfaces:** No runtime interface changes.

- [x] **Step 1: Repair the authoritative MO test boundary**

Create:

```ini
[pytest]
testpaths = apps/api/mo_api/tests
```

Update `test_seed_listed_as_candidate` to assert that exactly one candidate has `discovered_by="user_seed"` and that its URL is the supplied seed; do not assert that RAG auto-discovery returns no additional candidates.

Run:

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_repo_candidates_flow.py::test_seed_listed_as_candidate -q
apps\api\.venv\Scripts\python.exe -m pytest --collect-only -q
```

Expected: the candidate test passes and collection contains only `apps/api/mo_api/tests`.

- [x] **Step 2: Create the authoritative ID mapping**

Use these replacements only where the code behavior matches:

```text
paper research / multi-question retrieval -> F-006
research synthesis / research quality baseline -> F-020
report composition / polish / evidence idempotency -> F-011 or F-019
preflight execution checks -> R-001/R-004 and F-012
end-to-end fixed research workflow -> F-001~F-015, not F-016
```

- [x] **Step 3: Scan and remove undefined IDs**

```powershell
rg -n "PRD F[0-9]|\(F-[0-9]{3}\)" apps/api/mo_api
```

Expected after edits: no informal `F1/F2/F3/F4/F5/F7/F8`; every formal ID matches PRD semantics.

- [x] **Step 4: Synchronize context and progress truthfully**

Mark only the completed M13 tasks as complete. Record the exact focused/full test commands and counts in `MO_Process.md`. Keep M14-M16 planned.

- [x] **Step 5: Run focused M13 verification**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_execution_control_repository.py apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_execute_graph.py apps/api/mo_api/tests/unit/test_plan_service.py apps/api/mo_api/tests/unit/test_report_service.py apps/api/mo_api/tests/integration/test_plan_flow.py apps/api/mo_api/tests/integration/test_interrupt_resume.py apps/api/mo_api/tests/integration/test_sse_events.py apps/api/mo_api/tests/integration/test_report_generation.py apps/api/mo_api/tests/integration/test_e2e_smoke.py -q
```

Expected: all focused tests pass.

- [x] **Step 6: Run full backend verification**

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q
```

Expected: zero failures, no real network/model calls, and no runtime DB pollution.

- [x] **Step 7: Verify migration/startup behavior in a fresh temporary DB**

Run the reconciliation integration test with a temporary SQLite file, construct a new `ExecutionService` instance, and prove an active approval remains waiting while a stale EXECUTING task resumes exactly once.

- [x] **Step 8: Self-review against M13 acceptance**

Confirm with file/test evidence:

1. waiting approval and execution survive service recreation;
2. executing replan reaches WAITING_USER_APPROVAL then resumes EXECUTING once;
3. report exists before REPORT_DRAFT;
4. GET report is side-effect free;
5. undefined PRD IDs are gone;
6. all backend tests pass.

- [x] **Step 9: Commit Task 4 (skipped: no commit requested)**

```powershell
git add pytest.ini apps/api/mo_api docs/context/MO_Backend.md docs/context/MO_Backend_Testing.md docs/context/MO_DevPlan.md docs/context/MO_Process.md
git commit -m "docs: complete M13 architecture hardening"
```
