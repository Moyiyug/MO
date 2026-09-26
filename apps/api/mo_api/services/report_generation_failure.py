"""Safe failure classification. Time spent does not choose a category."""

from __future__ import annotations

import hashlib
import json

from ..models.report_support import FrozenDTO
from pydantic import Field
from typing import Literal

from ..models.report_v3 import CanonicalSectionKey


class GenerationFailure(FrozenDTO):
    code: Literal[
        "SUPPORT_PLAN_INVALID",
        "EVIDENCE_INSUFFICIENT",
        "RESEARCH_SCOPE_UNRESOLVED",
        "MODEL_OUTPUT_CONTRACT_INVALID",
        "MODEL_CONFIG_INVALID",
        "MODEL_RETRYABLE_FAILURE",
        "MODEL_OUTCOME_UNKNOWN",
        "CLAIM_ID_COLLISION",
        "EVIDENCE_REFERENCE_INVALID",
        "GENERATION_INTERNAL_ERROR",
        "UNKNOWN_LEGACY",
    ]
    category: Literal[
        "contract", "evidence", "format", "configuration", "transient", "ambiguous", "invariant"
    ]
    stage_name: str
    section_key: CanonicalSectionKey | None = None
    attempt: int = Field(ge=1)
    request_state: Literal["not_sent", "response_recorded", "unknown"]
    retry_action: Literal["none", "local_repair", "approved_retry", "replan", "operator_review"]
    issue_codes: tuple[str, ...] = ()


_SCHEMA_CODES = {
    "MODEL_OUTPUT_CONTRACT_INVALID": ("format", "response_recorded", "local_repair"),
    "SUPPORT_PLAN_INVALID": ("contract", "not_sent", "none"),
    "EVIDENCE_INSUFFICIENT": ("evidence", "not_sent", "none"),
    "RESEARCH_SCOPE_UNRESOLVED": ("evidence", "not_sent", "replan"),
    "MODEL_CONFIG_INVALID": ("configuration", "not_sent", "operator_review"),
    "CLAIM_ID_COLLISION": ("invariant", "not_sent", "none"),
    "EVIDENCE_REFERENCE_INVALID": ("invariant", "not_sent", "none"),
    "GENERATION_INTERNAL_ERROR": ("invariant", "unknown", "operator_review"),
}


def classify_generation_failure(
    *,
    stage_name: str,
    error_code: str,
    request_state: str,
    attempt: int = 1,
) -> GenerationFailure:
    """Map a safe error code and request state. A timeout is not a free resend."""
    if error_code in {"timeout", "MODEL_TIMEOUT"} or request_state == "unknown":
        return classify_transport_failure(
            stage_name=stage_name, request_state="unknown", attempt=attempt
        )
    if error_code in _SCHEMA_CODES:
        category, mapped_state, action = _SCHEMA_CODES[error_code]
        state = request_state if request_state in {"not_sent", "response_recorded", "unknown"} else mapped_state
        if state == "unknown":
            return classify_transport_failure(
                stage_name=stage_name, request_state="unknown", attempt=attempt
            )
        return GenerationFailure(
            code=error_code,  # type: ignore[arg-type]
            category=category,  # type: ignore[arg-type]
            stage_name=stage_name,
            attempt=attempt,
            request_state=state,  # type: ignore[arg-type]
            retry_action=action,  # type: ignore[arg-type]
        )
    return classify_transport_failure(
        stage_name=stage_name, request_state=request_state, attempt=attempt
    )


def stage_cache_key(
    *,
    task_id: str,
    plan_version: int,
    stage_name: str,
    section_key: str | None,
    inputs: object,
    logical_route: str,
    prompt_version: str,
    profile_id: str,
    contract_fingerprint: str | None = None,
    support_ids: tuple[str, ...] = (),
    directive: str | None = None,
    attempt: int = 1,
) -> str:
    """Cache identity includes contract and validator digests, never a secret."""
    from ..services.report_reader_mode import POLICY_VERSION, VALIDATOR_VERSION

    profile_digest = _stable_hash({"profile_id": profile_id})
    return _stable_hash(
        {
            "task_id": task_id,
            "approved_plan_version": plan_version,
            "stage_name": stage_name,
            "section_key": section_key,
            "consumed_support_ids": list(support_ids),
            "contract_fingerprint": contract_fingerprint,
            "schema_version": "reader-support-v2",
            "policy_version": POLICY_VERSION,
            "validator_version": VALIDATOR_VERSION,
            "builder_version": "artifact-builder-v3",
            "prompt_hash": prompt_version,
            "recipe_digest": _stable_hash({"route": logical_route}),
            "profile_config_digest": profile_digest,
            "bounded_revision_directive": directive,
            "retry_attempt": attempt,
            "logical_route": logical_route,
            "inputs": inputs,
        }
    )


def _stable_hash(value: object) -> str:
    raw = json.dumps(
        value,
        default=lambda item: (
            item.model_dump(mode="json") if hasattr(item, "model_dump") else str(item)
        ),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def classify_model_exchange(
    *,
    stage_name: str,
    sent: bool,
    body_received: bool,
    contract_valid: bool,
    configuration_error: bool,
    attempt: int = 1,
) -> GenerationFailure:
    """Classify from send and body facts. Wording and elapsed time are not inputs."""
    if configuration_error and not sent:
        return GenerationFailure(
            code="MODEL_CONFIG_INVALID",
            category="configuration",
            stage_name=stage_name,
            attempt=attempt,
            request_state="not_sent",
            retry_action="operator_review",
        )
    if sent and not body_received:
        return GenerationFailure(
            code="MODEL_OUTCOME_UNKNOWN",
            category="ambiguous",
            stage_name=stage_name,
            attempt=attempt,
            request_state="unknown",
            retry_action="approved_retry",
        )
    if body_received and not contract_valid:
        return GenerationFailure(
            code="MODEL_OUTPUT_CONTRACT_INVALID",
            category="format",
            stage_name=stage_name,
            attempt=attempt,
            request_state="response_recorded",
            retry_action="local_repair",
        )
    return GenerationFailure(
        code="MODEL_OUTPUT_CONTRACT_INVALID",
        category="format",
        stage_name=stage_name,
        attempt=attempt,
        request_state="response_recorded",
        retry_action="none",
    )


def classify_transport_failure(*, stage_name: str, request_state: str, attempt: int = 1) -> GenerationFailure:
    if request_state == "unknown":
        return GenerationFailure(
            code="MODEL_OUTCOME_UNKNOWN",
            category="ambiguous",
            stage_name=stage_name,
            attempt=attempt,
            request_state="unknown",
            retry_action="approved_retry",
        )
    if request_state == "not_sent":
        return GenerationFailure(
            code="MODEL_RETRYABLE_FAILURE",
            category="transient",
            stage_name=stage_name,
            attempt=attempt,
            request_state="not_sent",
            retry_action="approved_retry",
        )
    return GenerationFailure(
        code="MODEL_OUTPUT_CONTRACT_INVALID",
        category="format",
        stage_name=stage_name,
        attempt=attempt,
        request_state="response_recorded",
        retry_action="local_repair",
    )


def should_automatically_resend(failure: GenerationFailure) -> bool:
    """A proven unsent attempt may be called again. An unknown outcome may not."""
    if failure.request_state == "unknown":
        return False
    if failure.code in {"UNKNOWN_LEGACY", "MODEL_OUTCOME_UNKNOWN"}:
        return False
    return failure.request_state == "not_sent"


def version_bump_authorizes_paid_call(*, previous_request_state: str, version_changed: bool) -> bool:
    del version_changed
    if previous_request_state == "unknown":
        return False
    return False
