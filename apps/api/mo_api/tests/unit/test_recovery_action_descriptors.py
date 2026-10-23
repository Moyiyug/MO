"""Action descriptors follow the server recovery checks."""

from __future__ import annotations

import pytest

from mo_api.services import decision_token
from mo_api.services.decision_token import verify
from mo_api.services.report_operation_close import (
    CHARGE_ACK_MESSAGE,
    DEFAULT_RECOVERY_BUDGET,
    recovery_action_descriptors,
    recovery_allowed_actions,
)


class _Settings:
    decision_token_secret = "unit-test-decision-secret"


@pytest.fixture(autouse=True)
def _fixed_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    decision_token._secret.cache_clear()
    monkeypatch.setattr("mo_api.config.get_settings", lambda: _Settings())
    yield
    decision_token._secret.cache_clear()


def _descriptors(failure_code: str, failure_data: dict):
    actions, ack = recovery_allowed_actions(failure_code=failure_code, failure_data=failure_data)
    descriptors = recovery_action_descriptors(
        task_id="task-1",
        interrupt_id="interrupt-1",
        plan_version=4,
        input_fingerprint="fingerprint",
        actions=actions,
        requires_ack=ack,
    )
    return actions, ack, descriptors


def test_descriptor_requires_match_server_checks() -> None:
    cases = [
        ("EMPTY_SUPPORT_PACKET", {"issue_codes": ["EMPTY_SUPPORT_PACKET"]}, False),
        ("EVIDENCE_INSUFFICIENT", {}, False),
        ("BUDGET_EXHAUSTED", {"issue_codes": ["BUDGET_EXHAUSTED"], "request_state": "unknown"}, True),
        ("MODEL_OUTPUT_CONTRACT_INVALID", {}, False),
        ("OPERATOR_REVIEW", {}, False),
        ("MODEL_OUTCOME_UNKNOWN", {}, True),
    ]
    for code, data, expect_ack in cases:
        actions, ack, descriptors = _descriptors(code, data)
        assert ack is expect_ack
        assert [item.action for item in descriptors] == actions
        for item in descriptors:
            claims = verify(item.decision_token)
            assert claims.action == item.action
            assert claims.task_id == "task-1"
            assert claims.interrupt_id == "interrupt-1"
            assert claims.plan_version == 4
            assert claims.input_fingerprint == "fingerprint"
            paid = item.action in {"approve_retry", "choose_bounded_report"}
            if paid:
                assert "budget" in item.requires
                assert item.suggested_budget is not None
                assert item.suggested_budget.model_dump() == DEFAULT_RECOVERY_BUDGET
            else:
                assert "budget" not in item.requires
                assert item.suggested_budget is None
            if paid and ack:
                assert "charge_ack" in item.requires
                assert item.charge_ack_message == CHARGE_ACK_MESSAGE
            else:
                assert "charge_ack" not in item.requires
                assert item.charge_ack_message is None


def test_default_recovery_budget_covers_a_whole_report_rewrite():
    # a fresh report uses ~12 logical calls; the old 2-call grant left recovered reports as templates
    assert DEFAULT_RECOVERY_BUDGET["max_logical_calls"] >= 12
    assert DEFAULT_RECOVERY_BUDGET["max_transport_attempts"] >= DEFAULT_RECOVERY_BUDGET["max_logical_calls"]
    assert DEFAULT_RECOVERY_BUDGET["max_wall_seconds"] >= 600
