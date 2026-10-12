"""Approved report budgets are durable and shared by every writer entry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, select

from mo_api.models.enums import TaskStatus
from mo_api.models.report_recovery import (
    ApprovedBudget,
    ExecuteStartRequest,
    ReportRecoveryRequest,
)
from mo_api.models.report_regeneration import RegenerationPlan, RegenerationPlanApprove
from mo_api.services.event_bus import EventBus
from mo_api.services.execution_service import ExecutionService
from mo_api.services.report_budget import (
    ReportBudgetExceeded,
    count_charged_logical_calls,
    count_charged_transports,
    persist_grant,
    reserve_transport,
)
from mo_api.services.report_context import source_fingerprint
from mo_api.services.report_generation_failure import resolve_paid_failure
from mo_api.services.report_recovery_service import ReportRecoveryError, ReportRecoveryService
from mo_api.services.report_regeneration_plan import ReportRegenerationPlanService
from mo_api.storage.tables import ReportBudgetGrantTable, ReportRecoveryRequestTable, TaskTable

NOW = datetime.now(timezone.utc)


def test_stage_budget_does_not_count_logical_metadata_or_unsent_attempts_twice(engine):
    from mo_api.services.report_budget import try_reserve

    assert try_reserve(engine, operation_key='op-count', stage_key='logical:old',
                       attempt=1, maximum=10)
    assert try_reserve(engine, operation_key='op-count', stage_key='unsent',
                       attempt=1, maximum=10, state='not_sent')
    assert try_reserve(engine, operation_key='op-count', stage_key='actual',
                       attempt=1, maximum=1)
    # A reserved/in-flight content attempt still consumes the cap.
    assert not try_reserve(engine, operation_key='op-count', stage_key='next',
                           attempt=1, maximum=1)


def test_stage_guard_honors_new_approved_grant_without_erasing_old_usage(engine):
    from mo_api.services.report_budget import try_reserve, activate_grant

    grants = [persist_grant(engine, task_id='renewed-budget', plan_version=1,
        research_fingerprint='frozen-research', interrupt_id=None,
        source_request_id=f'explicit-approval-{index}', mode='retry',
        max_logical_calls=1,max_transport_attempts=1,max_wall_seconds=30,
        acknowledge_unknown=False) for index in range(2)]
    for grant in grants:
        activate_grant(engine,grant,NOW)
    assert try_reserve(engine,operation_key='same-operation',stage_key='old-stage',
        attempt=1,maximum=1,state='response_recorded',grant_id=grants[0])
    assert try_reserve(engine,operation_key='same-operation',stage_key='new-stage',
        attempt=1,maximum=1,grant_id=grants[1])
    assert not try_reserve(engine,operation_key='same-operation',stage_key='over-stage-cap',
        attempt=1,maximum=1,grant_id=grants[1])
    # No grant keeps the original operation-wide safety guard.
    assert not try_reserve(engine,operation_key='same-operation',stage_key='unapproved-stage',
        attempt=1,maximum=1)
    reserve_transport(engine,grants[1],'new-logical','new-transport',NOW,operation_key='same-operation')
    with pytest.raises(ReportBudgetExceeded):
        reserve_transport(engine,grants[1],'extra-logical','extra-transport',NOW,operation_key='different-operation')
    with engine.connect() as connection:
        assert connection.exec_driver_sql('SELECT COUNT(*) FROM report_call_reservations WHERE stage_key = ?',
            ('old-stage',)).scalar_one() == 1


def _task(session: Session, task_id: str) -> None:
    session.add(
        TaskTable(
            id=task_id,
            goal="Choose a reproducible method",
            repo_urls=["https://github.com/owner/method-a"],
            paper_urls=[],
            output_language="en",
            template="method_selection",
            permissions={"allow_repo_clone": True},
            status=TaskStatus.EXECUTING.value,
            created_at=NOW,
        )
    )
    session.commit()


def _budget(**overrides: int) -> ApprovedBudget:
    values = {"max_logical_calls": 1, "max_transport_attempts": 1, "max_wall_seconds": 30}
    values.update(overrides)
    return ApprovedBudget(**values)


def _bind_start_intent(
    engine,
    task_id: str,
    grant_id: str,
    fingerprint: str = "manifest-writer",
) -> None:
    from mo_api.services.execution_start_intent import record_start_intent

    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=None,
            input_fingerprint=fingerprint,
            idempotency_key=f"{task_id}:initial:1",
            approved_budget_id=grant_id,
        )


def test_approval_stores_the_budget_and_does_not_start_the_clock(engine) -> None:
    task_id = "budget-approval"
    with Session(engine) as session:
        _task(session, task_id)
        service = ReportRecoveryService(session)
        interrupt_id = service.open_wait(
            task_id,
            plan_version=3,
            manifest_fingerprint="manifest-approved",
            failure_code="MODEL_OUTCOME_UNKNOWN",
            failure_data={"request_state": "unknown", "code": "MODEL_OUTCOME_UNKNOWN"},
        )
        with pytest.raises(ReportRecoveryError) as missing:
            service.decide(
                task_id,
                ReportRecoveryRequest(
                    interrupt_id=interrupt_id,
                    idempotency_key="approve-budget-1",
                    expected_plan_version=3,
                    expected_manifest_fingerprint="manifest-approved",
                    action="approve_retry",
                    approved_budget=_budget(),
                ),
            )
        assert missing.value.code == "RECOVERY_ACK_REQUIRED"
        assert session.exec(select(ReportBudgetGrantTable)).all() == []
        decision = service.decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=interrupt_id,
                idempotency_key="approve-budget-1",
                expected_plan_version=3,
                expected_manifest_fingerprint="manifest-approved",
                action="approve_retry",
                approved_budget=_budget(max_logical_calls=2, max_transport_attempts=3),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        replay = service.decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=interrupt_id,
                idempotency_key="approve-budget-1",
                expected_plan_version=3,
                expected_manifest_fingerprint="manifest-approved",
                action="approve_retry",
                approved_budget=_budget(max_logical_calls=2, max_transport_attempts=3),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        with pytest.raises(ReportRecoveryError) as conflict:
            service.decide(
                task_id,
                ReportRecoveryRequest(
                    interrupt_id=interrupt_id,
                    idempotency_key="approve-budget-1",
                    expected_plan_version=3,
                    expected_manifest_fingerprint="manifest-other",
                    action="approve_retry",
                    approved_budget=_budget(max_logical_calls=9),
                    acknowledge_possible_duplicate_charge=True,
                ),
            )
        assert conflict.value.code == "RECOVERY_CONFLICT"
        stored = session.exec(select(ReportRecoveryRequestTable)).one()
        grants = session.exec(select(ReportBudgetGrantTable)).all()
    assert replay.grant_id == decision.grant_id
    assert decision.approved_budget is not None
    assert decision.approved_budget.max_logical_calls == 2
    assert stored.decision["approved_budget"]["max_transport_attempts"] == 3
    assert stored.decision["grant_id"] == decision.grant_id
    assert stored.payload_hash
    assert len(grants) == 1
    assert grants[0].research_fingerprint == "manifest-approved"
    assert grants[0].status == "approved"
    assert grants[0].activated_at is None
    assert grants[0].deadline_at is None
    assert grants[0].acknowledge_unknown is True


@pytest.mark.asyncio
async def test_execute_activates_the_approved_grant_without_a_model_call(
    engine, monkeypatch
) -> None:
    task_id = "budget-execute"
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    with Session(engine) as session:
        _task(session, task_id)
        service = ReportRecoveryService(session)
        interrupt_id = service.open_wait(
            task_id,
            plan_version=1,
            manifest_fingerprint="manifest-execute",
            failure_code="MODEL_OUTPUT_CONTRACT_INVALID",
            failure_data={"request_state": "response_recorded", "code": "MODEL_OUTPUT_CONTRACT_INVALID"},
        )
        decision = service.decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=interrupt_id,
                idempotency_key="approve-execute-1",
                expected_plan_version=1,
                expected_manifest_fingerprint="manifest-execute",
                action="choose_bounded_report",
                approved_budget=_budget(max_wall_seconds=45),
            ),
        )
    assert decision.grant_id
    monkeypatch.setattr(
        ExecutionService,
        "_schedule_report_recovery",
        lambda self, scheduled_task_id, start_request: None,
    )
    await ExecutionService(EventBus()).start(
        task_id,
        ExecuteStartRequest(
            idempotency_key="execute-budget-1",
            expected_plan_version=1,
            interrupt_id=decision.execution_context.interrupt_id,
            expected_input_fingerprint="manifest-execute",
        ),
    )
    with Session(engine) as session:
        grant = session.get(ReportBudgetGrantTable, decision.grant_id)
        assert grant is not None
        assert grant.status == "active"
        assert grant.activated_at is not None
        assert grant.deadline_at is not None
        assert grant.deadline_at > grant.activated_at


def test_regeneration_grant_is_shared_across_operation_keys(engine) -> None:
    task_id = "budget-regen"
    proposed = _budget()
    plan = RegenerationPlan(
        id="regen-plan-1",
        task_id=task_id,
        base_snapshot_version=1,
        contract_fingerprint="sha256:contract",
        target_kind="section",
        target_key="conclusion",
        feedback_id="feedback-12345678",
        feedback_category="clarity",
        owner_artifact_type=None,
        rewrite_sections=("conclusion",),
        proposed_budget=proposed,
        fingerprint="",
        status="proposed",
    )
    plan = plan.model_copy(
        update={
            "fingerprint": source_fingerprint(
                plan.model_dump(mode="json", exclude={"fingerprint"})
            )
        }
    )
    with Session(engine) as session:
        from mo_api.storage.tables import ReportRegenerationPlanTable

        session.add(
            ReportRegenerationPlanTable(
                id=plan.id,
                task_id=task_id,
                idempotency_key="regen-create-1",
                payload_hash="hash",
                plan=plan.model_dump(mode="json"),
                status="proposed",
            )
        )
        session.commit()
        approved = ReportRegenerationPlanService(session).approve(
            task_id,
            plan.id,
            RegenerationPlanApprove(
                expected_fingerprint=plan.fingerprint,
                approved_budget=_budget(max_logical_calls=1, max_transport_attempts=1),
                idempotency_key="regen-approve-1",
            ),
        )
        grant = session.exec(select(ReportBudgetGrantTable)).one()
        assert grant.status == "approved"
        assert grant.activated_at is None
        assert grant.max_transport_attempts == 1
        assert approved.proposed_budget.max_transport_attempts == 1
        ReportRegenerationPlanService(session).claim_for_execution(
            task_id,
            plan.id,
            fingerprint=plan.fingerprint,
            idempotency_key="regen-claim-1",
            base_version=1,
        )
        grant = session.exec(select(ReportBudgetGrantTable)).one()
        assert grant.status == "active"
        assert grant.activated_at is not None
        grant_id = grant.id
    now = datetime.now(timezone.utc)
    reserve_transport(engine, grant_id, "logical-1", "transport-1", now, operation_key="regen-op-1")
    with pytest.raises(ReportBudgetExceeded):
        reserve_transport(
            engine, grant_id, "logical-2", "transport-2", now, operation_key="regen-op-2"
        )
    assert count_charged_transports(engine, grant_id) == 1
    assert count_charged_logical_calls(engine, grant_id) == 1


@pytest.mark.asyncio
async def test_zero_budget_records_not_sent_and_skips_the_provider(
    tmp_path, monkeypatch
) -> None:
    from mo_api.services.report_budget import activate_grant, operation_transport_scope
    from mo_api.tests.unit.test_model_gateway import _guard_gateway, _guard_profile, _guard_response

    engine = create_engine(
        f"sqlite:///{tmp_path / 'zero.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    from sqlmodel import SQLModel

    SQLModel.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    grant_id = persist_grant(
        engine,
        task_id="task-zero",
        plan_version=1,
        research_fingerprint="manifest-zero",
        interrupt_id=None,
        source_request_id="zero-approval",
        mode="recovery",
        max_logical_calls=0,
        max_transport_attempts=0,
        max_wall_seconds=30,
        acknowledge_unknown=False,
    )
    activate_grant(engine, grant_id, now)
    calls = {"n": 0}

    async def respond(**_kwargs):
        calls["n"] += 1
        return _guard_response("ok")

    gateway = _guard_gateway(monkeypatch, respond)
    profile = _guard_profile()
    assert await gateway.complete(profile, [{"role": "user", "content": "agent"}]) == "ok"
    with operation_transport_scope(engine, "report-op", grant_id=grant_id):
        with pytest.raises(ReportBudgetExceeded):
            await gateway.complete(profile, [{"role": "user", "content": "report"}])
    assert calls["n"] == 1
    with engine.connect() as connection:
        state = connection.exec_driver_sql(
            "SELECT request_state FROM report_transport_ledger WHERE grant_id = ?",
            (grant_id,),
        ).scalar_one()
    assert state == "not_sent"
    failure = resolve_paid_failure(
        ReportBudgetExceeded("report budget exhausted"),
        ({"transport_attempt_id": "refused", "request_state": "not_sent"},),
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert failure.request_state == "not_sent"
    assert "BUDGET_EXHAUSTED" in failure.issue_codes
    assert failure.code != "MODEL_OUTCOME_UNKNOWN"


@pytest.mark.asyncio
async def test_provider_stops_at_the_grant_and_keeps_unknown_slots(
    tmp_path, monkeypatch
) -> None:
    from mo_api.services.report_budget import activate_grant, operation_transport_scope
    from mo_api.tests.unit.test_model_gateway import _guard_gateway, _guard_profile, _guard_response

    engine = create_engine(
        f"sqlite:///{tmp_path / 'http.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    from sqlmodel import SQLModel

    SQLModel.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    grant_id = persist_grant(
        engine,
        task_id="task-http",
        plan_version=1,
        research_fingerprint="manifest-http",
        interrupt_id=None,
        source_request_id="http-approval",
        mode="recovery",
        max_logical_calls=2,
        max_transport_attempts=1,
        max_wall_seconds=30,
        acknowledge_unknown=False,
    )
    activate_grant(engine, grant_id, now)
    calls = {"n": 0}

    async def fail(**_kwargs):
        calls["n"] += 1
        raise ConnectionError("provider connection dropped before acceptance")

    gateway = _guard_gateway(monkeypatch, fail)
    gateway.max_retries = 2
    profile = _guard_profile()
    with operation_transport_scope(engine, "report-op", grant_id=grant_id):
        with pytest.raises(ReportBudgetExceeded):
            await gateway.complete(profile, [{"role": "user", "content": "report"}])
    assert calls["n"] == 1
    assert count_charged_transports(engine, grant_id) == 1
    outside = {"n": 0}

    async def ok(**_kwargs):
        outside["n"] += 1
        return _guard_response("ok")

    unguarded = _guard_gateway(monkeypatch, ok)
    assert await unguarded.complete(profile, [{"role": "user", "content": "agent"}]) == "ok"
    assert outside["n"] == 1


def test_two_threads_cannot_both_take_the_last_slot(tmp_path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from mo_api.services.report_budget import activate_grant

    engine = create_engine(
        f"sqlite:///{tmp_path / 'race.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    from sqlmodel import SQLModel

    SQLModel.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    grant_id = persist_grant(
        engine,
        task_id="task-race",
        plan_version=1,
        research_fingerprint="manifest-race",
        interrupt_id=None,
        source_request_id="race-approval",
        mode="recovery",
        max_logical_calls=2,
        max_transport_attempts=1,
        max_wall_seconds=30,
        acknowledge_unknown=False,
    )
    activate_grant(engine, grant_id, now)

    def one(index: int) -> str:
        try:
            reserve_transport(
                engine,
                grant_id,
                f"logical-{index}",
                f"transport-{index}",
                now,
                operation_key=f"op-{index}",
            )
        except ReportBudgetExceeded:
            return "blocked"
        return "ok"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(one, (1, 2)))
    assert sorted(results) == ["blocked", "ok"]
    assert count_charged_transports(engine, grant_id) == 1


@pytest.mark.asyncio
async def test_production_writer_reads_the_sqlite_grant(engine, monkeypatch) -> None:
    """The production writer uses a fake provider and the durable grant."""
    # Legacy writer contract: one bindings call per section (write_first has its own tests).
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_section_write_contract", "bindings")
    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.models.model import ModelCapability, ModelProfile
    from mo_api.services.reader_report_llm import ReaderReportOutlinePlanner
    from mo_api.services.report_budget import activate_grant
    from mo_api.tests.unit.test_reader_report_llm import _draft
    from mo_api.tests.unit.test_reader_report_pipeline import (
        _outline,
        _seed_approved_context,
    )
    from mo_api.workflows.nodes import report_writer as report_writer_module

    task_id = "budget-writer"
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    profile = ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
    )

    class _Store:
        def resolve_api_key(self, profile) -> str:
            return "test-key"

        def resolve_base_url(self, profile):
            return None

        def profile_for_role(self, role):
            return profile

        def by_id(self, profile_id: str):
            return profile

    calls: list[str] = []
    draft_json = _draft("conclusion").model_dump_json()

    def _section_key(messages: list) -> str:
        import json

        user = messages[-1]["content"] if messages else ""
        try:
            payload_text = user.split("<untrusted_source_data>\n", 1)[1].split(
                "\n</untrusted_source_data>", 1
            )[0]
            payload = json.loads(payload_text)
        except (IndexError, json.JSONDecodeError, TypeError, ValueError):
            return ""
        packet = payload.get("section_evidence_packet")
        if isinstance(packet, dict) and packet.get("section_key"):
            return str(packet["section_key"])
        return ""

    def _response(content: str):
        message = type("M", (), {"content": content})()
        choice = type("C", (), {"message": message, "finish_reason": "stop"})()
        return type("R", (), {"choices": [choice]})()

    async def respond(**kwargs):
        from mo_api.adapters.model_gateway.gateway import (
            ModelCallError,
            ModelCallFailureKind,
        )

        section_key = _section_key(kwargs.get("messages") or [])
        calls.append(section_key)
        if section_key == "method_comparison":
            seen = calls.count("method_comparison")
            if seen == 1:
                raise ModelCallError(
                    "sanitized empty response",
                    kind=ModelCallFailureKind.EMPTY_RESPONSE,
                )
            if seen == 2:
                raise ModelCallError(
                    "sanitized output limit",
                    kind=ModelCallFailureKind.OUTPUT_LIMIT,
                )
            return _response("{}")
        return _response(draft_json)

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(respond)})(),
    )
    gateway = ModelGateway(_Store())
    gateway.max_retries = 0
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_model_gateway",
        lambda: gateway,
    )

    async def plan(self, context, artifact_summaries, **kwargs):
        usable = [
            claim["id"]
            for artifact in artifact_summaries
            for claim in artifact.get("claims", [])
            if claim.get("label") != "pending" and claim.get("evidence_ids") and claim.get("id")
        ]
        return _outline("en", required_claim_ids=usable[:1])

    monkeypatch.setattr(ReaderReportOutlinePlanner, "plan", plan)

    class _Bus:
        def __init__(self) -> None:
            self.events: list[object] = []

        async def publish(self, event):
            self.events.append(event)
            return event

    class _Ctx:
        allow_legacy_reader_fallback = False
        report_fail_window = None

        def __init__(self) -> None:
            self.task_id = task_id
            self.event_bus = _Bus()

    monkeypatch.setattr(report_writer_module, "get_context", lambda _task_id: _Ctx())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    approved = _budget(max_logical_calls=40, max_transport_attempts=40, max_wall_seconds=120)
    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
    grant_id = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-writer",
        interrupt_id=None,
        source_request_id="writer-approval",
        mode="recovery",
        max_logical_calls=approved.max_logical_calls,
        max_transport_attempts=approved.max_transport_attempts,
        max_wall_seconds=approved.max_wall_seconds,
        acknowledge_unknown=False,
    )
    activate_grant(engine, grant_id, datetime.now(timezone.utc))
    _bind_start_intent(engine, task_id, grant_id)
    try:
        await report_writer_module.report_writer({"task_id": task_id})
    except Exception:
        pass
    method_calls = calls.count("method_comparison")
    logical_calls = count_charged_logical_calls(engine, grant_id)
    assert 0 < len(calls) <= approved.max_transport_attempts
    assert logical_calls <= approved.max_logical_calls
    assert method_calls <= 2
    with engine.connect() as connection:
        repairs = connection.exec_driver_sql(
            """
            SELECT issue_fingerprint, repair_strategy, COUNT(*)
            FROM report_transport_ledger
            WHERE grant_id = ? AND repair_strategy IS NOT NULL
                AND request_state != 'not_sent'
            GROUP BY issue_fingerprint, repair_strategy
            """,
            (grant_id,),
        ).all()
    assert all(int(row[2]) <= 1 for row in repairs)

    late_task = "budget-writer-late"
    calls.clear()
    with Session(engine) as session:
        _seed_approved_context(session, task_id=late_task)
    late_grant = persist_grant(
        engine,
        task_id=late_task,
        plan_version=1,
        research_fingerprint="manifest-late",
        interrupt_id=None,
        source_request_id="writer-late",
        mode="recovery",
        max_logical_calls=4,
        max_transport_attempts=4,
        max_wall_seconds=30,
        acknowledge_unknown=False,
    )
    activate_grant(engine, late_grant, datetime.now(timezone.utc))
    _bind_start_intent(engine, late_task, late_grant, fingerprint="manifest-late")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_budget_grants SET deadline_at = ? WHERE id = ?",
            ((datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(), late_grant),
        )
    monkeypatch.setattr(
        report_writer_module,
        "get_context",
        lambda _task_id: type(
            "_Late",
            (),
            {
                "allow_legacy_reader_fallback": False,
                "report_fail_window": None,
                "task_id": late_task,
                "event_bus": _Bus(),
            },
        )(),
    )
    try:
        await report_writer_module.report_writer({"task_id": late_task})
    except Exception:
        pass
    assert calls == []
    with engine.connect() as connection:
        refused = connection.exec_driver_sql(
            """
            SELECT COUNT(*) FROM report_transport_ledger
            WHERE grant_id = ? AND request_state = 'not_sent'
            """,
            (late_grant,),
        ).scalar_one()
    assert int(refused) > 0


@pytest.mark.asyncio
async def test_rejected_execute_does_not_start_the_grant_clock(engine, monkeypatch) -> None:
    from mo_api.services.state_machine import InvalidTransitionError

    task_id = "budget-rejected"
    started: list[str] = []
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr(
        ExecutionService,
        "_schedule_run",
        lambda self, scheduled_task_id: started.append(scheduled_task_id),
    )
    monkeypatch.setattr(
        ExecutionService,
        "_schedule_report_recovery",
        lambda self, scheduled_task_id, start_request: started.append(scheduled_task_id),
    )
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="Choose a reproducible method",
                repo_urls=["https://github.com/owner/method-a"],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={"allow_repo_clone": True},
                status=TaskStatus.REVIEW_REQUIRED.value,
                created_at=NOW,
            )
        )
        session.commit()
    with pytest.raises(InvalidTransitionError):
        await ExecutionService(EventBus()).start(task_id)
    assert started == []
    with Session(engine) as session:
        grant = session.exec(
            select(ReportBudgetGrantTable).where(ReportBudgetGrantTable.task_id == task_id)
        ).one()
        assert grant.status == "approved"
        assert grant.activated_at is None
        assert grant.deadline_at is None
        grant_id = grant.id
        task = session.get(TaskTable, task_id)
        assert task is not None
        task.status = TaskStatus.PLAN_APPROVED.value
        session.add(task)
        session.commit()
    await ExecutionService(EventBus()).start(task_id)
    assert started == [task_id]
    with Session(engine) as session:
        grant = session.get(ReportBudgetGrantTable, grant_id)
        assert grant is not None
        assert grant.status == "active"
        assert grant.activated_at is not None
        assert grant.deadline_at is not None
        assert grant.deadline_at > grant.activated_at


def test_lookup_uses_the_bound_grant_not_the_newest_active_row(engine) -> None:
    from mo_api.services.report_budget import activate_grant, lookup_active_grant_id

    task_id = "bound-not-newest"
    now = datetime.now(timezone.utc)
    tight = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-tight",
        interrupt_id=None,
        source_request_id="tight-approval",
        mode="recovery",
        max_logical_calls=1,
        max_transport_attempts=1,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    loose = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-loose",
        interrupt_id=None,
        source_request_id="loose-approval",
        mode="recovery",
        max_logical_calls=40,
        max_transport_attempts=40,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    activate_grant(engine, tight, now)
    activate_grant(engine, loose, now)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_budget_grants SET activated_at = ? WHERE id = ?",
            ((now + timedelta(hours=1)).isoformat(), loose),
        )
    _bind_start_intent(engine, task_id, tight, fingerprint="manifest-tight")
    assert lookup_active_grant_id(engine, task_id) == tight
    reserve_transport(
        engine, tight, "logical-tight", "transport-tight", now, operation_key="tight-op"
    )
    with pytest.raises(ReportBudgetExceeded):
        reserve_transport(
            engine, tight, "logical-tight-2", "transport-tight-2", now, operation_key="tight-op-2"
        )
    assert count_charged_transports(engine, loose) == 0


def test_expired_other_grant_does_not_block_a_live_bound_grant(engine) -> None:
    from mo_api.services.report_budget import activate_grant, lookup_active_grant_id

    task_id = "bound-live"
    now = datetime.now(timezone.utc)
    bound = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-live",
        interrupt_id=None,
        source_request_id="live-approval",
        mode="recovery",
        max_logical_calls=1,
        max_transport_attempts=1,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    expired = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-expired-other",
        interrupt_id=None,
        source_request_id="expired-other",
        mode="recovery",
        max_logical_calls=40,
        max_transport_attempts=40,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    activate_grant(engine, bound, now)
    activate_grant(engine, expired, now)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_budget_grants SET deadline_at = ? WHERE id = ?",
            ((now - timedelta(seconds=5)).isoformat(), expired),
        )
    _bind_start_intent(engine, task_id, bound, fingerprint="manifest-live")
    assert lookup_active_grant_id(engine, task_id) == bound
    reserve_transport(
        engine, bound, "logical-live", "transport-live", now, operation_key="live-op"
    )
    assert count_charged_transports(engine, bound) == 1
    assert count_charged_transports(engine, expired) == 0


def test_latest_intent_without_a_grant_does_not_reuse_an_older_grant(engine) -> None:
    from mo_api.services.execution_start_intent import record_start_intent
    from mo_api.services.report_budget import activate_grant, lookup_active_grant_id

    task_id = "bound-missing-latest"
    now = datetime.now(timezone.utc)
    older = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-older",
        interrupt_id=None,
        source_request_id="older-approval",
        mode="initial",
        max_logical_calls=4,
        max_transport_attempts=4,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    activate_grant(engine, older, now)
    _bind_start_intent(engine, task_id, older, fingerprint="manifest-older")
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=None,
            input_fingerprint="manifest-later",
            idempotency_key=f"{task_id}:later",
            approved_budget_id=None,
        )
    assert lookup_active_grant_id(engine, task_id) is None


@pytest.mark.asyncio
async def test_bound_expired_grant_does_not_send(engine, monkeypatch) -> None:
    from mo_api.services.report_budget import (
        activate_grant,
        lookup_active_grant_id,
        operation_transport_scope,
    )
    from mo_api.tests.unit.test_model_gateway import (
        _guard_gateway,
        _guard_profile,
        _guard_response,
    )

    task_id = "bound-expired"
    now = datetime.now(timezone.utc)
    grant_id = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-bound-expired",
        interrupt_id=None,
        source_request_id="bound-expired",
        mode="recovery",
        max_logical_calls=4,
        max_transport_attempts=4,
        max_wall_seconds=30,
        acknowledge_unknown=False,
    )
    activate_grant(engine, grant_id, now)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_budget_grants SET deadline_at = ? WHERE id = ?",
            ((now - timedelta(seconds=5)).isoformat(), grant_id),
        )
    _bind_start_intent(engine, task_id, grant_id, fingerprint="manifest-bound-expired")
    assert lookup_active_grant_id(engine, task_id) == grant_id
    calls = {"n": 0}

    async def respond(**_kwargs):
        calls["n"] += 1
        return _guard_response("sent")

    gateway = _guard_gateway(monkeypatch, respond)
    with operation_transport_scope(
        engine,
        "expired-op",
        grant_id=lookup_active_grant_id(engine, task_id),
        require_grant=True,
    ):
        with pytest.raises(ReportBudgetExceeded):
            await gateway.complete(
                _guard_profile(),
                [{"role": "user", "content": "report"}],
            )
    assert calls["n"] == 0
    with engine.connect() as connection:
        refused = connection.exec_driver_sql(
            """
            SELECT COUNT(*) FROM report_transport_ledger
            WHERE grant_id = ? AND request_state = 'not_sent'
            """,
            (grant_id,),
        ).scalar_one()
    assert int(refused) > 0


@pytest.mark.asyncio
async def test_missing_grant_lookup_does_not_send(tmp_path, monkeypatch) -> None:
    from sqlalchemy.exc import OperationalError

    from mo_api.services.report_budget import lookup_active_grant_id, operation_transport_scope
    from mo_api.tests.unit.test_model_gateway import (
        _guard_gateway,
        _guard_profile,
        _guard_response,
    )

    engine = create_engine(
        f"sqlite:///{tmp_path / 'missing-grant.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    assert lookup_active_grant_id(engine, "missing-task") is None

    class _Broken:
        def connect(self):
            raise OperationalError("SELECT", {}, Exception("lookup failed"))

    assert lookup_active_grant_id(_Broken(), "missing-task") is None
    calls = {"n": 0}

    async def respond(**_kwargs):
        calls["n"] += 1
        return _guard_response("sent")

    gateway = _guard_gateway(monkeypatch, respond)
    with operation_transport_scope(engine, "missing-op", grant_id=None, require_grant=True):
        with pytest.raises(ReportBudgetExceeded):
            await gateway.complete(
                _guard_profile(),
                [{"role": "user", "content": "report"}],
            )
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_generate_reserves_against_the_bound_grant(engine, monkeypatch) -> None:
    from contextlib import contextmanager

    from mo_api.services.report_budget import activate_grant, bind_generation_grant
    from mo_api.tests.unit.test_reader_report_pipeline import (
        FakeStages,
        _pipeline,
        _seed_approved_context,
    )

    task_id = "generate-bound"
    now = datetime.now(timezone.utc)
    tight = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-generate-tight",
        interrupt_id=None,
        source_request_id="generate-tight",
        mode="recovery",
        max_logical_calls=1,
        max_transport_attempts=1,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    loose = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-generate-loose",
        interrupt_id=None,
        source_request_id="generate-loose",
        mode="recovery",
        max_logical_calls=40,
        max_transport_attempts=40,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    activate_grant(engine, tight, now)
    activate_grant(engine, loose, now)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_budget_grants SET activated_at = ? WHERE id = ?",
            ((now + timedelta(hours=1)).isoformat(), loose),
        )
    _bind_start_intent(engine, task_id, tight, fingerprint="manifest-generate-tight")
    seen: list[tuple[str | None, bool]] = []

    @contextmanager
    def spy(_engine, _operation_key, grant_id=None, *, require_grant: bool = False):
        seen.append((grant_id, require_grant))
        raise RuntimeError("captured")
        yield

    monkeypatch.setattr("mo_api.services.report_budget.operation_transport_scope", spy)
    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
        pipeline = _pipeline(session, FakeStages(), task_id=task_id)
        with pytest.raises(RuntimeError, match="captured"):
            await pipeline.generate(task_id)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE execution_start_intents SET approved_budget_id = ? WHERE task_id = ?",
                (loose, task_id),
            )
        with bind_generation_grant(tight):
            with pytest.raises(RuntimeError, match="captured"):
                await pipeline.generate(task_id)
    assert seen == [(tight, True), (tight, True)]


def _ready_report(engine, task_id: str) -> None:
    from mo_api.models.report_v3 import (
        CANONICAL_SECTION_KEYS,
        ArtifactReference,
        ReportSectionV3,
        ReportSnapshot,
        ReportSnapshotProvenance,
        ReportSnapshotStatus,
    )
    from mo_api.services.report_v3_renderer import SECTION_ARTIFACT_OWNER
    from mo_api.storage.report_v3_repository import ReportSnapshotRepository
    from mo_api.tests.unit.test_reader_report_pipeline import (
        _build_artifacts,
        _seed_approved_context,
    )

    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
        _context, artifacts = _build_artifacts(session, task_id)
        ReportSnapshotRepository(session).create_next(
            ReportSnapshot(
                id=f"snapshot-{task_id}",
                task_id=task_id,
                version=1,
                report_template="method_selection",
                artifact_references=[
                    ArtifactReference(
                        artifact_type=kind,
                        artifact_id=artifact.id,
                        version=artifact.version,
                    )
                    for kind, artifact in artifacts.items()
                ],
                sections=[
                    ReportSectionV3(
                        key=key,  # type: ignore[arg-type]
                        title=key,
                        markdown=f"bytes:{key}",
                        primary_artifact_type=SECTION_ARTIFACT_OWNER[key],
                    )
                    for key in CANONICAL_SECTION_KEYS
                ],
                markdown="base",
                status=ReportSnapshotStatus.DRAFT,
                provenance=ReportSnapshotProvenance(
                    renderer_name="test",
                    renderer_version="1",
                    source_fingerprint="sha256:ready",
                ),
                created_at=NOW,
            )
        )
        session.commit()


@pytest.mark.asyncio
async def test_full_regeneration_without_a_plan_does_not_send(engine) -> None:
    from mo_api.models.report_v3 import RegenerateArtifactRequest
    from mo_api.services.report_budget import activate_grant, record_transport_outcome
    from mo_api.services.report_v3_regeneration import (
        ReportV3Error,
        ResearchReportRegenerationService,
    )
    from mo_api.storage.tables import ResearchGenerationOperationTable

    task_id = "regen-no-plan"
    _ready_report(engine, task_id)
    now = datetime.now(timezone.utc)
    grant_id = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-no-plan",
        interrupt_id=None,
        source_request_id="no-plan-grant",
        mode="initial",
        max_logical_calls=2,
        max_transport_attempts=2,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    activate_grant(engine, grant_id, now)
    reserve_transport(
        engine, grant_id, "logical-kept", "transport-kept", now, operation_key="kept-op"
    )
    record_transport_outcome(engine, grant_id, "transport-kept", "response_recorded", now)
    charged = count_charged_transports(engine, grant_id)

    class _NoSend:
        async def build_all_enhanced(self, request):
            raise AssertionError("full regeneration sent")

        async def build_one_enhanced(self, *args, **kwargs):
            raise AssertionError("artifact regeneration sent")

    with Session(engine) as session:
        before = len(session.exec(select(ResearchGenerationOperationTable)).all())
        service = ResearchReportRegenerationService(session, builder_registry=_NoSend())
        with pytest.raises(ReportV3Error) as missing:
            await service.regenerate_full(task_id)
        assert missing.value.code == "REGENERATION_APPROVAL_REQUIRED"
        with pytest.raises(ReportV3Error) as unplanned:
            await service.regenerate_full(
                task_id,
                RegenerateArtifactRequest(
                    base_version=1,
                    feedback="Tighten the local wording of this section.",
                    idempotency_key="full-no-plan-01",
                ),
            )
        assert unplanned.value.code == "REGENERATION_APPROVAL_REQUIRED"
        after = len(session.exec(select(ResearchGenerationOperationTable)).all())
    assert after == before
    assert count_charged_transports(engine, grant_id) == charged


@pytest.mark.asyncio
async def test_regeneration_uses_the_plan_grant_not_the_newest(engine) -> None:
    from mo_api.models.report_v3 import RegenerateArtifactRequest
    from mo_api.services.report_budget import activate_grant, lookup_active_grant_id
    from mo_api.services.report_v3_regeneration import (
        ReportV3Error,
        ResearchReportRegenerationService,
    )

    task_id = "regen-plan-grant"
    _ready_report(engine, task_id)
    now = datetime.now(timezone.utc)
    loose = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-plan-loose",
        interrupt_id=None,
        source_request_id="plan-loose",
        mode="initial",
        max_logical_calls=40,
        max_transport_attempts=40,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    newest = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-plan-newest",
        interrupt_id=None,
        source_request_id="plan-newest",
        mode="recovery",
        max_logical_calls=40,
        max_transport_attempts=40,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    tight = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-plan-tight",
        interrupt_id=None,
        source_request_id="plan-tight",
        mode="regeneration",
        max_logical_calls=1,
        max_transport_attempts=1,
        max_wall_seconds=60,
        acknowledge_unknown=False,
    )
    activate_grant(engine, loose, now)
    activate_grant(engine, newest, now)
    activate_grant(engine, tight, now)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_budget_grants SET activated_at = ? WHERE id = ?",
            ((now + timedelta(hours=2)).isoformat(), newest),
        )
    _bind_start_intent(engine, task_id, loose, fingerprint="manifest-plan-loose")

    class _Spy:
        def __init__(self) -> None:
            self.seen: str | None = None

        async def build_all_enhanced(self, request):
            self.seen = lookup_active_grant_id(engine, task_id)
            raise RuntimeError("stop after bind")

        def build_all(self, request):  # full report regeneration builds deterministically
            self.seen = lookup_active_grant_id(engine, task_id)
            raise RuntimeError("stop after bind")

        async def build_one_enhanced(self, *args, **kwargs):
            raise AssertionError("single artifact rebuild")

    spy = _Spy()
    with Session(engine) as session:
        service = ResearchReportRegenerationService(session, builder_registry=spy)
        with pytest.raises(ReportV3Error) as blocked:
            await service.regenerate_full(
                task_id,
                RegenerateArtifactRequest(
                    base_version=1,
                    feedback="Tighten the local wording of this section.",
                    idempotency_key="full-plan-bound-1",
                    approved_regeneration_plan_id="plan-tight",
                ),
            )
        assert blocked.value.code == "GENERATION_NEEDS_REVIEW"
    assert spy.seen == tight
    assert spy.seen not in {loose, newest}
    reserve_transport(
        engine, tight, "logical-plan", "transport-plan", now, operation_key="plan-op"
    )
    with pytest.raises(ReportBudgetExceeded):
        reserve_transport(
            engine,
            tight,
            "logical-plan-2",
            "transport-plan-2",
            now,
            operation_key="plan-op-2",
        )
