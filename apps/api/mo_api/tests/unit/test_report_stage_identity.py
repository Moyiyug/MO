"""Stage identity, body classification, and the transport ledger."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from mo_api.services.report_budget import (
    RepeatedIssueBlocked,
    assert_issue_repair_allowed,
    count_transports,
    issue_already_repaired,
    operation_transport_scope,
    record_transport_attempt,
    repair_mark,
)
from mo_api.services.report_generation_failure import (
    classify_model_exchange,
    should_automatically_resend,
    version_bump_authorizes_paid_call,
)
from mo_api.services.report_stage_identity import (
    issue_set_fingerprint,
    repeated_issue_action,
    stage_identity,
)
from mo_api.storage.db import upgrade_sqlite_stage_validation_status


def test_illegal_body_is_recorded_contract_failure_not_a_timeout_guess() -> None:
    failure = classify_model_exchange(
        stage_name="section_draft",
        sent=True,
        body_received=True,
        contract_valid=False,
        configuration_error=False,
    )
    assert failure.code == "MODEL_OUTPUT_CONTRACT_INVALID"
    assert failure.request_state == "response_recorded"
    assert failure.category == "format"
    assert should_automatically_resend(failure) is False


def test_unknown_send_is_not_resent_after_a_version_change() -> None:
    failure = classify_model_exchange(
        stage_name="section_draft",
        sent=True,
        body_received=False,
        contract_valid=False,
        configuration_error=False,
    )
    assert failure.request_state == "unknown"
    assert should_automatically_resend(failure) is False
    assert version_bump_authorizes_paid_call(
        previous_request_state=failure.request_state,
        version_changed=True,
    ) is False


@pytest.mark.asyncio
@pytest.mark.parametrize('unknown_transport', [False, True])
async def test_budget_refusal_without_reservation_reopens_only_when_proven_unsent(engine, unknown_transport):
    from sqlmodel import Session, select
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.storage.tables import ReportGenerationStageTable
    from mo_api.tests.unit.test_reader_report_pipeline import FakeStages, _pipeline, _seed_approved_context

    calls = []
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, FakeStages())
        pipeline.call_budget = 0
        args = dict(stage_name='section_write', section_key='conclusion', inputs={'case': 'budget'},
                    call=lambda: calls.append('sent') or {'ok': True}, load=dict)
        with pytest.raises(ReaderReportPipelineError):
            await pipeline._stage(**args)
        assert calls == []
        row = session.exec(select(ReportGenerationStageTable)).one()
        assert row.failure_data['request_state'] == 'not_sent'
        if unknown_transport:
            record_transport_attempt(
                engine, operation_key=pipeline.operation_key,
                logical_call_id=pipeline._reservation_stage_key(row.stage_name, row.section_key, row.input_fingerprint),
                transport_attempt_id='unresolved-send', parent_call_id=None, request_state='unknown',
            )
        pipeline.call_budget = 128
        if unknown_transport:
            with pytest.raises(ReaderReportPipelineError):
                await pipeline._stage(**args)
            assert calls == []
        else:
            assert await pipeline._stage(**args) == {'ok': True}
            assert calls == ['sent']


def test_configuration_error_before_send_is_not_a_recorded_body() -> None:
    failure = classify_model_exchange(
        stage_name="section_draft",
        sent=False,
        body_received=False,
        contract_valid=False,
        configuration_error=True,
    )
    assert failure.code == "MODEL_CONFIG_INVALID"
    assert failure.request_state == "not_sent"
    assert failure.category == "configuration"


def test_stage_identity_ignores_retry_time_and_secrets() -> None:
    secret = "sk-live-secret-value"
    base = {
        "plan_fingerprint": "plan-1",
        "support_fingerprint": "support-1",
        "candidate_fingerprint": "draft-1",
        "instruction": "revise the experiment plan",
        "prompt_version": "section.v1",
        "schema_version": "section-draft-v2",
        "policy_version": "support-policy-v2",
        "validator_version": "support-validator-v2",
        "recipe_digest": "recipe-a",
        "profile_digest": "profile-a",
        "event_time": "2026-09-26T00:00:00Z",
        "retry_count": 1,
        "api_key": secret,
    }
    first = stage_identity(base)
    second = stage_identity({**base, "event_time": "2026-09-26T03:00:00Z", "retry_count": 4})
    assert first == second
    assert secret not in first
    assert first != stage_identity({**base, "support_fingerprint": "support-2"})


def test_same_issue_set_does_not_pay_for_another_repair() -> None:
    fingerprint = issue_set_fingerprint(
        research_fingerprint="research-1",
        draft_fingerprint="draft-1",
        strategy="local-binding-repair",
        issue_codes=("ASSERTION_KIND_MISMATCH",),
    )
    assert repeated_issue_action(already_seen=False) == "local_repair"
    assert repeated_issue_action(already_seen=True) == "operator_review"
    assert fingerprint == issue_set_fingerprint(
        research_fingerprint="research-1",
        draft_fingerprint="draft-1",
        strategy="local-binding-repair",
        issue_codes=("ASSERTION_KIND_MISMATCH",),
    )


def test_transport_ledger_matches_attempts_and_survives_reconnect(tmp_path) -> None:
    path = tmp_path / "budget.sqlite"
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    operation = "op-1"
    fingerprint = issue_set_fingerprint(
        research_fingerprint="research-1",
        draft_fingerprint="draft-1",
        strategy="local-binding-repair",
        issue_codes=("duplicate_json_keys",),
    )
    attempts = (
        ("call-1", "transport-1", None, "response_recorded"),
        ("call-1", "transport-2", "transport-1", "response_recorded"),
        ("call-1", "transport-3", "transport-2", "response_recorded"),
    )
    for logical, transport, parent, state in attempts:
        assert record_transport_attempt(
            engine,
            operation_key=operation,
            logical_call_id=logical,
            transport_attempt_id=transport,
            parent_call_id=parent,
            request_state=state,
            issue_fingerprint=fingerprint,
            repair_strategy="local-binding-repair",
        )
    assert record_transport_attempt(
        engine,
        operation_key=operation,
        logical_call_id="call-1",
        transport_attempt_id="transport-3",
        parent_call_id="transport-2",
        request_state="response_recorded",
    ) is False
    assert count_transports(engine, operation) == len(attempts)
    assert issue_already_repaired(
        engine,
        operation_key=operation,
        issue_fingerprint=fingerprint,
        repair_strategy="local-binding-repair",
    )
    reopened = create_engine(url)
    assert count_transports(reopened, operation) == len(attempts)
    seen = issue_already_repaired(
        reopened,
        operation_key=operation,
        issue_fingerprint=fingerprint,
        repair_strategy="local-binding-repair",
    )
    assert repeated_issue_action(already_seen=seen) == "operator_review"


def test_old_stage_rows_are_not_marked_accepted(tmp_path) -> None:
    path = tmp_path / "legacy-stages.sqlite"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE report_generation_stages (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL
            )
            """
        )
        connection.exec_driver_sql(
            "INSERT INTO report_generation_stages (id, status) VALUES ('old-1', 'completed')"
        )
    upgrade_sqlite_stage_validation_status(engine)
    upgrade_sqlite_stage_validation_status(engine)
    with engine.connect() as connection:
        status = connection.exec_driver_sql(
            "SELECT output_validation_status FROM report_generation_stages WHERE id = 'old-1'"
        ).scalar_one()
    assert status is None


def _states(engine, operation_key: str) -> list[str]:
    with engine.connect() as connection:
        rows = connection.exec_driver_sql(
            """
            SELECT request_state FROM report_transport_ledger
            WHERE operation_key = ?
            ORDER BY rowid
            """,
            (operation_key,),
        ).all()
    return [str(row[0]) for row in rows]


def _offline_profile():
    from mo_api.models.model import ModelCapability, ModelProfile

    return ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
    )


class _Store:
    def __init__(self, profile) -> None:
        self._profile = profile

    def resolve_api_key(self, profile) -> str:
        return "test-key"

    def resolve_base_url(self, profile):
        return None

    def profile_for_role(self, role):
        return self._profile

    def by_id(self, profile_id: str):
        return self._profile


def _response(content: str):
    message = type("M", (), {"content": content})()
    choice = type("C", (), {"message": message, "finish_reason": "stop"})()
    return type("R", (), {"choices": [choice]})()


def _gateway(monkeypatch, responder):
    from mo_api.adapters.model_gateway.gateway import ModelGateway

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(responder)})(),
    )
    gateway = ModelGateway(_Store(_offline_profile()))
    gateway.max_retries = 2
    return gateway


def _outline():
    from mo_api.models.reader_report import ReaderReportChapterPlan, ReaderReportOutline
    from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS

    return ReaderReportOutline(
        title="Reader-ready report",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["Understand the bounded conclusion."],
        prerequisite_concepts=[],
        core_terms=["evidence"],
        central_question="What does the evidence support?",
        argument_thesis="The evidence supports a bounded conclusion.",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose=f"Explain {key}.",
                questions=[f"What is {key}?"],
                concepts=["evidence"],
                allowed_artifact_types=[],
                required_claim_ids=[],
                required_evidence_topics=[],
                planned_examples=[],
                forbidden_overclaims=[],
                required_ideas=["bounded conclusion"],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=[],
        expected_conclusion_status="conditional",
        evidence_gap_summary=[],
        language="en",
    )


@pytest.mark.asyncio
async def test_gateway_retries_match_the_ledger_and_timeout_is_not_resent(
    tmp_path, monkeypatch
) -> None:
    from mo_api.adapters.model_gateway.gateway import ModelCallError

    path = tmp_path / "retries.sqlite"
    engine = create_engine(f"sqlite:///{path}")
    calls = {"n": 0}

    async def fail_then_ok(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("provider connection dropped before acceptance")
        return _response("ok")

    gateway = _gateway(monkeypatch, fail_then_ok)
    with operation_transport_scope(engine, "op-retry"):
        text = await gateway.complete(
            gateway.store.by_id("fast-profile"),
            [{"role": "user", "content": "hi"}],
        )
    assert text == "ok"
    assert calls["n"] == 2
    assert count_transports(engine, "op-retry") == calls["n"]
    assert _states(engine, "op-retry") == ["unknown", "response_recorded"]

    timed = {"n": 0}

    async def time_out(**kwargs):
        timed["n"] += 1
        raise TimeoutError("response never arrived")

    gateway = _gateway(monkeypatch, time_out)
    with operation_transport_scope(engine, "op-unknown"):
        with pytest.raises(ModelCallError) as caught:
            await gateway.complete(
                gateway.store.by_id("fast-profile"),
                [{"role": "user", "content": "hi"}],
            )
    assert caught.value.code == "MODEL_TIMEOUT"
    assert timed["n"] == 1
    assert count_transports(engine, "op-unknown") == 1
    assert _states(engine, "op-unknown") == ["unknown"]
    failure = classify_model_exchange(
        stage_name="section_draft",
        sent=True,
        body_received=False,
        contract_valid=False,
        configuration_error=False,
    )
    assert should_automatically_resend(failure) is False
    assert version_bump_authorizes_paid_call(
        previous_request_state="unknown",
        version_changed=True,
    ) is False


@pytest.mark.asyncio
async def test_configuration_error_does_not_open_a_transport(tmp_path) -> None:
    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.adapters.model_gateway.profiles import ModelConfigError

    class _MissingKey(_Store):
        def resolve_api_key(self, profile) -> str:
            raise ModelConfigError("missing key")

    engine = create_engine(f"sqlite:///{tmp_path / 'config.sqlite'}")
    gateway = ModelGateway(_MissingKey(_offline_profile()))
    with operation_transport_scope(engine, "op-config"):
        with pytest.raises(ModelConfigError):
            await gateway.complete(
                gateway.store.by_id("fast-profile"),
                [{"role": "user", "content": "hi"}],
            )
    assert count_transports(engine, "op-config") == 0


@pytest.mark.asyncio
async def test_empty_retry_and_illegal_body_match_the_ledger(tmp_path, monkeypatch) -> None:
    from mo_api.services.reader_report_llm import (
        ReaderReportOutlinePlanner,
        ReaderReportStageError,
    )

    outline = _outline()
    calls = {"n": 0}
    bodies = ["", outline.model_dump_json()]

    async def empty_then_outline(**kwargs):
        calls["n"] += 1
        return _response(bodies[calls["n"] - 1])

    engine = create_engine(f"sqlite:///{tmp_path / 'empty.sqlite'}")
    gateway = _gateway(monkeypatch, empty_then_outline)
    with operation_transport_scope(engine, "op-empty"):
        drafted = await ReaderReportOutlinePlanner(gateway=gateway).plan({}, [])
    assert drafted == outline
    assert calls["n"] == 2
    assert count_transports(engine, "op-empty") == 2
    assert _states(engine, "op-empty") == ["response_recorded", "response_recorded"]

    schema_calls = {"n": 0}

    async def duplicate_keys(**kwargs):
        schema_calls["n"] += 1
        return _response('{"title": "a", "title": "b"}')

    schema_engine = create_engine(f"sqlite:///{tmp_path / 'schema.sqlite'}")
    schema_gateway = _gateway(monkeypatch, duplicate_keys)
    with operation_transport_scope(schema_engine, "op-schema"):
        with pytest.raises(ReaderReportStageError):
            await ReaderReportOutlinePlanner(gateway=schema_gateway).plan({}, [])
    assert schema_calls["n"] == 1
    assert count_transports(schema_engine, "op-schema") == 1
    assert _states(schema_engine, "op-schema") == ["response_recorded"]
    recorded = classify_model_exchange(
        stage_name="outline_candidate",
        sent=True,
        body_received=True,
        contract_valid=False,
        configuration_error=False,
    )
    assert recorded.request_state == "response_recorded"
    assert should_automatically_resend(recorded) is False


@pytest.mark.asyncio
async def test_same_issue_fingerprint_does_not_call_the_model_again(
    tmp_path, monkeypatch
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'repair.sqlite'}")
    calls = {"n": 0}

    async def ok(**kwargs):
        calls["n"] += 1
        return _response("ok")

    gateway = _gateway(monkeypatch, ok)
    fingerprint = issue_set_fingerprint(
        research_fingerprint="research-1",
        draft_fingerprint="draft-1",
        strategy="local-binding-repair",
        issue_codes=("duplicate_json_keys",),
    )
    profile = gateway.store.by_id("fast-profile")

    async def invoke() -> str:
        assert_issue_repair_allowed(
            engine,
            operation_key="op-repair",
            issue_fingerprint=fingerprint,
            repair_strategy="local-binding-repair",
        )
        with repair_mark(fingerprint, "local-binding-repair"):
            return await gateway.complete(profile, [{"role": "user", "content": "fix"}])

    with operation_transport_scope(engine, "op-repair"):
        assert await invoke() == "ok"
        with pytest.raises(RepeatedIssueBlocked):
            await invoke()
    assert calls["n"] == 1
    assert count_transports(engine, "op-repair") == 1
    assert repeated_issue_action(already_seen=True) == "operator_review"


def test_manifest_fingerprint_includes_stage_section_input_issue_and_strategy() -> None:
    from mo_api.services.report_generation_failure import recovery_manifest_fingerprint

    base = dict(
        task_id="task-1",
        plan_version=2,
        stage_name="section_write",
        section_key="method_comparison",
        input_fingerprint="sha256:" + "a" * 64,
        issue_fingerprint="sha256:" + "b" * 64,
        strategy="local_repair",
        request_state="response_recorded",
    )
    first = recovery_manifest_fingerprint(**base)
    assert first != recovery_manifest_fingerprint(**{**base, "stage_name": "outline_candidate"})
    assert first != recovery_manifest_fingerprint(**{**base, "section_key": "conclusion"})
    assert first != recovery_manifest_fingerprint(
        **{**base, "input_fingerprint": "sha256:" + "c" * 64}
    )
    assert first != recovery_manifest_fingerprint(
        **{**base, "issue_fingerprint": "sha256:" + "d" * 64}
    )
    assert first != recovery_manifest_fingerprint(**{**base, "strategy": "approved_retry"})
    assert "sk-" not in first


def test_recorded_ledger_is_not_rewritten_as_unknown_or_not_sent() -> None:
    from mo_api.services.reader_report_llm import ReaderReportStageError
    from mo_api.services.report_generation_failure import resolve_paid_failure

    recorded = resolve_paid_failure(
        ReaderReportStageError("Reader-ready narrative stage requires review"),
        [{"transport_attempt_id": "t-1", "request_state": "response_recorded"}],
        stage_name="section_write",
        section_key="method_comparison",
        logical_call_id="section_write:method_comparison:input",
    )
    assert recorded.request_state == "response_recorded"
    assert recorded.code == "MODEL_OUTPUT_CONTRACT_INVALID"
    assert recorded.request_state != "unknown"

    hidden = resolve_paid_failure(
        ReaderReportStageError("Reader-ready narrative stage requires review"),
        [
            {"transport_attempt_id": "t-1", "request_state": "response_recorded"},
            {"transport_attempt_id": "t-2", "request_state": "unknown"},
        ],
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert hidden.request_state == "unknown"
    assert hidden.code == "MODEL_OUTCOME_UNKNOWN"

    from mo_api.adapters.model_gateway.gateway import ModelCallError, ModelCallFailureKind

    timed = resolve_paid_failure(
        ModelCallError(kind=ModelCallFailureKind.TIMEOUT, code="MODEL_TIMEOUT"),
        [{"transport_attempt_id": "t-1", "request_state": "not_sent"}],
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert timed.request_state == "unknown"
    assert timed.request_state != "not_sent"


def test_explicit_pre_send_codes_are_not_unknown_charges() -> None:
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.services.report_generation_failure import (
        boundary_failure_code,
        ensure_failure,
        unknown_charge_pending,
    )

    cases = (
        "V2_PACKET_MISSING",
        "OPERATOR_REVIEW",
        "OUTLINE_LANGUAGE_MISMATCH",
        "TEACHING_SYNONYM",
    )
    for code in cases:
        failure = ensure_failure(
            ReaderReportPipelineError("blocked before another send", failure_code=code)
        )
        assert boundary_failure_code(failure) == code
        assert failure.code != "UNKNOWN_LEGACY"
        assert failure.retry_action != "approved_retry"
        assert unknown_charge_pending(
            failure_code=boundary_failure_code(failure),
            failure_data={"request_state": failure.request_state, "code": failure.code},
        ) is False
        if code in {"V2_PACKET_MISSING", "OPERATOR_REVIEW"}:
            assert failure.request_state == "not_sent"
        else:
            assert failure.request_state == "response_recorded"


def test_grant_counters_survive_a_new_operation_and_a_new_process(tmp_path) -> None:
    """The approved grant is the counter. A new operation key does not zero it."""
    from datetime import datetime, timedelta, timezone

    from mo_api.services.report_budget import (
        ReportBudgetExceeded,
        activate_grant,
        count_charged_logical_calls,
        count_charged_transports,
        persist_grant,
        record_transport_outcome,
        reserve_transport,
    )
    from sqlmodel import SQLModel

    path = tmp_path / "grant.sqlite"
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    fields = dict(
        task_id="task-grant",
        plan_version=2,
        interrupt_id="interrupt-1",
        mode="recovery",
        max_logical_calls=1,
        max_transport_attempts=1,
        max_wall_seconds=60,
        acknowledge_unknown=True,
    )
    grant_id = persist_grant(
        engine,
        research_fingerprint="manifest-1",
        source_request_id="approval-1",
        **fields,
    )
    again = persist_grant(
        engine,
        research_fingerprint="manifest-changed",
        source_request_id="approval-1",
        **{**fields, "max_logical_calls": 9, "max_transport_attempts": 9},
    )
    assert again == grant_id
    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            "SELECT research_fingerprint, max_logical_calls, activated_at FROM report_budget_grants WHERE id = ?",
            (grant_id,),
        ).one()
    assert row[0] == "manifest-1"
    assert int(row[1]) == 1
    assert row[2] is None
    activate_grant(engine, grant_id, now)
    first = reserve_transport(
        engine, grant_id, "logical-1", "transport-1", now, operation_key="operation-a"
    )
    assert first
    record_transport_outcome(engine, grant_id, "transport-1", "unknown", now)
    record_transport_outcome(engine, grant_id, "transport-1", "not_sent", now)
    assert count_charged_transports(engine, grant_id) == 1
    with pytest.raises(ReportBudgetExceeded):
        reserve_transport(
            engine, grant_id, "logical-2", "transport-2", now, operation_key="operation-b"
        )
    reopened = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_budget_grants SET deadline_at = ? WHERE id = ?",
            ((now - timedelta(seconds=5)).isoformat(), grant_id),
        )
    with pytest.raises(ReportBudgetExceeded):
        reserve_transport(
            reopened,
            grant_id,
            "logical-3",
            "transport-3",
            datetime.now(timezone.utc),
            operation_key="operation-c",
        )
    assert count_charged_logical_calls(reopened, grant_id) == 1
    fresh = persist_grant(
        engine,
        research_fingerprint="manifest-2",
        source_request_id="approval-2",
        **{**fields, "max_logical_calls": 1, "max_transport_attempts": 1},
    )
    assert fresh != grant_id


def test_returned_not_sent_reservation_is_idempotent(tmp_path) -> None:
    from datetime import datetime, timezone

    from mo_api.services.report_budget import (
        activate_grant,
        count_charged_transports,
        persist_grant,
        record_transport_outcome,
        reserve_transport,
    )
    from sqlmodel import SQLModel

    engine = create_engine(
        f"sqlite:///{tmp_path / 'return.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    grant_id = persist_grant(
        engine,
        task_id="task-return",
        plan_version=1,
        research_fingerprint="manifest",
        interrupt_id=None,
        source_request_id="approval-return",
        mode="initial",
        max_logical_calls=1,
        max_transport_attempts=1,
        max_wall_seconds=30,
        acknowledge_unknown=False,
    )
    activate_grant(engine, grant_id, now)
    reserve_transport(engine, grant_id, "logical-1", "transport-1", now, operation_key="op")
    record_transport_outcome(engine, grant_id, "transport-1", "not_sent", now)
    record_transport_outcome(engine, grant_id, "transport-1", "not_sent", now)
    assert count_charged_transports(engine, grant_id) == 0
    reserve_transport(engine, grant_id, "logical-2", "transport-2", now, operation_key="op-2")
    assert count_charged_transports(engine, grant_id) == 1


def test_received_http_error_has_one_request_state() -> None:
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.services.report_generation_failure import (
        failure_for_model_kind,
        resolve_paid_failure,
    )

    ledger = ({"transport_attempt_id": "transport-1", "request_state": "response_recorded"},)
    rated = failure_for_model_kind(
        kind="rate_limit",
        code="MODEL_UPSTREAM_UNAVAILABLE",
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert rated.request_state == "response_recorded"
    resolved = resolve_paid_failure(
        ReaderReportPipelineError(rated.code, failure=rated, failure_code=rated.code),
        ledger,
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert resolved.request_state == "response_recorded"
    assert resolved.code != "MODEL_OUTCOME_UNKNOWN"
    later = resolve_paid_failure(
        ReaderReportPipelineError(
            "MODEL_OUTCOME_UNKNOWN",
            failure_code="MODEL_OUTCOME_UNKNOWN",
        ),
        ledger,
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert later.request_state == "response_recorded"
    assert later.code != "MODEL_OUTPUT_CONTRACT_INVALID"
    unknown_ledger = ({"transport_attempt_id": "transport-1", "request_state": "unknown"},)
    undetermined = resolve_paid_failure(
        ReaderReportPipelineError(
            rated.code,
            failure=failure_for_model_kind(
                kind="connection",
                code="MODEL_UPSTREAM_UNAVAILABLE",
                stage_name="section_write",
                section_key="method_comparison",
            ),
        ),
        unknown_ledger,
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert undetermined.request_state == "unknown"
    assert undetermined.request_state != "not_sent"


def test_storage_failure_after_a_recorded_response_stays_invariant() -> None:
    from sqlalchemy.exc import IntegrityError

    from mo_api.services.report_generation_failure import resolve_paid_failure

    failure = resolve_paid_failure(
        IntegrityError("INSERT", {}, Exception("constraint")),
        [{"transport_attempt_id": "t-1", "request_state": "response_recorded"}],
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert failure.request_state == "response_recorded"
    assert failure.category == "invariant"
    assert failure.retry_action == "operator_review"
    assert failure.code == "GENERATION_INTERNAL_ERROR"


def test_budget_refusal_keeps_a_charged_request_state(engine) -> None:
    """A later budget refusal follows the ledger. It does not rewrite a charged call."""
    from sqlmodel import Session

    from mo_api.services.reader_report_llm import ReaderReportStageError
    from mo_api.services.report_budget import (
        ReportBudgetExceeded,
        lookup_reservation_state,
        record_transport_attempt,
        try_reserve,
    )
    from mo_api.services.report_generation_failure import (
        boundary_failure_code,
        exception_failure_code,
        failure_for_budget,
        resolve_paid_failure,
        unknown_charge_pending,
    )
    from mo_api.tests.unit.test_reader_report_pipeline import (
        FakeStages,
        _pipeline,
        _seed_approved_context,
    )

    def charged(ledger):
        stage = ReaderReportStageError("report budget exhausted")
        stage.attach(
            failure_for_budget(
                stage_name="section_write",
                section_key="method_comparison",
            )
        )
        stage.__cause__ = ReportBudgetExceeded("later refusal")
        return resolve_paid_failure(
            stage,
            ledger,
            stage_name="section_write",
            section_key="method_comparison",
        )

    unknown = charged(
        (
            {"transport_attempt_id": "t-unknown", "request_state": "unknown"},
            {"transport_attempt_id": "t-later", "request_state": "not_sent"},
        )
    )
    assert unknown.request_state == "unknown"
    assert unknown.request_state != "not_sent"
    assert unknown.code == "GENERATION_INTERNAL_ERROR"
    assert "BUDGET_EXHAUSTED" in unknown.issue_codes
    assert boundary_failure_code(unknown) == "BUDGET_EXHAUSTED"
    assert exception_failure_code(unknown) == "GENERATION_INTERNAL_ERROR"
    assert should_automatically_resend(unknown) is False
    assert unknown_charge_pending(
        failure_code=unknown.code,
        failure_data={"request_state": unknown.request_state, "code": unknown.code},
    ) is True

    recorded = charged(
        ({"transport_attempt_id": "t-recorded", "request_state": "response_recorded"},)
    )
    assert recorded.request_state == "response_recorded"
    assert recorded.request_state != "not_sent"
    assert "BUDGET_EXHAUSTED" in recorded.issue_codes
    assert boundary_failure_code(recorded) == "BUDGET_EXHAUSTED"

    hidden = charged(
        (
            {"transport_attempt_id": "t-recorded", "request_state": "response_recorded"},
            {"transport_attempt_id": "t-later", "request_state": "unknown"},
        )
    )
    assert hidden.request_state == "unknown"
    assert hidden.request_state != "response_recorded"

    pure = resolve_paid_failure(
        ReportBudgetExceeded("report budget exhausted"),
        (),
        stage_name="section_write",
        section_key="method_comparison",
    )
    assert pure.request_state == "not_sent"
    assert "BUDGET_EXHAUSTED" in pure.issue_codes
    assert pure.code == "GENERATION_INTERNAL_ERROR"
    assert boundary_failure_code(pure) == "BUDGET_EXHAUSTED"
    assert unknown_charge_pending(
        failure_code=boundary_failure_code(pure),
        failure_data={"request_state": pure.request_state, "code": pure.code},
    ) is False

    operation_key = "budget-state"
    unknown_key = "section:method_comparison:unknown"
    recorded_key = "section:method_comparison:recorded"
    with Session(engine) as session:
        _seed_approved_context(session, task_id="budget-state")
        pipeline = _pipeline(
            session,
            FakeStages(),
            operation_key=operation_key,
            task_id="budget-state",
        )
        assert try_reserve(
            engine,
            operation_key=operation_key,
            stage_key=unknown_key,
            attempt=1,
            maximum=8,
        )
        record_transport_attempt(
            engine,
            operation_key=operation_key,
            logical_call_id="call-unknown",
            transport_attempt_id="saved-unknown",
            parent_call_id=None,
            request_state="unknown",
        )
        unknown_stage = ReaderReportStageError("report budget exhausted")
        unknown_stage.attach(
            failure_for_budget(
                stage_name="section_write",
                section_key="method_comparison",
            )
        )
        unknown_stage.__cause__ = ReportBudgetExceeded("later refusal")
        saved_unknown = pipeline._classify_paid_failure(
            stage_name="section_write",
            section_key="method_comparison",
            reservation_key=unknown_key,
            logical_call_id="call-unknown",
            exc=unknown_stage,
        )
        assert try_reserve(
            engine,
            operation_key=operation_key,
            stage_key=recorded_key,
            attempt=1,
            maximum=8,
        )
        record_transport_attempt(
            engine,
            operation_key=operation_key,
            logical_call_id="call-recorded",
            transport_attempt_id="saved-recorded",
            parent_call_id=None,
            request_state="response_recorded",
        )
        recorded_stage = ReaderReportStageError("report budget exhausted")
        recorded_stage.attach(
            failure_for_budget(
                stage_name="section_write",
                section_key="method_comparison",
            )
        )
        recorded_stage.__cause__ = ReportBudgetExceeded("later refusal")
        saved_recorded = pipeline._classify_paid_failure(
            stage_name="section_write",
            section_key="method_comparison",
            reservation_key=recorded_key,
            logical_call_id="call-recorded",
            exc=recorded_stage,
        )
    assert saved_unknown.request_state == "unknown"
    assert saved_unknown.request_state != "not_sent"
    assert lookup_reservation_state(
        engine,
        operation_key=operation_key,
        stage_key=unknown_key,
        attempt=1,
    ) == "unknown"
    assert saved_recorded.request_state == "response_recorded"
    assert lookup_reservation_state(
        engine,
        operation_key=operation_key,
        stage_key=recorded_key,
        attempt=1,
    ) == "response_recorded"


def test_stage_cache_key_is_stage_identity_of_the_sent_prompt_and_semantic_config(monkeypatch) -> None:
    """The hashed stage input is the prompt that is sent, plus non-secret config."""
    from mo_api.services.reader_report_prompts import (
        build_section_messages,
        sent_prompt_text,
    )
    from mo_api.services.report_generation_failure import stage_cache_key

    outline = {
        "central_question": "What does the evidence support?",
        "language": "en",
        "argument_thesis": "A bounded conclusion.",
        "learning_objectives": ["Read the evidence."],
        "chapter_plans": [
            {
                "section_key": "conclusion",
                "purpose": "State the conclusion chapter only.",
                "questions": ["What is concluded?"],
            },
            {
                "section_key": "method_comparison",
                "purpose": "UNRELATED-CHAPTER-TOKEN",
                "questions": ["How do methods differ?"],
            },
        ],
    }
    packet = {
        "section_key": "conclusion",
        "research_question": "What does the evidence support?",
        "evidence": [{"id": "e1", "excerpt": "the local method is documented"}],
    }
    sent = build_section_messages(outline, packet)
    text = sent_prompt_text(sent)
    assert text == "\n".join(message["content"] for message in sent.messages)
    assert "UNRELATED-CHAPTER-TOKEN" not in text
    assert "State the conclusion chapter only." in text
    profile = {
        "profile_id": "fast-profile",
        "provider": "fake",
        "model_name": "offline",
        "capabilities": {"text": True, "json_mode": True},
        "default_temperature": 0.0,
        "reasoning_effort": None,
    }
    recipe = {
        "id": "report.section",
        "role": "fast",
        "thinking": "off",
        "json_mode": True,
        "max_tokens": 4096,
        "timeout_seconds": None,
        "tool_calling": False,
    }
    captured: dict[str, object] = {}

    def _capture(facts):
        captured.clear()
        captured.update(facts)
        return stage_identity(facts)

    monkeypatch.setattr(
        "mo_api.services.report_stage_identity.stage_identity",
        _capture,
    )
    common = dict(
        task_id="task-1",
        plan_version=1,
        stage_name="section_write",
        section_key="conclusion",
        inputs=text,
        logical_route="report.section",
        prompt_version=sent.prompt_version,
        profile_id="fast-profile",
        profile_config=profile,
        recipe_config=recipe,
        reader_mode="legacy",
    )
    original = stage_cache_key(**common)
    assert captured["inputs"] == text
    assert captured["profile_config"] == profile
    assert captured["recipe_config"] == recipe
    assert captured.get("reader_mode") == "legacy"
    assert "retry_attempt" not in captured
    assert "api_key" not in captured
    assert original == stage_identity(captured)
    monkeypatch.undo()
    original = stage_cache_key(**common)
    assert original == stage_cache_key(**{**common, "attempt": 4})
    assert "sk-" not in original
    hotter = dict(profile)
    hotter["default_temperature"] = 0.7
    assert stage_cache_key(**{**common, "profile_config": hotter}) != original
    renamed = dict(profile)
    renamed["model_name"] = "offline-revised"
    assert stage_cache_key(**{**common, "profile_config": renamed}) != original
    changed_packet = {
        **packet,
        "evidence": [{"id": "e1", "excerpt": "a genuinely different evidence quote"}],
    }
    changed_text = sent_prompt_text(build_section_messages(outline, changed_packet))
    assert changed_text != text
    assert stage_cache_key(**{**common, "inputs": changed_text}) != original
    moved = {
        **outline,
        "chapter_plans": [
            outline["chapter_plans"][0],
            {
                "section_key": "method_comparison",
                "purpose": "A different unrelated chapter.",
                "questions": ["Still not this section."],
            },
        ],
    }
    reused = sent_prompt_text(build_section_messages(moved, packet))
    assert reused == text
    assert stage_cache_key(**{**common, "inputs": reused}) == original


def test_repeat_guard_allows_one_new_repair_per_approved_grant(tmp_path) -> None:
    """approve_retry must be honoured: a new grant may repair the same issue once.

    Mirrors ``section_repair_already_used`` (grant-scoped). Before, the outline
    guard was operation-wide, so a resumed run under a freshly approved retry
    grant hit RepeatedIssueBlocked without sending anything.
    """
    from sqlmodel import SQLModel

    from mo_api.services import report_budget
    from mo_api.storage import tables  # noqa: F401  (register tables)

    engine = create_engine(f"sqlite:///{tmp_path / 'grant-repair.sqlite'}")
    SQLModel.metadata.create_all(engine)
    fingerprint = "sha256:" + "c" * 64
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            INSERT INTO report_transport_ledger (
                ledger_id, operation_key, logical_call_id, transport_attempt_id,
                parent_call_id, request_state, issue_fingerprint, repair_strategy,
                grant_id, stage_key, created_at
            ) VALUES ('l1', 'op-g', 'outline', 't1', NULL, 'response_recorded',
                      ?, 'outline-local-repair', 'grant-initial', 'outline', '2026-10-09')
            """,
            (fingerprint,),
        )

    def check() -> None:
        assert_issue_repair_allowed(
            engine,
            operation_key="op-g",
            issue_fingerprint=fingerprint,
            repair_strategy="outline-local-repair",
        )

    # No grant scope: operation-wide, unchanged.
    with pytest.raises(RepeatedIssueBlocked):
        check()
    # Same grant that already paid for the repair: still blocked.
    token = report_budget._repair_scope.set((engine, "op-g", "grant-initial"))
    try:
        with pytest.raises(RepeatedIssueBlocked):
            check()
    finally:
        report_budget._repair_scope.reset(token)
    # A newly approved recovery grant: one repair is allowed again.
    token = report_budget._repair_scope.set((engine, "op-g", "grant-recovery"))
    try:
        check()
    finally:
        report_budget._repair_scope.reset(token)
