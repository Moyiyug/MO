"""Compile eight chapter plans from one catalog. Owners do not limit citations."""

from __future__ import annotations

import re

from ..models.evidence import EvidenceItem
from ..models.report_support import (
    ChapterRequirement,
    ChapterSupportPlan,
    NumericSupportBinding,
    ReportPreflightResult,
    ResearchContract,
    SectionEvidencePacketV2,
    SupportCatalog,
    SupportEntry,
)
from ..models.report_v3 import CANONICAL_SECTION_KEYS, ReportConclusionStatus
from ..models.research_artifact import ArtifactType
from ..services.report_context import source_fingerprint
from ..services.report_support_policy import SupportUseError, resolve_support
from ..services.report_v3_renderer import SECTION_ARTIFACT_OWNER

_REQUIREMENTS: dict[str, tuple[tuple[str, str], ...]] = {
    "conclusion": (("conclusion.answer", "assertion"), ("conclusion.scope", "scope")),
    "problem_framing": (("problem_framing.scope", "scope"),),
    "research_landscape": (("research_landscape.attribution", "source_attribution"),),
    "method_comparison": (("method_comparison.compare", "assertion"),),
    "gaps_and_contradictions": (("gaps_and_contradictions.coverage", "gap_notice"),),
    "experiment_plan": (
        ("experiment_plan.proposal", "planned_action"),
        ("experiment_plan.attribution", "source_attribution"),
    ),
    "decision_path": (
        ("decision_path.answer", "assertion"),
        ("decision_path.proposal", "planned_action"),
    ),
    "limitations_and_references": (
        ("limitations_and_references.boundary", "source_attribution"),
    ),
}

_TEMPLATE_EMPHASIS: dict[str, tuple[str, str, str]] = {
    "research_landscape": (
        "research_landscape",
        "research_landscape.coverage",
        "source_attribution",
    ),
    "reproduction_review": (
        "limitations_and_references",
        "limitations_and_references.reproduction",
        "gap_notice",
    ),
    "method_selection": (
        "method_comparison",
        "method_comparison.selection",
        "assertion",
    ),
    "experiment_planning": (
        "experiment_plan",
        "experiment_plan.design",
        "planned_action",
    ),
}

_EXECUTION_LIMIT_RE = re.compile(
    r"\b\d+\s*(?:minutes?|hours?|分钟|小时)\b|needs approval|需审批",
    re.IGNORECASE,
)


def _execution_limit_cannot_frame(contract: ResearchContract, catalog: SupportCatalog) -> bool:
    """A time limit is scope, not a research question."""
    if not catalog.entries:
        return False
    goal = contract.goal.casefold().strip()
    if any(goal and goal in entry.text.casefold() for entry in catalog.entries):
        return False
    return all(_EXECUTION_LIMIT_RE.search(entry.text) for entry in catalog.entries)


def _method_axis_incomplete(contract: ResearchContract, catalog: SupportCatalog) -> bool:
    names = []
    for item in contract.approved_objects:
        name = item.rstrip("/").rsplit("/", 1)[-1].casefold()
        if name:
            names.append(name)
    if len(names) < 2:
        return False
    compared = " ".join(entry.text.casefold() for entry in catalog.entries)
    return any(name not in compared for name in names)


_CEILING_RANK = {
    ReportConclusionStatus.SUPPORTED: 2,
    ReportConclusionStatus.CONDITIONAL: 1,
    ReportConclusionStatus.INSUFFICIENT: 0,
}


UNWRITABLE_PUBLIC_MESSAGE = "Add source material or replan. The section was not sent."
UNWRITABLE_RECOVERY_CODES = {
    "EMPTY_SUPPORT_PACKET": "EVIDENCE_INSUFFICIENT",
    "REQUIREMENT_UNSATISFIED": "SUPPORT_PLAN_INVALID",
}


def assert_section_writable(packet: SectionEvidencePacketV2) -> None:
    """Refuse a paid outline or section call when this chapter cannot be written."""
    from .report_support_policy import SupportUseError, project_anchor_catalog

    if not packet.selected_support_entries or not project_anchor_catalog(packet):
        raise SupportUseError("EMPTY_SUPPORT_PACKET", "section support is empty")
    if packet.chapter_plan.write_disposition == "block":
        raise SupportUseError("REQUIREMENT_UNSATISFIED", "required coverage is missing")
    if packet.chapter_plan.blocking_codes:
        raise SupportUseError("REQUIREMENT_UNSATISFIED", "required coverage is missing")


def finalize_support_outline(outline, contract, preflight) -> tuple[str, ...]:
    """V2 outline check. Teaching overlap is feedback and does not add evidence."""
    from ..models.report_v3 import CANONICAL_SECTION_KEYS

    codes: list[str] = []
    keys = [chapter.section_key for chapter in outline.chapter_plans]
    if keys != list(CANONICAL_SECTION_KEYS):
        codes.append("CANONICAL_SECTION_ORDER_INVALID")
    if outline.language != contract.output_language:
        codes.append("OUTLINE_LANGUAGE_MISMATCH")
    if any(requirement.status == "gap" for chapter in preflight.chapters for requirement in chapter.requirements):
        codes.append("REQUIREMENT_COVERAGE_GAP")
    purposes = [chapter.purpose.casefold().strip() for chapter in outline.chapter_plans]
    if len(purposes) != len(set(purposes)):
        codes.append("TEACHING_SYNONYM")
    return tuple(dict.fromkeys(codes))


def compile_chapter_support(
    contract: ResearchContract,
    catalog: SupportCatalog,
) -> ReportPreflightResult:
    issue_codes: list[str] = []
    if catalog.task_id != contract.task_id or catalog.contract_fingerprint != contract.fingerprint:
        issue_codes.append("SUPPORT_PLAN_INVALID")
    if not contract.goal.strip():
        issue_codes.append("RESEARCH_SCOPE_UNRESOLVED")
    claim_ids: dict[str, str] = {}
    for entry in catalog.entries:
        if entry.claim_id is None:
            continue
        signature = source_fingerprint({"text": entry.text, "label": entry.label})
        previous = claim_ids.get(entry.claim_id)
        if previous is not None and previous != signature:
            issue_codes.append("CLAIM_ID_COLLISION")
        claim_ids[entry.claim_id] = signature
        if (
            entry.kind == "claim"
            and entry.label is not None
            and entry.label.value != "pending"
            and not entry.evidence_refs
        ):
            issue_codes.append("EVIDENCE_REFERENCE_INVALID")
    if _execution_limit_cannot_frame(contract, catalog):
        issue_codes.append("RESEARCH_QUESTION_UNSATISFIED")
    if _method_axis_incomplete(contract, catalog):
        issue_codes.append("APPROVED_OBJECT_COVERAGE_GAP")
    chapters = tuple(
        _chapter(contract, catalog, section_key) for section_key in CANONICAL_SECTION_KEYS
    )
    disposition = _disposition(contract, catalog, chapters, issue_codes)
    return ReportPreflightResult(
        disposition=disposition,
        issue_codes=tuple(dict.fromkeys(issue_codes)),
        chapters=chapters,
        fingerprint=source_fingerprint(
            {
                "disposition": disposition,
                "issues": issue_codes,
                "chapters": [item.dependency_fingerprint for item in chapters],
            }
        ),
    )


def build_section_packet(
    contract: ResearchContract,
    catalog: SupportCatalog,
    chapter: ChapterSupportPlan,
    evidence: list[EvidenceItem],
) -> SectionEvidencePacketV2:
    selected: list[SupportEntry] = []
    for support_id in chapter.support_ids:
        entry = resolve_support(catalog, support_id, _primary_use(chapter, support_id))
        selected.append(entry)
    evidence_ids = {
        ref.evidence_id for entry in selected for ref in entry.evidence_refs
    }
    relations = tuple(
        relation
        for relation in catalog.relations
        if set(relation.subject_support_ids) & set(chapter.support_ids)
        or relation.kind == "contradiction"
        and chapter.section_key in {"gaps_and_contradictions", "conclusion", "decision_path"}
    )
    for relation in relations:
        evidence_ids.update(ref.evidence_id for ref in relation.evidence_refs)
    chosen_evidence = tuple(
        item for item in evidence if item.id in evidence_ids and item.task_id == contract.task_id
    )
    from .reader_report_evidence import extract_numeric_observations

    observations, _forbidden = extract_numeric_observations(list(chosen_evidence))
    bindings = []
    for observation in observations:
        context = observation.context
        fingerprint = source_fingerprint(
            {
                "value": observation.value,
                "unit": observation.unit,
                "context": (
                    context.model_dump(mode="json")
                    if hasattr(context, "model_dump")
                    else context
                ),
                "evidence_ids": list(observation.evidence_ids),
            }
        )
        for entry in selected:
            if not any(ref.evidence_id in observation.evidence_ids for ref in entry.evidence_refs):
                continue
            kind = {
                "proposal": "planned",
                "constraint": "constraint",
                "source_observation": "evaluated",
            }.get(entry.kind, "observed")
            bindings.append(
                {
                    "observation_fingerprint": fingerprint,
                    "support_id": entry.support_id,
                    "quantity_kind": kind,
                }
            )
    packet = {
        "task_id": contract.task_id,
        "section_key": chapter.section_key,
        "contract_fingerprint": contract.fingerprint,
        "support_ids": list(chapter.support_ids),
        "evidence_ids": [item.id for item in chosen_evidence],
    }
    return SectionEvidencePacketV2(
        task_id=contract.task_id,
        section_key=chapter.section_key,
        contract_fingerprint=contract.fingerprint,
        chapter_plan=chapter,
        selected_support_entries=tuple(selected),
        evidence=chosen_evidence,
        relations=relations,
        allowed_numeric_observations=tuple(observations),
        numeric_support_bindings=tuple(
            NumericSupportBinding.model_validate(item) for item in bindings
        ),
        fingerprint=source_fingerprint(packet),
    )


def server_outline_issues(central_question: str, contract: ResearchContract) -> tuple[str, ...]:
    """A research question does not have to name a repository."""
    approved = {item.casefold() for item in contract.approved_objects}
    approved_names = {item.rstrip("/").rsplit("/", 1)[-1].casefold() for item in approved}
    issues: list[str] = []
    for token in central_question.replace("，", " ").replace(",", " ").split():
        if token.count("/") == 1 and token.casefold() not in approved_names:
            if not any(token.casefold() in item for item in approved):
                issues.append("RESEARCH_OBJECT_MISMATCH")
    return tuple(dict.fromkeys(issues))


def _chapter(
    contract: ResearchContract,
    catalog: SupportCatalog,
    section_key: str,
) -> ChapterSupportPlan:
    requirements: list[ChapterRequirement] = []
    support_ids: list[str] = []
    pairs = list(_REQUIREMENTS[section_key])
    emphasis = _TEMPLATE_EMPHASIS.get(contract.template)
    if emphasis is not None and emphasis[0] == section_key:
        pairs.append((emphasis[1], emphasis[2]))
    for requirement_id, required_use in pairs:
        matched = tuple(
            entry.support_id
            for entry in catalog.entries
            if _support_matches(
                catalog, section_key, entry, requirement_id, required_use
            )
        )
        # Preserve explicit requirement links first, then compatible uses once.
        chosen = tuple(dict.fromkeys(matched))
        gap_ids = tuple(
            entry.support_id for entry in catalog.entries
            if entry.support_id in chosen and entry.kind == "gap"
        )
        status = _requirement_status(required_use, chosen, catalog)
        requirements.append(
            ChapterRequirement(
                requirement_id=requirement_id,
                purpose=f"{contract.template}:{requirement_id}",
                required_use=required_use,  # type: ignore[arg-type]
                support_ids=chosen,
                gap_ids=gap_ids,
                status=status,
            )
        )
        support_ids.extend(chosen)
    support_ids = list(dict.fromkeys(support_ids))
    ceiling = _ceiling(section_key, catalog, requirements)
    if support_ids:
        write_disposition = "write"
        blocking_codes: tuple[str, ...] = ()
    else:
        write_disposition = "block"
        blocking_codes = ("EMPTY_SUPPORT_PACKET",)
    fingerprint = source_fingerprint(
        {
            "section_key": section_key,
            "support_ids": support_ids,
            "statuses": [item.status for item in requirements],
            "ceiling": ceiling.value,
            "write_disposition": write_disposition,
            "blocking_codes": list(blocking_codes),
        }
    )
    return ChapterSupportPlan(
        section_key=section_key,  # type: ignore[arg-type]
        owner_artifact_type=SECTION_ARTIFACT_OWNER[section_key],
        requirements=tuple(requirements),
        support_ids=tuple(support_ids),
        conclusion_ceiling=ceiling,
        dependency_fingerprint=fingerprint,
        write_disposition=write_disposition,  # type: ignore[arg-type]
        blocking_codes=blocking_codes,
    )


def _support_matches(
    catalog: SupportCatalog,
    section_key: str,
    entry: SupportEntry,
    requirement_id: str,
    required_use: str,
) -> bool:
    linked = requirement_id in entry.affected_requirement_ids
    cited = required_use in entry.allowed_uses and _section_may_cite(section_key, entry)
    if not linked and not cited:
        return False
    try:
        resolve_support(catalog, entry.support_id, required_use)
    except SupportUseError:
        return False
    return True


def _section_may_cite(section_key: str, entry: SupportEntry) -> bool:
    if section_key == "experiment_plan" and entry.kind in {"proposal", "gap", "source_observation"}:
        return True
    if section_key == "gaps_and_contradictions" and entry.kind in {"gap", "claim"}:
        return True
    if section_key in {"conclusion", "decision_path"} and (
        "conclusion.answer" in entry.affected_requirement_ids
        or "decision_path.answer" in entry.affected_requirement_ids
        or "decision_path.proposal" in entry.affected_requirement_ids
        or "method_comparison.compare" in entry.affected_requirement_ids
    ):
        return True
    return False


def _requirement_status(
    required_use: str,
    support_ids: tuple[str, ...],
    catalog: SupportCatalog,
) -> str:
    if not support_ids:
        return "gap" if required_use == "gap_notice" else "bounded"
    entries = [item for item in catalog.entries if item.support_id in support_ids]
    if required_use == "assertion" and any(item.kind == "claim" and item.evidence_refs for item in entries):
        return "supported"
    if any(item.kind == "gap" for item in entries) and required_use == "gap_notice":
        return "gap"
    return "bounded"


def _ceiling(section_key: str, catalog: SupportCatalog, requirements: list[ChapterRequirement]) -> ReportConclusionStatus:
    contradicted = any(
        relation.kind == "contradiction"
        and section_key in {"conclusion", "decision_path", "method_comparison"}
        for relation in catalog.relations
    )
    if contradicted:
        return ReportConclusionStatus.INSUFFICIENT
    if any(item.status == "supported" and item.required_use == "assertion" for item in requirements):
        return ReportConclusionStatus.CONDITIONAL
    return ReportConclusionStatus.INSUFFICIENT


def _disposition(contract, catalog, chapters, issue_codes: list[str]) -> str:
    if issue_codes:
        if "RESEARCH_SCOPE_UNRESOLVED" in issue_codes and not any(
            code in issue_codes
            for code in ("CLAIM_ID_COLLISION", "EVIDENCE_REFERENCE_INVALID", "SUPPORT_PLAN_INVALID")
        ):
            return "waiting_user"
        return "invalid"
    if any(relation.kind == "contradiction" for relation in catalog.relations) and not contract.goal:
        return "waiting_user"
    if not any(chapter.support_ids for chapter in chapters):
        return "bounded"
    if all(
        requirement.status == "supported"
        for chapter in chapters
        for requirement in chapter.requirements
    ):
        return "ready"
    return "bounded"


def _primary_use(chapter: ChapterSupportPlan, support_id: str) -> str:
    for requirement in chapter.requirements:
        if support_id in requirement.support_ids:
            return requirement.required_use
    return "gap_notice"


def tighten_ceiling(before: ReportConclusionStatus, after: ReportConclusionStatus) -> bool:
    return _CEILING_RANK[after] < _CEILING_RANK[before]
