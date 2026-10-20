"""Safe failure classification. Time spent does not choose a category."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import Field, field_validator, model_validator

from ..models.report_support import FrozenDTO
from ..models.report_v3 import CANONICAL_SECTION_KEYS, CanonicalSectionKey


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
    schema_locations: tuple[tuple[str | int, ...], ...] = ()
    issue_fingerprint: str = ""
    logical_call_id: str | None = None
    transport_attempt_ids: tuple[str, ...] = ()
    local_repair_used: bool = False

    @field_validator("issue_codes")
    @classmethod
    def _safe_issue_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        kept: list[str] = []
        for item in value:
            if isinstance(item, str) and _SAFE_ISSUE_CODE.fullmatch(item):
                kept.append(item)
        return tuple(kept)

    @field_validator("schema_locations", mode="before")
    @classmethod
    def _safe_locations(cls, value: object) -> tuple[tuple[str | int, ...], ...]:
        if not value:
            return ()
        safe: list[tuple[str | int, ...]] = []
        for location in value:  # type: ignore[union-attr]
            if not isinstance(location, (list, tuple)):
                continue
            parts: list[str | int] = []
            for segment in location:
                if isinstance(segment, bool) or (
                    isinstance(segment, int) and segment < 0
                ):
                    break
                if isinstance(segment, int):
                    parts.append(segment)
                elif isinstance(segment, str) and _SAFE_FIELD.fullmatch(segment):
                    parts.append(segment)
                else:
                    break
            else:
                safe.append(tuple(parts))
        return tuple(safe)

    @model_validator(mode="after")
    def _fill_issue_fingerprint(self) -> GenerationFailure:
        if not self.issue_fingerprint:
            object.__setattr__(self, "issue_fingerprint", _issue_fingerprint(self))
        return self


def failure_for_validation(issue_codes: Sequence[str], *, stage_name="deterministic_validation") -> GenerationFailure:
    """A local evidence gate has no in-flight model request of its own."""
    return GenerationFailure(code="MODEL_OUTPUT_CONTRACT_INVALID", category="evidence",
        stage_name=stage_name, attempt=1, request_state="not_sent", retry_action="approved_retry",
        issue_codes=tuple(dict.fromkeys(issue_codes)))


ACCOUNT_FAILURE_CODES = frozenset({"MODEL_QUOTA_EXHAUSTED", "MODEL_AUTH_FAILED"})
_SAFE_ISSUE_CODE = re.compile(r"\A[A-Z][A-Z0-9_]{2,63}\Z")
_SAFE_FIELD = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")
_SHA = re.compile(r"\Asha256:[0-9a-f]{64}\Z")
SAFE_ISSUE_CODES = (
    "EMPTY_SUPPORT_PACKET",
    "REQUIREMENT_UNSATISFIED",
    "DUPLICATE_JSON_KEY",
    "SCHEMA_INVALID",
    "BINDING_INVALID",
    "BUDGET_EXHAUSTED",
)
_PAYLOAD_KEYS = (
    "code",
    "category",
    "stage_name",
    "section_key",
    "attempt",
    "request_state",
    "retry_action",
    "issue_codes",
    "schema_locations",
    "issue_fingerprint",
    "logical_call_id",
    "transport_attempt_ids",
    "local_repair_used",
    "stage_id",
    "response_arrived",
    "finish_reason",
    "token_usage",
)
_SAFE_FINISH = {"stop", "length", "max_tokens", "content_filter", "tool_calls", "function_call"}
_STORAGE_ERRORS = {
    "IntegrityError",
    "OperationalError",
    "SnapshotVersionConflict",
    "ReportGenerationStageAmbiguous",
}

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
    profile_config: dict[str, object] | None = None,
    recipe_config: dict[str, object] | None = None,
    reader_mode: str | None = None,
) -> str:
    """Content identity for one stage. attempt_number is stored separately."""
    from ..services.report_reader_mode import POLICY_VERSION, VALIDATOR_VERSION
    from ..services.report_stage_identity import stage_identity

    # attempt_number is a durable column, not part of the reusable content key.
    _ = attempt
    facts: dict[str, object] = {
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
        "logical_route": logical_route,
        "recipe_config": recipe_config if recipe_config is not None else {"route": logical_route},
        "profile_id": profile_id,
        "profile_config": (
            profile_config if profile_config is not None else {"profile_id": profile_id}
        ),
        "bounded_revision_directive": directive,
        "inputs": inputs,
    }
    if reader_mode is not None:
        facts["reader_mode"] = reader_mode
    return stage_identity(facts)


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
    if failure.retry_action in {"none", "operator_review", "replan"}:
        return False
    if "BUDGET_EXHAUSTED" in failure.issue_codes:
        return False
    if any(
        code in {"EMPTY_SUPPORT_PACKET", "REQUIREMENT_UNSATISFIED"}
        for code in failure.issue_codes
    ):
        return False
    return failure.request_state == "not_sent"


def version_bump_authorizes_paid_call(*, previous_request_state: str, version_changed: bool) -> bool:
    del version_changed
    if previous_request_state == "unknown":
        return False
    return False


def _issue_fingerprint(failure: GenerationFailure) -> str:
    return _stable_hash(
        {
            "code": failure.code,
            "stage_name": failure.stage_name,
            "section_key": failure.section_key,
            "issue_codes": list(failure.issue_codes),
            "schema_locations": [list(item) for item in failure.schema_locations],
            "strategy": failure.retry_action,
        }
    )


def retarget_failure(failure: GenerationFailure, **updates: object) -> GenerationFailure:
    """Copy a failure and refresh the issue fingerprint after an identity change."""
    changed = failure.model_copy(update={**updates, "issue_fingerprint": ""})
    return changed.model_copy(update={"issue_fingerprint": _issue_fingerprint(changed)})


def _walk_causes(exc: BaseException):
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__


def failure_for_unwritable(
    subcode: str,
    *,
    stage_name: str,
    section_key: CanonicalSectionKey | None = None,
    attempt: int = 1,
) -> GenerationFailure:
    """Map a pre-send support refusal. The public code is not an unknown charge."""
    from .report_chapter_support import UNWRITABLE_RECOVERY_CODES

    public = UNWRITABLE_RECOVERY_CODES[subcode]
    category = "evidence" if public == "EVIDENCE_INSUFFICIENT" else "contract"
    action = "replan" if subcode == "REQUIREMENT_UNSATISFIED" else "none"
    return GenerationFailure(
        code=public,  # type: ignore[arg-type]
        category=category,  # type: ignore[arg-type]
        stage_name=stage_name,
        section_key=section_key,
        attempt=attempt,
        request_state="not_sent",
        retry_action=action,  # type: ignore[arg-type]
        issue_codes=(subcode,),
    )


def _budget_request_state(
    ledger_state: str | None,
) -> Literal["not_sent", "response_recorded", "unknown"]:
    """A later refusal follows the logical call. It does not rewrite a charged state."""
    if ledger_state == "unknown":
        return "unknown"
    if ledger_state == "response_recorded":
        return "response_recorded"
    return "not_sent"


def failure_for_budget(
    *,
    stage_name: str,
    section_key: CanonicalSectionKey | None = None,
    attempt: int = 1,
    request_state: Literal["not_sent", "response_recorded", "unknown"] = "not_sent",
) -> GenerationFailure:
    """Budget refusal keeps BUDGET_EXHAUSTED. The public code stays internal.

    A refusal before any send is not_sent. An already charged unknown or
    recorded response is not rewritten to not_sent.
    """
    return GenerationFailure(
        code="GENERATION_INTERNAL_ERROR",
        category="invariant",
        stage_name=stage_name,
        section_key=section_key,
        attempt=attempt,
        request_state=request_state,
        retry_action="approved_retry" if request_state == "unknown" else "operator_review",
        issue_codes=("BUDGET_EXHAUSTED",),
    )


def failure_for_output(
    *,
    stage_name: str,
    section_key: CanonicalSectionKey | None = None,
    attempt: int = 1,
    issue_codes: tuple[str, ...] = (),
    schema_locations: tuple[tuple[str | int, ...], ...] = (),
    local_repair_used: bool = False,
) -> GenerationFailure:
    """A received body failed JSON, schema, or binding checks."""
    return GenerationFailure(
        code="MODEL_OUTPUT_CONTRACT_INVALID",
        category="format",
        stage_name=stage_name,
        section_key=section_key,
        attempt=attempt,
        request_state="response_recorded",
        retry_action="approved_retry" if local_repair_used else "local_repair",
        issue_codes=issue_codes,
        schema_locations=schema_locations,
        local_repair_used=local_repair_used,
    )


def failure_for_model_kind(
    *,
    kind: str,
    code: str,
    stage_name: str,
    section_key: CanonicalSectionKey | None = None,
    attempt: int = 1,
    local_repair_used: bool = False,
) -> GenerationFailure:
    """Classify a provider failure. retryable=True is not not_sent."""
    if code in ACCOUNT_FAILURE_CODES:
        # No balance / rejected key: the provider answered, nothing a retry can fix until the
        # user acts. Kept as its own issue so recovery shows the real reason.
        return GenerationFailure(
            code="MODEL_CONFIG_INVALID",
            category="configuration",
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            request_state="response_recorded",
            retry_action="none",
            issue_codes=(code,),
            local_repair_used=local_repair_used,
        )
    if kind == "timeout" or code in {"timeout", "MODEL_TIMEOUT"}:
        return classify_transport_failure(
            stage_name=stage_name, request_state="unknown", attempt=attempt
        ).model_copy(update={"section_key": section_key})
    if kind in {"empty_response", "output_limit"}:
        return failure_for_output(
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            issue_codes=("SCHEMA_INVALID",),
            local_repair_used=local_repair_used,
        )
    if kind in {"request", "rate_limit", "provider"}:
        # An HTTP error response arrived. retryable does not make that not_sent or unknown.
        return GenerationFailure(
            code="MODEL_RETRYABLE_FAILURE",
            category="transient",
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            request_state="response_recorded",
            retry_action="approved_retry",
            local_repair_used=local_repair_used,
        )
    return classify_transport_failure(
        stage_name=stage_name, request_state="unknown", attempt=attempt
    ).model_copy(update={"section_key": section_key, "local_repair_used": local_repair_used})


def failure_for_configuration(
    *,
    stage_name: str,
    section_key: CanonicalSectionKey | None = None,
    attempt: int = 1,
) -> GenerationFailure:
    return GenerationFailure(
        code="MODEL_CONFIG_INVALID",
        category="configuration",
        stage_name=stage_name,
        section_key=section_key,
        attempt=attempt,
        request_state="not_sent",
        retry_action="operator_review",
    )


def exception_failure_code(failure: GenerationFailure) -> str:
    """Project the compatibility code. Unwritable subcodes stay on the exception."""
    from .report_chapter_support import UNWRITABLE_RECOVERY_CODES

    for issue in failure.issue_codes:
        if issue in UNWRITABLE_RECOVERY_CODES:
            return issue
    preserved = _preserved_issue(failure)
    if preserved is not None:
        return preserved
    return failure.code


def boundary_failure_code(failure: GenerationFailure) -> str:
    """Public recovery code. Empty support is evidence, not an internal error."""
    from .report_chapter_support import UNWRITABLE_RECOVERY_CODES

    for issue in failure.issue_codes:
        if issue in UNWRITABLE_RECOVERY_CODES:
            return UNWRITABLE_RECOVERY_CODES[issue]
    if "BUDGET_EXHAUSTED" in failure.issue_codes:
        return "BUDGET_EXHAUSTED"
    preserved = _preserved_issue(failure)
    if preserved is not None:
        return preserved
    return failure.code


def unknown_charge_pending(*, failure_code: str | None, failure_data: Mapping[str, object] | None) -> bool:
    """Ack follows the stored request state. A hidden button is not the check."""
    data = failure_data or {}
    state = data.get("request_state") if isinstance(data, Mapping) else None
    if state == "unknown":
        return True
    if state in {"not_sent", "response_recorded"}:
        return False
    return failure_code in {"MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY"}


def recovery_manifest_fingerprint(
    *,
    task_id: str,
    plan_version: int,
    stage_name: str,
    section_key: str | None,
    input_fingerprint: str,
    issue_fingerprint: str,
    strategy: str,
    request_state: str,
) -> str:
    """A new stage, section, input, issue, or strategy cannot reuse the old approval."""
    from .report_context import source_fingerprint

    return source_fingerprint(
        {
            "task_id": task_id,
            "plan_version": plan_version,
            "stage_name": stage_name,
            "section_key": section_key,
            "input_fingerprint": input_fingerprint,
            "issue_fingerprint": issue_fingerprint,
            "strategy": strategy,
            "request_state": request_state,
        }
    )


def _locations_from_diagnostics(items: object) -> tuple[tuple[str | int, ...], ...]:
    if not isinstance(items, (list, tuple)):
        return ()
    locations: list[tuple[str | int, ...]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        location = item.get("location")
        if isinstance(location, (list, tuple)):
            locations.append(tuple(location))
    return tuple(locations)


# Codes that are diagnostics inside a public failure, not the boundary code themselves.
_DIAGNOSTIC_ISSUE_CODES = frozenset({
    "DUPLICATE_JSON_KEY",
    "SCHEMA_INVALID",
    "BINDING_INVALID",
    "BUDGET_EXHAUSTED",
    "EMPTY_SUPPORT_PACKET",
    "REQUIREMENT_UNSATISFIED",
})
# Raised before a provider call. They are not an unknown charge.
_NO_SEND_CODES = frozenset({
    "V2_PACKET_MISSING",
    "OPERATOR_REVIEW",
    "SUPPORT_PLAN_INVALID",
    "MODEL_CONFIG_INVALID",
    "EMPTY_SUPPORT_PACKET",
    "REQUIREMENT_UNSATISFIED",
    "RESEARCH_QUESTION_UNSATISFIED",
    "APPROVED_OBJECT_COVERAGE_GAP",
    "RESEARCH_SCOPE_UNRESOLVED",
    "EVIDENCE_INSUFFICIENT",
})
_TRANSPORT_CODES = frozenset({
    "MODEL_RETRYABLE_FAILURE",
    "MODEL_OUTCOME_UNKNOWN",
    "UNKNOWN_LEGACY",
})


def _preserved_issue(failure: GenerationFailure) -> str | None:
    for issue in failure.issue_codes:
        if issue in _DIAGNOSTIC_ISSUE_CODES or issue == failure.code:
            continue
        if _SAFE_ISSUE_CODE.fullmatch(issue):
            return issue
    return None


def _is_pre_send_failure(failure: GenerationFailure) -> bool:
    if "BUDGET_EXHAUSTED" in failure.issue_codes and failure.request_state == "not_sent":
        return True
    if any(code in _NO_SEND_CODES for code in failure.issue_codes):
        return True
    return (
        failure.request_state == "not_sent"
        and failure.retry_action in {"none", "operator_review", "replan"}
        and failure.code in _NO_SEND_CODES
    )


def failure_for_named_code(
    code: str,
    *,
    stage_name: str,
    section_key: CanonicalSectionKey | None = None,
    attempt: int = 1,
    ledger_state: str | None = None,
) -> GenerationFailure | None:
    """Keep an explicit failure code. A pre-send code is not an unknown charge."""
    if not isinstance(code, str) or _SAFE_ISSUE_CODE.fullmatch(code) is None:
        return None
    if code in {"EMPTY_SUPPORT_PACKET", "REQUIREMENT_UNSATISFIED"}:
        return failure_for_unwritable(
            code, stage_name=stage_name, section_key=section_key, attempt=attempt
        )
    if code in _TRANSPORT_CODES:
        if ledger_state == "response_recorded":
            return GenerationFailure(
                code="MODEL_RETRYABLE_FAILURE",
                category="transient",
                stage_name=stage_name,
                section_key=section_key,
                attempt=attempt,
                request_state="response_recorded",
                retry_action="approved_retry",
            )
        if ledger_state == "not_sent" and code == "MODEL_RETRYABLE_FAILURE":
            return classify_transport_failure(
                stage_name=stage_name, request_state="not_sent", attempt=attempt
            ).model_copy(update={"section_key": section_key})
        failure = classify_transport_failure(
            stage_name=stage_name, request_state="unknown", attempt=attempt
        )
        if section_key is not None:
            failure = failure.model_copy(update={"section_key": section_key})
        return failure
    if code in _SCHEMA_CODES and code not in _NO_SEND_CODES:
        state = ledger_state if ledger_state in {"not_sent", "response_recorded", "unknown"} else None
        if state is None:
            state = _SCHEMA_CODES[code][1]
        failure = classify_generation_failure(
            stage_name=stage_name,
            error_code=code,
            request_state=str(state),
            attempt=attempt,
        )
        if section_key is not None and failure.section_key is None:
            failure = failure.model_copy(update={"section_key": section_key})
        return failure
    pre_send = code in _NO_SEND_CODES
    if pre_send:
        state = "not_sent"
        action = "operator_review" if code in {"OPERATOR_REVIEW", "MODEL_CONFIG_INVALID"} else "none"
        if code in _SCHEMA_CODES:
            category, _mapped_state, _mapped_action = _SCHEMA_CODES[code]
            public = code
        elif code == "OPERATOR_REVIEW":
            category = "invariant"
            public = "GENERATION_INTERNAL_ERROR"
        else:
            category = "contract"
            public = "SUPPORT_PLAN_INVALID"
    elif ledger_state == "unknown":
        state = "unknown"
        action = "approved_retry"
        category = "ambiguous"
        public = "MODEL_OUTCOME_UNKNOWN"
    elif ledger_state == "not_sent":
        state = "not_sent"
        action = "none"
        category = "contract"
        public = "SUPPORT_PLAN_INVALID"
    else:
        # A review of work already returned, or no ledger yet. Not an unknown send.
        state = "response_recorded"
        action = "operator_review"
        category = "invariant"
        public = "GENERATION_INTERNAL_ERROR"
    failure = GenerationFailure(
        code=public,  # type: ignore[arg-type]
        category=category,  # type: ignore[arg-type]
        stage_name=stage_name,
        section_key=section_key,
        attempt=attempt,
        request_state=state,  # type: ignore[arg-type]
        retry_action=action,  # type: ignore[arg-type]
        issue_codes=() if code == public else (code,),
    )
    return failure


def _unwritable_subcode(exc: BaseException) -> str | None:
    from .report_chapter_support import UNWRITABLE_RECOVERY_CODES

    for current in _walk_causes(exc):
        for name in ("code", "failure_code"):
            code = getattr(current, name, None)
            if code in UNWRITABLE_RECOVERY_CODES:
                return str(code)
    return None


def _explicit_failure(
    exc: BaseException,
    *,
    stage_name: str,
    section_key,
    attempt: int,
    ledger_state: str | None = None,
) -> GenerationFailure | None:
    for current in _walk_causes(exc):
        code = getattr(current, "failure_code", None)
        if not isinstance(code, str) or not code:
            continue
        state = getattr(current, "request_state", None)
        if (
            code in _SCHEMA_CODES
            and state in {"not_sent", "response_recorded", "unknown"}
            and code not in _NO_SEND_CODES
        ):
            failure = classify_generation_failure(
                stage_name=stage_name,
                error_code=code,
                request_state=str(state),
                attempt=attempt,
            )
            if section_key is not None and failure.section_key is None:
                failure = failure.model_copy(update={"section_key": section_key})
            return failure
        named = failure_for_named_code(
            code,
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            ledger_state=ledger_state,
        )
        if named is not None:
            return named
    return None


def _signal_failure(exc: BaseException, *, stage_name: str, section_key, attempt: int) -> GenerationFailure | None:
    for current in _walk_causes(exc):
        kind = getattr(current, "kind", None) or getattr(current, "model_failure_kind", None)
        kind_value = getattr(kind, "value", None)
        code = getattr(current, "code", None)
        if isinstance(kind_value, str):
            return failure_for_model_kind(
                kind=kind_value,
                code=code if isinstance(code, str) else "",
                stage_name=stage_name,
                section_key=section_key,
                attempt=attempt,
            )
        if code in {"timeout", "MODEL_TIMEOUT"}:
            failure = classify_transport_failure(
                stage_name=stage_name, request_state="unknown", attempt=attempt
            )
            return failure.model_copy(update={"section_key": section_key})
        diagnostics = getattr(current, "schema_validation_errors", ())
        if diagnostics:
            return failure_for_output(
                stage_name=stage_name,
                section_key=section_key,
                attempt=attempt,
                issue_codes=("SCHEMA_INVALID",),
                schema_locations=_locations_from_diagnostics(diagnostics),
            )
    return None


def _request_state_attribute(exc: BaseException) -> str | None:
    for current in _walk_causes(exc):
        state = getattr(current, "request_state", None)
        if state in {"not_sent", "response_recorded", "unknown"}:
            return str(state)
    return None


def _ledger_state(rows: Sequence[Mapping[str, object]]) -> str | None:
    if not rows:
        return None
    states = [str(row.get("request_state") or "") for row in rows]
    if any(state in {"unknown", "reserved"} for state in states):
        return "unknown"
    if any(state == "response_recorded" for state in states):
        return "response_recorded"
    if states and all(state == "not_sent" for state in states):
        return "not_sent"
    return None


def _storage_failure(exc: BaseException) -> bool:
    return any(type(current).__name__ in _STORAGE_ERRORS for current in _walk_causes(exc))


def _guard_ledger(failure: GenerationFailure, ledger_state: str | None) -> GenerationFailure:
    """One logical call has one request state. A pre-send refusal stays not_sent."""
    if _is_pre_send_failure(failure):
        return failure
    if ACCOUNT_FAILURE_CODES.intersection(failure.issue_codes):
        # The provider refused the account: the reason must survive, whatever the ledger says.
        return failure
    if ledger_state is None or ledger_state == failure.request_state:
        return failure
    if ledger_state == "unknown":
        return retarget_failure(
            failure,
            code="MODEL_OUTCOME_UNKNOWN",
            category="ambiguous",
            request_state="unknown",
            retry_action="approved_retry",
        )
    if ledger_state == "response_recorded":
        # A received HTTP error is response_recorded, not an unknown charge and not a schema failure.
        if failure.code in {"MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY"} and not any(
            code in {"DUPLICATE_JSON_KEY", "SCHEMA_INVALID", "BINDING_INVALID"}
            for code in failure.issue_codes
        ):
            return retarget_failure(
                failure,
                code="MODEL_RETRYABLE_FAILURE",
                category="transient",
                request_state="response_recorded",
                retry_action="approved_retry",
            )
        if failure.request_state != "response_recorded":
            return retarget_failure(failure, request_state="response_recorded")
    return failure


def _with_call(
    failure: GenerationFailure,
    *,
    logical_call_id: str | None,
    transport_attempt_ids: tuple[str, ...],
) -> GenerationFailure:
    updates: dict[str, object] = {}
    if logical_call_id:
        updates["logical_call_id"] = logical_call_id
    if transport_attempt_ids:
        updates["transport_attempt_ids"] = transport_attempt_ids
    if not updates:
        return failure
    return failure.model_copy(update=updates)


def legacy_unknown_failure(
    *,
    stage_name: str,
    section_key: CanonicalSectionKey | None = None,
    attempt: int = 1,
) -> GenerationFailure:
    return GenerationFailure(
        code="UNKNOWN_LEGACY",
        category="ambiguous",
        stage_name=stage_name,
        section_key=section_key,
        attempt=attempt,
        request_state="unknown",
        retry_action="approved_retry",
    )


def _is_budget_refusal(exc: BaseException) -> bool:
    """A grant refusal is not an unknown charge, even when the ledger row is not_sent."""
    for current in _walk_causes(exc):
        if type(current).__name__ == "ReportBudgetExceeded":
            return True
        if getattr(current, "code", None) == "BUDGET_EXHAUSTED":
            return True
        failure = getattr(current, "failure", None)
        issue_codes = getattr(failure, "issue_codes", ())
        if "BUDGET_EXHAUSTED" in issue_codes:
            return True
    return False


def resolve_paid_failure(
    exc: BaseException,
    ledger: Sequence[Mapping[str, object]],
    *,
    stage_name: str,
    section_key: CanonicalSectionKey | None,
    attempt: int = 1,
    logical_call_id: str | None = None,
) -> GenerationFailure:
    """Use the failure object and the whole logical-call ledger. Do not read str(exc)."""
    ledger_state = _ledger_state(ledger)
    if _is_budget_refusal(exc):
        failure = failure_for_budget(
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            request_state=_budget_request_state(ledger_state),
        )
        return _with_call(
            failure,
            logical_call_id=logical_call_id,
            transport_attempt_ids=tuple(
                str(row["transport_attempt_id"])
                for row in ledger
                if isinstance(row.get("transport_attempt_id"), str) and row.get("transport_attempt_id")
            ),
        )
    transport_ids = tuple(
        str(row["transport_attempt_id"])
        for row in ledger
        if isinstance(row.get("transport_attempt_id"), str) and row.get("transport_attempt_id")
    )
    unwritable = _unwritable_subcode(exc)
    if unwritable is not None:
        failure = failure_for_unwritable(
            unwritable, stage_name=stage_name, section_key=section_key, attempt=attempt
        )
        return _with_call(
            failure, logical_call_id=logical_call_id, transport_attempt_ids=transport_ids
        )
    found = None
    for current in _walk_causes(exc):
        candidate = getattr(current, "failure", None)
        if isinstance(candidate, GenerationFailure):
            found = candidate
            break
    if found is None:
        found = _signal_failure(
            exc, stage_name=stage_name, section_key=section_key, attempt=attempt
        )
    if found is None:
        found = _explicit_failure(
            exc,
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            ledger_state=ledger_state,
        )
    if found is None:
        state = _request_state_attribute(exc)
        if state == "unknown":
            found = classify_transport_failure(
                stage_name=stage_name, request_state="unknown", attempt=attempt
            ).model_copy(update={"section_key": section_key})
        elif state == "not_sent":
            found = classify_transport_failure(
                stage_name=stage_name, request_state="not_sent", attempt=attempt
            ).model_copy(update={"section_key": section_key})
        elif state == "response_recorded":
            found = failure_for_output(
                stage_name=stage_name, section_key=section_key, attempt=attempt
            )
    if found is not None:
        found = retarget_failure(
            found,
            stage_name=stage_name,
            section_key=section_key if section_key is not None else found.section_key,
            attempt=attempt,
        )
        if "BUDGET_EXHAUSTED" in found.issue_codes:
            found = failure_for_budget(
                stage_name=stage_name,
                section_key=section_key,
                attempt=attempt,
                request_state=_budget_request_state(ledger_state),
            )
        elif not _is_pre_send_failure(found):
            found = _guard_ledger(found, ledger_state)
        return _with_call(
            found, logical_call_id=logical_call_id, transport_attempt_ids=transport_ids
        )
    if ledger_state == "response_recorded" and _storage_failure(exc):
        failure = GenerationFailure(
            code="GENERATION_INTERNAL_ERROR",
            category="invariant",
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            request_state="response_recorded",
            retry_action="operator_review",
        )
    elif ledger_state == "response_recorded":
        failure = failure_for_output(
            stage_name=stage_name, section_key=section_key, attempt=attempt
        )
    elif ledger_state == "unknown":
        failure = classify_transport_failure(
            stage_name=stage_name, request_state="unknown", attempt=attempt
        ).model_copy(update={"section_key": section_key})
    elif ledger_state == "not_sent":
        failure = classify_transport_failure(
            stage_name=stage_name, request_state="not_sent", attempt=attempt
        ).model_copy(update={"section_key": section_key})
    else:
        failure = legacy_unknown_failure(
            stage_name=stage_name, section_key=section_key, attempt=attempt
        )
    return _with_call(
        failure, logical_call_id=logical_call_id, transport_attempt_ids=transport_ids
    )


def ensure_failure(
    exc: BaseException,
    *,
    stage_name: str = "report_writer",
    ledger: Sequence[Mapping[str, object]] = (),
) -> GenerationFailure:
    """Use the failure object, an explicit code, or this call's ledger. Do not invent an unknown charge."""
    return resolve_paid_failure(
        exc,
        ledger,
        stage_name=stage_name,
        section_key=None,
    )


def _allowed_text(value: str) -> bool:
    if value in _SAFE_FINISH:
        return True
    if value in {"not_sent", "response_recorded", "unknown"}:
        return True
    if value in {
        "contract",
        "evidence",
        "format",
        "configuration",
        "transient",
        "ambiguous",
        "invariant",
        "none",
        "local_repair",
        "approved_retry",
        "replan",
        "operator_review",
    }:
        return True
    if value in CANONICAL_SECTION_KEYS:
        return True
    if _SAFE_ISSUE_CODE.fullmatch(value) or _SAFE_FIELD.fullmatch(value):
        return True
    if _SHA.fullmatch(value):
        return True
    if re.fullmatch(r"[a-z0-9_:-]{1,240}", value):
        return True
    if re.fullmatch(r"[A-Za-z0-9_.:-]{8,80}", value):
        return True
    return False


def _scrub(value: object) -> object:
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, str):
        return value if _allowed_text(value) else None
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _scrub(item) for key, item in value.items() if _allowed_text(str(key))}
    return None


def failure_data_payload(
    failure: GenerationFailure,
    *,
    stage_id: str | None = None,
    provider_meta: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Safe approval snapshot. Provider bodies, secrets, and paths are not stored."""
    raw = failure.model_dump(mode="json")
    data = {key: raw[key] for key in _PAYLOAD_KEYS if key in raw}
    if isinstance(stage_id, str) and _allowed_text(stage_id):
        data["stage_id"] = stage_id
    arrived: object
    if failure.request_state == "response_recorded":
        arrived = True
    elif failure.request_state == "not_sent":
        arrived = False
    else:
        arrived = None
    finish = None
    usage = None
    if isinstance(provider_meta, Mapping):
        if "response_arrived" in provider_meta:
            arrived = provider_meta.get("response_arrived")
        finish_reason = provider_meta.get("finish_reason")
        if isinstance(finish_reason, str) and finish_reason in _SAFE_FINISH:
            finish = finish_reason
        token_usage = provider_meta.get("token_usage")
        if isinstance(token_usage, Mapping):
            cleaned: dict[str, int] = {}
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                item = token_usage.get(key)
                if isinstance(item, int) and not isinstance(item, bool) and item >= 0:
                    cleaned[key] = item
            usage = cleaned or None
    data["response_arrived"] = arrived
    if finish is not None:
        data["finish_reason"] = finish
    if usage is not None:
        data["token_usage"] = usage
    scrubbed = _scrub(data)
    return scrubbed if isinstance(scrubbed, dict) else {}
