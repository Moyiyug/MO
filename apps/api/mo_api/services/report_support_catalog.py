"""Project exact artifact versions into a read-only support catalog."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..models.enums import ClaimLabel
from ..models.evidence import EvidenceItem, ReportClaim
from ..models.report_support import (
    EvidenceRef,
    ResearchContract,
    SupportCatalog,
    SupportEntry,
    SupportOrigin,
    SupportRelation,
)
from ..models.report_v3 import ArtifactReference
from ..models.research_artifact import (
    ArtifactType,
    DecisionMemoPayload,
    EvidenceMapPayload,
    ExperimentPlanPayload,
    MethodAssessmentPayload,
    ResearchArtifact,
    ResearchBriefPayload,
    ResearchLandscapePayload,
)
from .report_chapter_support import (
    EXPERIMENT_PLAN_SLOTS,
    REQUIREMENT_COMPARE,
    REQUIREMENT_CONCLUSION_ANSWER,
    REQUIREMENT_CONCLUSION_SCOPE,
    REQUIREMENT_DECISION_ALTERNATIVE,
    REQUIREMENT_DECISION_ANSWER,
    REQUIREMENT_DECISION_PROPOSAL,
    REQUIREMENT_EXPERIMENT_ATTRIBUTION,
    REQUIREMENT_EXPERIMENT_DESIGN,
    REQUIREMENT_EXPERIMENT_PROPOSAL,
    REQUIREMENT_GAPS,
    REQUIREMENT_LANDSCAPE_ATTRIBUTION,
    REQUIREMENT_LANDSCAPE_COVERAGE,
    REQUIREMENT_LANDSCAPE_RELATION,
    REQUIREMENT_LIMITATIONS_BOUNDARY,
    REQUIREMENT_LIMITATIONS_REPRODUCTION,
    REQUIREMENT_PROBLEM_CRITERIA,
    REQUIREMENT_PROBLEM_QUESTION,
    REQUIREMENT_PROBLEM_SCOPE,
    REQUIREMENT_SELECTION,
)
from .report_context import source_fingerprint
from .report_research_contract import goal_plan_field


class SupportCatalogError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.issue_codes = (code,)


def _claim_signature(claim: ReportClaim) -> str:
    return source_fingerprint(
        {
            "id": claim.id,
            "claim": claim.claim,
            "label": claim.label.value,
            "evidence_ids": list(claim.evidence_ids),
        }
    )


def _evidence_ref(item: EvidenceItem) -> EvidenceRef:
    return EvidenceRef(
        evidence_id=item.id,
        content_hash=source_fingerprint(
            {
                "quote_or_summary": item.quote_or_summary,
                "source_uri": item.source_uri,
                "strength": item.strength.value,
            }
        ),
    )


def reject_out_of_range_pointer(length: int, pointer: str) -> None:
    numbers = [int(part) for part in pointer.split("/") if part.isdigit()]
    if not numbers or numbers[-1] >= length:
        raise SupportCatalogError(
            "EVIDENCE_REFERENCE_INVALID",
            "pointer is outside the artifact",
        )


def _origin(artifact: ResearchArtifact, pointer: str, value: str, length: int) -> SupportOrigin:
    reject_out_of_range_pointer(length, pointer)
    return SupportOrigin(
        artifact=ArtifactReference(
            artifact_type=artifact.artifact_type,
            artifact_id=artifact.id,
            version=artifact.version,
        ),
        pointer=pointer,
        value_hash=source_fingerprint({"value": value}),
    )


def _support_id(task_id: str, origin: SupportOrigin, kind: str) -> str:
    return source_fingerprint(
        {
            "task_id": task_id,
            "origin": origin.model_dump(mode="json"),
            "kind": kind,
            "catalog_version": "support-catalog-v2",
        }
    )


def _uses_for_claim(claim: ReportClaim, *, source: bool) -> tuple[str, ...]:
    if source:
        return ("source_attribution",)
    if claim.label is ClaimLabel.PENDING:
        return ("gap_notice",)
    if claim.label is ClaimLabel.RECOMMENDATION:
        return ("assertion",)
    return ("assertion",)


def build_support_catalog(
    contract: ResearchContract,
    artifacts: Mapping[ArtifactType, ResearchArtifact],
    evidence: Sequence[EvidenceItem],
) -> SupportCatalog:
    if set(artifacts) != set(ArtifactType):
        raise SupportCatalogError("SUPPORT_PLAN_INVALID", "complete artifact set required")
    evidence_by_id: dict[str, EvidenceItem] = {}
    for item in evidence:
        if item.task_id != contract.task_id:
            raise SupportCatalogError(
                "EVIDENCE_REFERENCE_INVALID",
                "evidence belongs to another task",
            )
        previous = evidence_by_id.get(item.id)
        if previous is not None and previous.quote_or_summary != item.quote_or_summary:
            raise SupportCatalogError(
                "EVIDENCE_REFERENCE_INVALID",
                "the same evidence id has two contents",
            )
        evidence_by_id[item.id] = item

    entries: list[SupportEntry] = []
    relations: list[SupportRelation] = []
    seen_claims: dict[str, str] = {}

    def add_entry(entry: SupportEntry) -> None:
        entries.append(entry)

    def require_evidence(ids: Sequence[str]) -> tuple[EvidenceRef, ...]:
        refs: list[EvidenceRef] = []
        for evidence_id in ids:
            item = evidence_by_id.get(evidence_id)
            if item is None:
                raise SupportCatalogError(
                    "EVIDENCE_REFERENCE_INVALID",
                    "evidence reference is missing",
                )
            refs.append(_evidence_ref(item))
        return tuple(refs)

    for artifact_type in ArtifactType:
        artifact = artifacts[artifact_type]
        if artifact.task_id != contract.task_id or artifact.artifact_type is not artifact_type:
            raise SupportCatalogError(
                "EVIDENCE_REFERENCE_INVALID",
                "artifact does not belong to this task",
            )
        comparison_meta: dict[str, tuple[str, str]] = {}
        if isinstance(artifact.payload, MethodAssessmentPayload):
            for method in artifact.payload.methods:
                if not method.repo_url:
                    continue
                for item in method.comparison_evidence:
                    if item.claim_id:
                        comparison_meta[item.claim_id] = (method.repo_url, item.criterion)
        for index, claim in enumerate(artifact.claims):
            signature = _claim_signature(claim)
            if claim.id in seen_claims:
                raise SupportCatalogError(
                    "CLAIM_ID_COLLISION",
                    "claim id is reused with another artifact value",
                )
            seen_claims[claim.id] = signature
            if claim.label is not ClaimLabel.PENDING and not claim.evidence_ids:
                raise SupportCatalogError(
                    "EVIDENCE_REFERENCE_INVALID",
                    "non-pending claim has no evidence",
                )
            source = claim.id.startswith("source-")
            origin = _origin(artifact, f"/claims/{index}", claim.claim, len(artifact.claims))
            kind = "source_observation" if source else "claim"
            repo_url, criterion = comparison_meta.get(claim.id, ("", ""))
            add_entry(
                SupportEntry(
                    support_id=_support_id(contract.task_id, origin, kind),
                    kind=kind,  # type: ignore[arg-type]
                    origin=origin,
                    claim_id=claim.id,
                    label=claim.label,
                    text=claim.claim,
                    evidence_refs=require_evidence(claim.evidence_ids),
                    depends_on=(),
                    allowed_uses=_uses_for_claim(claim, source=source),  # type: ignore[arg-type]
                    affected_requirement_ids=_claim_requirements(artifact_type, source),
                    requires_user_review=claim.requires_user_review or source,
                    object_refs=(repo_url,) if repo_url else (),
                    criterion_id=criterion or None,
                )
            )
        payload = artifact.payload
        if isinstance(payload, ExperimentPlanPayload):
            for index, hypothesis in enumerate(payload.hypotheses):
                origin = _origin(
                    artifact,
                    f"/payload/hypotheses/{index}",
                    hypothesis.statement,
                    len(payload.hypotheses),
                )
                add_entry(
                    SupportEntry(
                        support_id=_support_id(contract.task_id, origin, "proposal"),
                        kind="proposal",
                        origin=origin,
                        text=hypothesis.statement,
                        evidence_refs=require_evidence(hypothesis.evidence_ids),
                        depends_on=(),
                        allowed_uses=("planned_action",),
                        affected_requirement_ids=(
                            REQUIREMENT_EXPERIMENT_PROPOSAL,
                            REQUIREMENT_EXPERIMENT_DESIGN,
                        ),
                        requires_user_review=True,
                    )
                )
            slot_values = {
                "baseline": list(payload.baselines),
                "variables": [
                    *payload.variables.independent,
                    *payload.variables.dependent,
                    *payload.variables.controlled,
                ],
                "data": list(payload.datasets),
                "metrics": list(payload.metrics),
                "resources": list(payload.resource_requirements),
                "falsification": list(payload.falsification_criteria),
            }
            for slot in EXPERIMENT_PLAN_SLOTS:
                values = [item.strip() for item in slot_values[slot] if item and item.strip()]
                if values:
                    statement = f"{slot}: " + "; ".join(values)
                    origin = _origin(
                        artifact,
                        f"/payload/plan_slots/{EXPERIMENT_PLAN_SLOTS.index(slot)}",
                        statement,
                        len(EXPERIMENT_PLAN_SLOTS),
                    )
                    add_entry(
                        SupportEntry(
                            support_id=_support_id(contract.task_id, origin, "proposal"),
                            kind="proposal",
                            origin=origin,
                            text=statement,
                            evidence_refs=(),
                            depends_on=(),
                            allowed_uses=("planned_action",),
                            affected_requirement_ids=(
                                REQUIREMENT_EXPERIMENT_PROPOSAL,
                                REQUIREMENT_EXPERIMENT_DESIGN,
                            ),
                            requires_user_review=True,
                            criterion_id=slot,
                        )
                    )
                else:
                    statement = (
                        f"Missing: experiment plan has no {slot}. "
                        "Affects: the plan cannot treat that slot as known. "
                        "Next step: fill the slot before calling the plan executable."
                    )
                    origin = _origin(
                        artifact,
                        f"/payload/plan_slots/{EXPERIMENT_PLAN_SLOTS.index(slot)}",
                        statement,
                        len(EXPERIMENT_PLAN_SLOTS),
                    )
                    add_entry(
                        SupportEntry(
                            support_id=_support_id(contract.task_id, origin, "gap"),
                            kind="gap",
                            origin=origin,
                            text=statement,
                            evidence_refs=(),
                            depends_on=(),
                            allowed_uses=("gap_notice",),
                            affected_requirement_ids=(REQUIREMENT_EXPERIMENT_PROPOSAL,),
                            requires_user_review=True,
                            criterion_id=slot,
                        )
                    )
        if isinstance(payload, DecisionMemoPayload):
            comparison_support_ids = tuple(
                entry.support_id
                for entry in entries
                if entry.kind == "claim"
                and entry.label is ClaimLabel.INFERENCE
                and entry.criterion_id
            )
            trigger_by_id = {
                item.id: item for item in payload.decision_triggers if item.id
            }
            for index, recommendation in enumerate(payload.recommendations):
                conditions = [
                    trigger_by_id[trigger_id].condition.strip()
                    for trigger_id in recommendation.condition_trigger_ids
                    if trigger_id in trigger_by_id
                    and trigger_by_id[trigger_id].condition.strip()
                ]
                condition_text = "; ".join(conditions)
                selection = bool(
                    comparison_support_ids
                    and recommendation.evidence_ids
                    and condition_text
                )
                origin = _origin(
                    artifact,
                    f"/payload/recommendations/{index}",
                    recommendation.recommendation,
                    len(payload.recommendations),
                )
                if condition_text:
                    text = (
                        f"{recommendation.recommendation} "
                        f"条件：{condition_text} "
                        "该条未可用于肯定推荐。"
                    )
                else:
                    text = (
                        f"{recommendation.recommendation} "
                        "该条未可用于肯定推荐。"
                    )
                if selection:
                    requirements = (
                        REQUIREMENT_DECISION_PROPOSAL,
                        REQUIREMENT_CONCLUSION_ANSWER,
                        REQUIREMENT_SELECTION,
                    )
                    depends_on = comparison_support_ids
                else:
                    requirements = (REQUIREMENT_DECISION_PROPOSAL, REQUIREMENT_CONCLUSION_ANSWER)
                    depends_on = ()
                proposal_id = _support_id(contract.task_id, origin, "proposal")
                add_entry(
                    SupportEntry(
                        support_id=proposal_id,
                        kind="proposal",
                        origin=origin,
                        text=text,
                        evidence_refs=require_evidence(recommendation.evidence_ids),
                        depends_on=depends_on,
                        allowed_uses=("planned_action",),
                        affected_requirement_ids=requirements,
                        requires_user_review=True,
                    )
                )
                if not condition_text:
                    continue
                trigger_index = next(
                    position
                    for position, item in enumerate(payload.decision_triggers)
                    if item.id in recommendation.condition_trigger_ids
                )
                relation_origin = _origin(
                    artifact,
                    f"/payload/decision_triggers/{trigger_index}",
                    condition_text,
                    len(payload.decision_triggers),
                )
                relations.append(
                    SupportRelation(
                        relation_id=_support_id(
                            contract.task_id, relation_origin, "condition_for"
                        ),
                        kind="condition_for",
                        origin=relation_origin,
                        subject_support_ids=(proposal_id, *depends_on),
                        evidence_refs=require_evidence(recommendation.evidence_ids),
                        affected_requirement_ids=(
                            (REQUIREMENT_SELECTION,)
                            if selection
                            else (REQUIREMENT_DECISION_PROPOSAL,)
                        ),
                        description=condition_text,
                    )
                )
            for index, alternative in enumerate(payload.alternatives):
                origin = _origin(
                    artifact,
                    f"/payload/alternatives/{index}",
                    alternative.name,
                    len(payload.alternatives),
                )
                add_entry(
                    SupportEntry(
                        support_id=_support_id(contract.task_id, origin, "proposal"),
                        kind="proposal",
                        origin=origin,
                        text=f"Alternative: {alternative.name}",
                        evidence_refs=require_evidence(
                            [item for item in alternative.evidence_ids if item in evidence_by_id]
                        ),
                        depends_on=(),
                        allowed_uses=("planned_action",),
                        affected_requirement_ids=(REQUIREMENT_DECISION_ALTERNATIVE,),
                        requires_user_review=True,
                    )
                )
        if isinstance(payload, EvidenceMapPayload):
            for index, gap in enumerate(payload.coverage_gaps):
                origin = _origin(
                    artifact,
                    f"/payload/coverage_gaps/{index}",
                    gap.topic,
                    len(payload.coverage_gaps),
                )
                gap_requirements = [REQUIREMENT_GAPS]
                if gap.code == "RUN_LOG_MISSING":
                    gap_requirements.extend(
                        [REQUIREMENT_CONCLUSION_ANSWER, REQUIREMENT_LIMITATIONS_REPRODUCTION]
                    )
                if gap.code == "COMPARISON_AXIS_MISSING":
                    gap_requirements.append(REQUIREMENT_COMPARE)
                add_entry(
                    SupportEntry(
                        support_id=_support_id(contract.task_id, origin, "gap"),
                        kind="gap",
                        origin=origin,
                        text=gap.reason,
                        evidence_refs=require_evidence(
                            [item for item in gap.required_evidence if item in evidence_by_id]
                        ),
                        depends_on=(),
                        allowed_uses=("gap_notice",),
                        affected_requirement_ids=tuple(dict.fromkeys(gap_requirements)),
                        requires_user_review=True,
                        object_refs=tuple(gap.object_refs),
                        criterion_id=gap.criterion_id,
                    )
                )
            for index, contradiction in enumerate(payload.contradictions):
                evidence_ids = [
                    *contradiction.left.evidence_ids,
                    *contradiction.right.evidence_ids,
                ]
                origin = _origin(
                    artifact,
                    f"/payload/contradictions/{index}",
                    contradiction.topic,
                    len(payload.contradictions),
                )
                missing_ids = [item for item in evidence_ids if item not in evidence_by_id]
                if missing_ids:
                    gap_origin = _origin(
                        artifact,
                        f"/payload/contradictions/{index}/missing",
                        contradiction.topic,
                        len(payload.contradictions),
                    )
                    add_entry(
                        SupportEntry(
                            support_id=_support_id(contract.task_id, gap_origin, "gap"),
                            kind="gap",
                            origin=gap_origin,
                            text=contradiction.topic,
                            evidence_refs=(),
                            depends_on=(),
                            allowed_uses=("gap_notice",),
                            affected_requirement_ids=(REQUIREMENT_GAPS,),
                            requires_user_review=True,
                        )
                    )
                relation_id = _support_id(contract.task_id, origin, "contradiction")
                relations.append(
                    SupportRelation(
                        relation_id=relation_id,
                        kind="contradiction",
                        origin=origin,
                        subject_support_ids=tuple(
                            entry.support_id
                            for entry in entries
                            if entry.kind == "claim"
                            and any(
                                ref.evidence_id in evidence_ids
                                for ref in entry.evidence_refs
                            )
                        ),
                        evidence_refs=require_evidence(
                            [item for item in evidence_ids if item in evidence_by_id]
                        ),
                        affected_requirement_ids=(
                            REQUIREMENT_GAPS,
                            REQUIREMENT_CONCLUSION_ANSWER,
                            REQUIREMENT_DECISION_ANSWER,
                            REQUIREMENT_COMPARE,
                        ),
                        description=contradiction.topic,
                    )
                )
        if isinstance(payload, ResearchLandscapePayload):
            for index, relation in enumerate(payload.relationships):
                known = [item for item in relation.evidence_ids if item in evidence_by_id]
                confirmed = bool(known) and len(known) == len(relation.evidence_ids)
                statement = (
                    f"{relation.source_id} {relation.relationship} {relation.target_id}"
                )
                origin = _origin(
                    artifact,
                    f"/payload/relationships/{index}",
                    statement,
                    len(payload.relationships),
                )
                if confirmed:
                    add_entry(
                        SupportEntry(
                            support_id=_support_id(contract.task_id, origin, "source_observation"),
                            kind="source_observation",
                            origin=origin,
                            text=statement,
                            evidence_refs=require_evidence(known),
                            depends_on=(),
                            allowed_uses=("source_attribution",),
                            affected_requirement_ids=(
                                REQUIREMENT_LANDSCAPE_RELATION,
                                REQUIREMENT_LANDSCAPE_ATTRIBUTION,
                                REQUIREMENT_LANDSCAPE_COVERAGE,
                            ),
                            requires_user_review=True,
                        )
                    )
                else:
                    gap_text = (
                        "Missing: the relationship is not confirmed by evidence. "
                        "Affects: a source mention is not a method-family relation. "
                        "Next step: cite evidence for both sides before stating the relation."
                    )
                    add_entry(
                        SupportEntry(
                            support_id=_support_id(contract.task_id, origin, "gap"),
                            kind="gap",
                            origin=origin,
                            text=gap_text,
                            evidence_refs=(),
                            depends_on=(),
                            allowed_uses=("gap_notice",),
                            affected_requirement_ids=(REQUIREMENT_LANDSCAPE_RELATION,),
                            requires_user_review=True,
                        )
                    )
        if isinstance(payload, ResearchBriefPayload):
            if payload.research_question.strip():
                origin = _origin(
                    artifact,
                    "/payload/research_question/0",
                    payload.research_question,
                    1,
                )
                add_entry(
                    SupportEntry(
                        support_id=_support_id(contract.task_id, origin, "constraint"),
                        kind="constraint",
                        origin=origin,
                        text=payload.research_question,
                        evidence_refs=(),
                        depends_on=(),
                        allowed_uses=("scope",),
                        affected_requirement_ids=(REQUIREMENT_PROBLEM_QUESTION,),
                        requires_user_review=False,
                    )
                )
            for index, item in enumerate(payload.scope):
                if not item.strip():
                    continue
                origin = _origin(
                    artifact,
                    f"/payload/scope/{index}",
                    item,
                    len(payload.scope),
                )
                add_entry(
                    SupportEntry(
                        support_id=_support_id(contract.task_id, origin, "constraint"),
                        kind="constraint",
                        origin=origin,
                        text=item,
                        evidence_refs=(),
                        depends_on=(),
                        allowed_uses=("scope",),
                        affected_requirement_ids=(
                            REQUIREMENT_PROBLEM_SCOPE,
                            REQUIREMENT_CONCLUSION_SCOPE,
                        ),
                        requires_user_review=False,
                    )
                )
            criteria = [
                *payload.inclusion_criteria,
                *payload.exclusion_criteria,
                *payload.success_criteria,
            ]
            for index, item in enumerate(criteria):
                if not item.strip():
                    continue
                origin = _origin(
                    artifact,
                    f"/payload/criteria/{index}",
                    item,
                    len(criteria),
                )
                add_entry(
                    SupportEntry(
                        support_id=_support_id(contract.task_id, origin, "constraint"),
                        kind="constraint",
                        origin=origin,
                        text=item,
                        evidence_refs=(),
                        depends_on=(),
                        allowed_uses=("scope",),
                        affected_requirement_ids=(REQUIREMENT_PROBLEM_CRITERIA,),
                        requires_user_review=False,
                    )
                )
            for index, constraint in enumerate(payload.constraints):
                origin = _origin(
                    artifact,
                    f"/payload/constraints/{index}",
                    constraint,
                    len(payload.constraints),
                )
                add_entry(
                    SupportEntry(
                        support_id=_support_id(contract.task_id, origin, "constraint"),
                        kind="constraint",
                        origin=origin,
                        text=constraint,
                        evidence_refs=(),
                        depends_on=(),
                        allowed_uses=("scope",),
                        affected_requirement_ids=(REQUIREMENT_PROBLEM_SCOPE,),
                        requires_user_review=False,
                    )
                )

    for index, ref in enumerate(contract.confirmed_constraints):
        origin = SupportOrigin(
            plan_field=ref,
            pointer=ref.pointer,
            value_hash=ref.value_hash,
        )
        value = ""
        if contract.plan_id:
            value = ref.pointer
        add_entry(
            SupportEntry(
                support_id=_support_id(contract.task_id, origin, "constraint"),
                kind="constraint",
                origin=origin,
                text=value or ref.pointer,
                evidence_refs=(),
                depends_on=(),
                allowed_uses=("scope",),
                affected_requirement_ids=(
                    REQUIREMENT_PROBLEM_SCOPE,
                    REQUIREMENT_CONCLUSION_ANSWER,
                ),
                requires_user_review=False,
            )
        )
        del index

    if contract.goal.strip():
        goal_ref = goal_plan_field(contract)
        goal_origin = SupportOrigin(
            plan_field=goal_ref,
            pointer=goal_ref.pointer,
            value_hash=goal_ref.value_hash,
        )
        add_entry(
            SupportEntry(
                support_id=_support_id(contract.task_id, goal_origin, "constraint"),
                kind="constraint",
                origin=goal_origin,
                text=contract.goal,
                evidence_refs=(),
                depends_on=(),
                allowed_uses=("scope",),
                affected_requirement_ids=(REQUIREMENT_PROBLEM_QUESTION,),
                requires_user_review=False,
            )
        )

    # Absence of a contradiction row is not a proof that no conflict exists.
    entries = tuple(sorted(entries, key=lambda item: item.support_id))
    relations = tuple(sorted(relations, key=lambda item: item.relation_id))
    fingerprint = source_fingerprint(
        {
            "entries": [item.model_dump(mode="json") for item in entries],
            "relations": [item.model_dump(mode="json") for item in relations],
            "contract_fingerprint": contract.fingerprint,
        }
    )
    return SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=entries,
        relations=relations,
        fingerprint=fingerprint,
    )


def _claim_requirements(artifact_type: ArtifactType, source: bool) -> tuple[str, ...]:
    if source:
        return (
            REQUIREMENT_LANDSCAPE_ATTRIBUTION,
            REQUIREMENT_LANDSCAPE_COVERAGE,
            REQUIREMENT_LIMITATIONS_BOUNDARY,
            REQUIREMENT_EXPERIMENT_ATTRIBUTION,
        )
    if artifact_type is ArtifactType.METHOD_ASSESSMENT:
        return (
            REQUIREMENT_COMPARE,
            REQUIREMENT_CONCLUSION_ANSWER,
            REQUIREMENT_DECISION_ANSWER,
        )
    if artifact_type is ArtifactType.DECISION_MEMO:
        return (REQUIREMENT_CONCLUSION_ANSWER, REQUIREMENT_DECISION_ANSWER)
    if artifact_type is ArtifactType.RESEARCH_LANDSCAPE:
        return (REQUIREMENT_LANDSCAPE_ATTRIBUTION, REQUIREMENT_LANDSCAPE_COVERAGE)
    return (REQUIREMENT_CONCLUSION_ANSWER,)
