"""Deterministic-first builders for the six ResearchArtifact payloads."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Protocol

from pydantic import BaseModel

from ..adapters.model_gateway.gateway import ModelGateway
from ..models.enums import ClaimLabel, EvidenceStrength, SourceType
from ..models.evidence import ReportClaim
from ..models.research_artifact import (
    AlternativeOption,
    ArtifactProvenance,
    ArtifactType,
    AuthoringSource,
    ClaimEvidenceLink,
    ComparisonEvidence,
    CoverageGap,
    DecisionMemoPayload,
    DecisionTrigger,
    EvidenceMapPayload,
    ExperimentHypothesis,
    ExperimentPlanPayload,
    ExperimentVariables,
    LandscapeEntity,
    LandscapeEntityType,
    LandscapeRelationship,
    MethodAssessment,
    MethodAssessmentPayload,
    MethodFamily,
    Recommendation,
    ResearchBriefPayload,
    ResearchLandscapePayload,
    SourceCoverage,
    SourceStrengthSummary,
)
from ..models.research_generation import sanitize_generation_error_summary
from ..storage.research_artifact_repository import ArtifactCandidate
from .report_context import ReportContext


BUILD_ORDER = (
    ArtifactType.RESEARCH_BRIEF,
    ArtifactType.RESEARCH_LANDSCAPE,
    ArtifactType.EVIDENCE_MAP,
    ArtifactType.METHOD_ASSESSMENT,
    ArtifactType.EXPERIMENT_PLAN,
    ArtifactType.DECISION_MEMO,
)


class ArtifactBuildRequest(BaseModel):
    context: ReportContext
    generation_reason: str


class ArtifactModelEnhancer(Protocol):
    async def enhance(
        self, candidate: ArtifactCandidate, *, output_language: str,
    ) -> ArtifactCandidate: ...


def _json_object(text: str) -> dict[str, object]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    value = json.loads(cleaned)
    if not isinstance(value, dict):
        raise ValueError("artifact enhancement must return a JSON object")
    return value


def _nested_evidence_ids(value: object) -> set[str]:
    result: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "evidence_ids" and isinstance(child, list):
                result.update(item for item in child if isinstance(item, str))
            else:
                result.update(_nested_evidence_ids(child))
    elif isinstance(value, list):
        for child in value:
            result.update(_nested_evidence_ids(child))
    return result


class ModelGatewayArtifactEnhancer:
    """Bounded structured enhancement using the configured ModelGateway."""

    def __init__(self, gateway: ModelGateway, *, max_tokens: int = 2400) -> None:
        self.gateway = gateway
        self.max_tokens = max_tokens

    async def enhance(
        self, candidate: ArtifactCandidate, *, output_language: str,
    ) -> ArtifactCandidate:
        profile = self.gateway.select(need_json=True)
        payload_json = json.dumps(
            candidate.payload.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
        )
        prompt = (
            "Improve this research artifact payload while preserving its exact JSON "
            "schema and evidence associations. Return one JSON object with exactly "
            "one top-level key named payload. Do not invent evidence IDs. "
            f"Artifact type: {candidate.artifact_type.value}. "
            f"Output language: {output_language}. "
            f"Generation reason: {candidate.provenance.generation_reason}.\n"
            f"Current payload:\n{payload_json}"
        )
        response = await self.gateway.complete(
            profile,
            [
                {
                    "role": "system",
                    "content": (
                        "You are a research artifact editor. Return valid JSON only; "
                        "preserve all required fields and data types."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=self.max_tokens,
            temperature=0,
            json_mode=True,
        )
        parsed = _json_object(response)
        payload = parsed.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("artifact enhancement response is missing payload")
        allowed_evidence_ids = set(candidate.evidence_ids)
        if not _nested_evidence_ids(payload) <= allowed_evidence_ids:
            raise ValueError("artifact enhancement invented evidence IDs")
        data = candidate.model_dump(mode="python")
        data["payload"] = payload
        provenance = candidate.provenance.model_copy(
            update={"model_profile_id": profile.id}
        )
        data["provenance"] = provenance.model_dump(mode="python")
        return ArtifactCandidate.model_validate(data)


Builder = Callable[[ArtifactBuildRequest], ArtifactCandidate]


def _evidence_ids(context: ReportContext) -> list[str]:
    return [item.id for item in context.evidence_items]


def _provenance(request: ArtifactBuildRequest, artifact_type: ArtifactType) -> ArtifactProvenance:
    return ArtifactProvenance(
        builder_name=f"{artifact_type.value}_builder",
        builder_version="deterministic-v1",
        authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
        plan_version=request.context.plan_version,
        input_evidence_ids=_evidence_ids(request.context),
        source_fingerprint=request.context.source_fingerprint(),
        generation_reason=request.generation_reason,
    )


def _candidate(request: ArtifactBuildRequest, artifact_type: ArtifactType, payload) -> ArtifactCandidate:
    context = request.context
    return ArtifactCandidate(
        task_id=context.task.task_id,
        artifact_type=artifact_type,
        payload=payload,
        evidence_ids=_evidence_ids(context),
        provenance=_provenance(request, artifact_type),
        created_at=datetime.now(timezone.utc),
    )


def _build_brief(request: ArtifactBuildRequest) -> ArtifactCandidate:
    context = request.context
    plan = context.plan
    payload = ResearchBriefPayload(
        research_question=context.task.goal,
        objectives=[plan.task_summary] if plan else [context.task.goal],
        scope=[*context.task.repo_urls, *context.task.paper_urls],
        assumptions=list(plan.confirmed_context) if plan else [],
        constraints=[
            f"max_runtime_minutes={context.task.permissions.max_runtime_minutes}",
            *(context.plan.risk_summary if context.plan else []),
        ],
        inclusion_criteria=["Sources included in the approved task and plan"],
        exclusion_criteria=["Unverified sources outside the approved scope"],
        success_criteria=["Evidence-backed comparison and decision"],
        unknowns=list(plan.unknowns) if plan else [],
    )
    return _candidate(request, ArtifactType.RESEARCH_BRIEF, payload)


def _build_landscape(request: ArtifactBuildRequest) -> ArtifactCandidate:
    context = request.context
    families: list[MethodFamily] = []
    entities: list[LandscapeEntity] = []
    relationships: list[LandscapeRelationship] = []
    family_ids: dict[str, str] = {}
    for card in context.repo_cards:
        family_name = card.project_type or "unspecified"
        family_id = family_ids.get(family_name)
        if family_id is None:
            family_id = f"family-{len(families) + 1}"
            family_ids[family_name] = family_id
            families.append(MethodFamily(id=family_id, name=family_name, description=f"{family_name} methods"))
            entities.append(LandscapeEntity(id=family_id, entity_type=LandscapeEntityType.APPROACH, name=family_name))
        entities.append(
            LandscapeEntity(
                id=card.id, entity_type=LandscapeEntityType.REPOSITORY,
                name=card.repo_name, summary=card.summary, evidence_ids=card.evidence_ids,
            )
        )
        relationships.append(
            LandscapeRelationship(
                source_id=card.id, target_id=family_id, relationship="implements",
                evidence_ids=card.evidence_ids,
            )
        )
    for index, url in enumerate(context.task.paper_urls, start=1):
        entities.append(LandscapeEntity(id=f"paper-{index}", entity_type=LandscapeEntityType.PAPER, name=url))
    web_urls = sorted({item.source_uri for item in context.evidence_items if item.source_type is SourceType.WEB})
    for index, url in enumerate(web_urls, start=1):
        entities.append(LandscapeEntity(id=f"web-{index}", entity_type=LandscapeEntityType.WEB, name=url))
    payload = ResearchLandscapePayload(
        method_families=families,
        entities=entities,
        relationships=relationships,
        field_gaps=[] if entities else ["No landscape sources are available"],
        source_coverage=SourceCoverage(
            repository_count=len(context.repo_cards),
            paper_count=len(context.task.paper_urls),
            web_count=len(web_urls),
            approach_count=len(families),
        ),
    )
    return _candidate(request, ArtifactType.RESEARCH_LANDSCAPE, payload)


def _build_evidence_map(request: ArtifactBuildRequest) -> ArtifactCandidate:
    context = request.context
    strength_counts = {strength: 0 for strength in EvidenceStrength}
    for item in context.evidence_items:
        strength_counts[item.strength] += 1
    claims = [
        ReportClaim(
            id=f"source-{item.id}",
            claim=item.quote_or_summary,
            label=(
                ClaimLabel.INFERENCE
                if item.source_type is SourceType.MODEL_INFERENCE
                else ClaimLabel.FACT
            ),
            confidence={
                EvidenceStrength.STRONG: 0.9,
                EvidenceStrength.MEDIUM: 0.7,
                EvidenceStrength.WEAK: 0.5,
                EvidenceStrength.MISSING: 0.2,
            }[item.strength],
            evidence_ids=[item.id],
            requires_user_review=(
                item.source_type is SourceType.MODEL_INFERENCE
                or item.strength in {EvidenceStrength.WEAK, EvidenceStrength.MISSING}
            ),
        )
        for item in context.evidence_items
    ]
    payload = EvidenceMapPayload(
        claim_evidence_links=[
            ClaimEvidenceLink(claim_id=claim.id, evidence_ids=claim.evidence_ids)
            for claim in claims
        ],
        contradictions=[],
        coverage_gaps=(
            [] if context.evidence_items else [
                CoverageGap(topic="research question", reason="No evidence collected", required_evidence=["primary source"])
            ]
        ),
        source_strength_summary=SourceStrengthSummary(
            strong=strength_counts[EvidenceStrength.STRONG],
            medium=strength_counts[EvidenceStrength.MEDIUM],
            weak=strength_counts[EvidenceStrength.WEAK] + strength_counts[EvidenceStrength.MISSING],
        ),
        unresolved_questions=list(context.plan.unknowns) if context.plan else [],
    )
    candidate = _candidate(request, ArtifactType.EVIDENCE_MAP, payload)
    candidate.claims = claims
    return candidate


def _comparison_evidence(context: ReportContext, repo_url: str, fallback: list[str]) -> list[ComparisonEvidence]:
    if context.comparison is None:
        return []
    return [
        ComparisonEvidence(
            criterion=score.dimension,
            assessment=score.rationale,
            evidence_ids=score.evidence_ids or fallback,
        )
        for score in context.comparison.scores
        if score.repo_url == repo_url and (score.evidence_ids or fallback)
    ]


def _build_method_assessment(request: ArtifactBuildRequest) -> ArtifactCandidate:
    context = request.context
    repro_by_url = {
        score.repo_url: score for score in (context.reproducibility.scores if context.reproducibility else [])
    }
    methods = []
    for card in context.repo_cards:
        repro = repro_by_url.get(card.repo_url)
        methods.append(
            MethodAssessment(
                method_id=card.id,
                name=card.repo_name,
                conceptual_contribution=card.summary,
                empirical_support="Evidence collected" if card.evidence_ids else "Pending evidence",
                implementation_maturity=card.project_type or "unknown",
                reproducibility=(f"static score {repro.overall_score:.2f}" if repro else "not assessed"),
                transferability="requires scenario validation",
                limitations=[*card.risks, *(repro.missing_info if repro else [])],
                comparison_evidence=_comparison_evidence(context, card.repo_url, card.evidence_ids),
            )
        )
    return _candidate(
        request, ArtifactType.METHOD_ASSESSMENT, MethodAssessmentPayload(methods=methods)
    )


def _build_experiment_plan(request: ArtifactBuildRequest) -> ArtifactCandidate:
    context = request.context
    evidence_ids = _evidence_ids(context)
    hypotheses = [
        ExperimentHypothesis(
            id="h1",
            statement="The selected method improves the approved success criterion over a baseline",
            rationale="The current research evidence motivates a controlled comparison",
            evidence_ids=evidence_ids,
            falsification_criteria=["The selected method does not outperform the baseline on the primary metric"],
        )
    ]
    payload = ExperimentPlanPayload(
        hypotheses=hypotheses,
        baselines=[card.repo_name for card in context.repo_cards] or ["documented baseline"],
        variables=ExperimentVariables(
            independent=["method"], dependent=["primary metric"],
            controlled=["dataset", "environment", "evaluation protocol"],
        ),
        datasets=["approved representative dataset"],
        metrics=["primary task metric", "runtime cost"],
        ablations=["remove each claimed contribution"],
        resource_requirements=[
            f"runtime <= {context.task.permissions.max_runtime_minutes} minutes",
            "hardware within approved task permissions",
        ],
        falsification_criteria=["No measurable improvement over a feasible baseline"],
        expected_outputs=["run log", "metric table", "environment manifest"],
        execution_risks=["Dependency or hardware mismatch", "Insufficient evidence coverage"],
    )
    return _candidate(request, ArtifactType.EXPERIMENT_PLAN, payload)


def _build_decision_memo(request: ArtifactBuildRequest) -> ArtifactCandidate:
    context = request.context
    evidence_ids = _evidence_ids(context)
    best_name = None
    if context.comparison and context.comparison.rankings:
        best_name = max(context.comparison.rankings, key=lambda item: item.weighted_total).repo_name
    elif context.repo_cards:
        best_name = context.repo_cards[0].repo_name
    recommendations = (
        [
            Recommendation(
                scenario="current approved scope", recommendation=f"Evaluate {best_name} first",
                rationale="It is the leading evidence-backed candidate in the available context",
                evidence_ids=evidence_ids,
            )
        ]
        if best_name and evidence_ids else []
    )
    alternatives = [
        AlternativeOption(name=card.repo_name, tradeoffs=card.risks, evidence_ids=card.evidence_ids)
        for card in context.repo_cards if card.repo_name != best_name
    ]
    payload = DecisionMemoPayload(
        decision_scope=context.task.goal,
        recommendations=recommendations,
        alternatives=alternatives,
        decision_triggers=[
            DecisionTrigger(condition="A critical falsification criterion is met", action="Revisit the selected method")
        ],
        limitations=["Recommendation requires user review", "No unsupported conclusion is promoted to fact"],
        required_next_checks=["Run the controlled experiment plan", *(
            context.plan.unknowns if context.plan else []
        )],
        confidence_statement=("Evidence-backed but conditional" if evidence_ids else "Pending supporting evidence"),
    )
    return _candidate(request, ArtifactType.DECISION_MEMO, payload)


class ArtifactBuilderRegistry:
    def __init__(self, builders: dict[ArtifactType, Builder], enhancer: ArtifactModelEnhancer | None = None) -> None:
        self.builders = builders
        self.enhancer = enhancer

    @classmethod
    def deterministic(cls, enhancer: ArtifactModelEnhancer | None = None) -> "ArtifactBuilderRegistry":
        return cls(
            {
                ArtifactType.RESEARCH_BRIEF: _build_brief,
                ArtifactType.RESEARCH_LANDSCAPE: _build_landscape,
                ArtifactType.EVIDENCE_MAP: _build_evidence_map,
                ArtifactType.METHOD_ASSESSMENT: _build_method_assessment,
                ArtifactType.EXPERIMENT_PLAN: _build_experiment_plan,
                ArtifactType.DECISION_MEMO: _build_decision_memo,
            },
            enhancer,
        )

    def build_all(self, request: ArtifactBuildRequest) -> dict[ArtifactType, ArtifactCandidate]:
        return {artifact_type: self.builders[artifact_type](request) for artifact_type in BUILD_ORDER}

    def build_one(
        self, artifact_type: ArtifactType, request: ArtifactBuildRequest,
    ) -> ArtifactCandidate:
        return self.builders[artifact_type](request)

    async def build_one_enhanced(
        self, artifact_type: ArtifactType, request: ArtifactBuildRequest,
    ) -> ArtifactCandidate:
        candidate = self.build_one(artifact_type, request)
        if self.enhancer is None:
            return candidate
        return await self._enhance_candidate(artifact_type, candidate, request)

    async def build_all_enhanced(
        self, request: ArtifactBuildRequest,
    ) -> dict[ArtifactType, ArtifactCandidate]:
        deterministic = self.build_all(request)
        if self.enhancer is None:
            return deterministic
        result: dict[ArtifactType, ArtifactCandidate] = {}
        for artifact_type, candidate in deterministic.items():
            result[artifact_type] = await self._enhance_candidate(
                artifact_type, candidate, request
            )
        return result

    async def _enhance_candidate(
        self,
        artifact_type: ArtifactType,
        candidate: ArtifactCandidate,
        request: ArtifactBuildRequest,
    ) -> ArtifactCandidate:
        assert self.enhancer is not None
        try:
            enhanced = await self.enhancer.enhance(
                candidate, output_language=request.context.task.output_language.value,
            )
            validated = ArtifactCandidate.model_validate(enhanced.model_dump(mode="python"))
            if validated.task_id != candidate.task_id or validated.artifact_type is not artifact_type:
                raise ValueError("enhancer changed artifact identity")
            validated.provenance = validated.provenance.model_copy(
                update={"authoring_source": AuthoringSource.MODEL_ENHANCED}
            )
            return ArtifactCandidate.model_validate(validated.model_dump(mode="python"))
        except Exception as exc:
            summary = sanitize_generation_error_summary(str(exc))
            fallback = candidate.model_copy(deep=True)
            fallback.provenance.warnings.append(f"model enhancement failed: {summary}")
            return fallback
