"""An empty model account / rejected key is a distinct, non-retryable failure on every surface."""

from __future__ import annotations

import pytest

from mo_api.adapters.model_gateway.gateway import (
    ModelCallError,
    ModelCallFailureKind,
    account_error_code,
)


def _quota() -> ModelCallError:
    return ModelCallError(kind=ModelCallFailureKind.REQUEST, code="MODEL_QUOTA_EXHAUSTED")


def test_account_code_is_found_through_wrapping_exceptions() -> None:
    try:
        try:
            raise _quota()
        except ModelCallError as inner:
            raise RuntimeError("stage failed") from inner
    except RuntimeError as outer:
        assert account_error_code(outer) == "MODEL_QUOTA_EXHAUSTED"
    assert account_error_code(RuntimeError("x")) is None
    assert account_error_code(ModelCallError(kind=ModelCallFailureKind.TIMEOUT)) is None


def test_agent_chat_shows_the_balance_message_and_does_not_offer_retry() -> None:
    from mo_api.services.agent_failure_presentation import failure_presentation

    shown = failure_presentation("turn", "MODEL_QUOTA_EXHAUSTED")
    assert "模型账户余额不足，请充值后重试" in shown.message
    assert shown.retryable is False


def test_report_failure_keeps_the_account_reason_and_offers_no_transient_retry() -> None:
    from mo_api.services.report_generation_failure import (
        boundary_failure_code,
        failure_data_payload,
        failure_for_model_kind,
        resolve_paid_failure,
    )
    from mo_api.services.report_operation_close import recovery_allowed_actions
    from mo_api.services.report_progress import account_failure_copy, next_action_for_failure

    failure = failure_for_model_kind(kind="request", code="MODEL_QUOTA_EXHAUSTED", stage_name="outline_candidate")
    assert failure.code != "MODEL_RETRYABLE_FAILURE"
    assert failure.retry_action == "none"
    assert boundary_failure_code(failure) == "MODEL_QUOTA_EXHAUSTED"

    class StageError(Exception):
        pass

    error = StageError("stage")
    error.failure = failure  # type: ignore[attr-defined]
    resolved = resolve_paid_failure(
        error,
        [{"request_state": "unknown", "transport_attempt_id": "t1"}],
        stage_name="outline_candidate",
        section_key=None,
    )
    assert boundary_failure_code(resolved) == "MODEL_QUOTA_EXHAUSTED"
    assert resolved.code != "MODEL_OUTCOME_UNKNOWN"

    actions, ack = recovery_allowed_actions(
        failure_code="MODEL_QUOTA_EXHAUSTED", failure_data=failure_data_payload(resolved)
    )
    assert ack is False
    assert "choose_bounded_report" not in actions and "request_replan" not in actions
    message, next_action = account_failure_copy("MODEL_QUOTA_EXHAUSTED")
    assert "模型账户余额不足，请充值后重试" in message
    assert next_action_for_failure("MODEL_QUOTA_EXHAUSTED") == next_action


def test_agent_regeneration_tool_names_the_balance_problem() -> None:
    from mo_api.services.report_v3_regeneration import _specific_generation_failure

    try:
        try:
            raise _quota()
        except ModelCallError as inner:
            raise RuntimeError("pipeline") from inner
    except RuntimeError as outer:
        specific = _specific_generation_failure(outer)
    assert specific is not None
    assert specific.code == "MODEL_QUOTA_EXHAUSTED"
    assert "模型账户余额不足" in specific.message


def test_agent_does_not_propose_another_paid_step_after_an_account_stop() -> None:
    from types import SimpleNamespace

    from mo_api.agents.runtime import regeneration_retry_refusal

    prior = [
        SimpleNamespace(
            id="c1", tool_name="research_read.scout_papers", error_code="MODEL_QUOTA_EXHAUSTED",
            arguments={"task_id": "t"},
        )
    ]
    refusal = regeneration_retry_refusal(
        prior,
        current_call_id="c2",
        tool_name="report_manage.request_regeneration",
        arguments={"task_id": "t", "target_kind": "section", "target_key": "conclusion"},
        content=None,
        requires_approval=True,
    )
    assert refusal is not None and refusal.code == "MODEL_QUOTA_EXHAUSTED"
    assert refusal.retryable is False


def test_studio_and_call_path_do_not_retry_and_show_the_balance_message() -> None:
    from mo_api.services.notebook_studio import _account_copy, _transient

    assert _transient(_quota()) is False
    assert _account_copy(_quota()) == "模型账户余额不足，请充值后重试。"
    assert _account_copy(ModelCallError(kind=ModelCallFailureKind.TIMEOUT)) is None


@pytest.mark.asyncio
async def test_optional_report_stages_do_not_hide_an_empty_account() -> None:
    from mo_api.services.reader_report_pipeline import _reraise_account_failure

    _reraise_account_failure(RuntimeError("table fill hiccup"))  # swallowed as before
    with pytest.raises(ModelCallError):
        _reraise_account_failure(_quota())


def test_full_regeneration_budget_scales_with_sections_and_is_capped() -> None:
    from mo_api.services.report_regeneration_plan import (
        REGEN_MAX_LOGICAL_CALLS,
        REGEN_MAX_TRANSPORT_ATTEMPTS,
        REGEN_MAX_WALL_SECONDS,
        regeneration_budget,
    )

    full = regeneration_budget(8, full=True)
    # A measured normal full regeneration of 8 chapters used 12 logical calls.
    assert full.max_logical_calls >= 20
    assert full.max_transport_attempts >= full.max_logical_calls
    assert full.max_wall_seconds >= 900
    section = regeneration_budget(1, full=False)
    assert 5 <= section.max_logical_calls < full.max_logical_calls
    huge = regeneration_budget(500, full=True)
    assert huge.max_logical_calls == REGEN_MAX_LOGICAL_CALLS
    assert huge.max_transport_attempts == REGEN_MAX_TRANSPORT_ATTEMPTS
    assert huge.max_wall_seconds == REGEN_MAX_WALL_SECONDS
    assert regeneration_budget(0, full=False).max_logical_calls >= 1
