"""Turn a signed decision token into an existing recovery decision."""

from __future__ import annotations

import hashlib

from sqlmodel import Session

from ..models.decision import DecisionRequest
from ..models.problem import ProblemError
from ..models.report_recovery import ReportRecoveryDecision, ReportRecoveryRequest
from . import decision_token
from .report_recovery_service import ReportRecoveryError, ReportRecoveryService

_RECOVERY_TO_PROBLEM = {
    "RECOVERY_NOT_FOUND": (404, "恢复请求不存在或已结束"),
    "RECOVERY_BUDGET_REQUIRED": (428, "该动作需要预算"),
    "RECOVERY_ACK_REQUIRED": (428, "该动作需要确认可能的重复扣费"),
    "RECOVERY_CONFLICT": (409, "恢复状态已变化，请刷新后重试"),
    "RECOVERY_NOT_AVAILABLE": (409, "当前不能执行该动作"),
}
_REQUIRED_INPUTS = {
    "RECOVERY_BUDGET_REQUIRED": ["budget"],
    "RECOVERY_ACK_REQUIRED": ["charge_ack"],
}


def idempotency_key_for(body: DecisionRequest) -> str:
    if body.idempotency_key:
        return body.idempotency_key
    digest = hashlib.sha256(body.decision_token.encode()).hexdigest()[:32]
    return "decision-" + digest


def decide(session: Session, task_id: str, body: DecisionRequest) -> ReportRecoveryDecision:
    try:
        claims = decision_token.verify(body.decision_token)
    except decision_token.DecisionTokenError as exc:
        raise ProblemError(409, exc.code, "决策令牌无效或已过期，请刷新后重试") from None
    if claims.task_id != task_id or claims.action != body.action:
        raise ProblemError(409, "TOKEN_ACTION_MISMATCH", "决策令牌与任务或动作不匹配")
    key = idempotency_key_for(body)
    request = ReportRecoveryRequest(
        interrupt_id=claims.interrupt_id,
        idempotency_key=key,
        expected_plan_version=claims.plan_version,
        expected_manifest_fingerprint=claims.input_fingerprint,
        action=body.action,
        approved_budget=body.budget,
        acknowledge_possible_duplicate_charge=body.charge_ack,
    )
    try:
        return ReportRecoveryService(session).decide(task_id, request)
    except ReportRecoveryError as exc:
        status, title = _RECOVERY_TO_PROBLEM.get(exc.code, (exc.status_code, "恢复决定被拒绝"))
        raise ProblemError(
            status,
            exc.code,
            title,
            required_inputs=_REQUIRED_INPUTS.get(exc.code),
        ) from None
