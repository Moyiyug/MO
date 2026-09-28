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
from ..models.research_artifact import (
    ArtifactType,
    coverage_gap_is_citable,
    evidence_belongs_to_repo,
)
from ..services.report_context import source_fingerprint
from ..services.report_support_policy import SupportUseError, resolve_support
from ..services.report_v3_renderer import SECTION_ARTIFACT_OWNER

# One registry. Catalog producers and chapter consumers share these ids.
REQUIREMENT_CONCLUSION_ANSWER = "conclusion.answer"
REQUIREMENT_CONCLUSION_SCOPE = "conclusion.scope"
REQUIREMENT_PROBLEM_QUESTION = "problem_framing.question"
REQUIREMENT_PROBLEM_SCOPE = "problem_framing.scope"
REQUIREMENT_PROBLEM_CRITERIA = "problem_framing.criteria"
REQUIREMENT_LANDSCAPE_ATTRIBUTION = "research_landscape.attribution"
REQUIREMENT_LANDSCAPE_RELATION = "research_landscape.relation"
REQUIREMENT_LANDSCAPE_COVERAGE = "research_landscape.coverage"
REQUIREMENT_COMPARE = "method_comparison.compare"
REQUIREMENT_SELECTION = "method_comparison.selection"
REQUIREMENT_GAPS = "gaps_and_contradictions.coverage"
REQUIREMENT_EXPERIMENT_PROPOSAL = "experiment_plan.proposal"
REQUIREMENT_EXPERIMENT_ATTRIBUTION = "experiment_plan.attribution"
REQUIREMENT_EXPERIMENT_DESIGN = "experiment_plan.design"
REQUIREMENT_DECISION_ANSWER = "decision_path.answer"
REQUIREMENT_DECISION_PROPOSAL = "decision_path.proposal"
REQUIREMENT_DECISION_ALTERNATIVE = "decision_path.alternative"
REQUIREMENT_LIMITATIONS_BOUNDARY = "limitations_and_references.boundary"
REQUIREMENT_LIMITATIONS_REPRODUCTION = "limitations_and_references.reproduction"

EXPERIMENT_PLAN_SLOTS = (
    "baseline",
    "variables",
    "data",
    "metrics",
    "resources",
    "falsification",
)

_REQUIREMENTS: dict[str, tuple[tuple[str, str], ...]] = {
    "conclusion": (
        (REQUIREMENT_CONCLUSION_ANSWER, "assertion"),
        (REQUIREMENT_CONCLUSION_SCOPE, "scope"),
    ),
    "problem_framing": (
        (REQUIREMENT_PROBLEM_QUESTION, "scope"),
        (REQUIREMENT_PROBLEM_SCOPE, "scope"),
        (REQUIREMENT_PROBLEM_CRITERIA, "scope"),
    ),
    "research_landscape": (
        (REQUIREMENT_LANDSCAPE_ATTRIBUTION, "source_attribution"),
        (REQUIREMENT_LANDSCAPE_RELATION, "source_attribution"),
    ),
    "method_comparison": ((REQUIREMENT_COMPARE, "assertion"),),
    "gaps_and_contradictions": ((REQUIREMENT_GAPS, "gap_notice"),),
    "experiment_plan": (
        (REQUIREMENT_EXPERIMENT_PROPOSAL, "planned_action"),
        (REQUIREMENT_EXPERIMENT_ATTRIBUTION, "source_attribution"),
    ),
    "decision_path": (
        (REQUIREMENT_DECISION_ANSWER, "assertion"),
        (REQUIREMENT_DECISION_PROPOSAL, "planned_action"),
        (REQUIREMENT_DECISION_ALTERNATIVE, "planned_action"),
    ),
    "limitations_and_references": (
        (REQUIREMENT_LIMITATIONS_BOUNDARY, "source_attribution"),
    ),
}

_TEMPLATE_EMPHASIS: dict[str, tuple[str, str, str]] = {
    "research_landscape": (
        "research_landscape",
        REQUIREMENT_LANDSCAPE_COVERAGE,
        "source_attribution",
    ),
    "reproduction_review": (
        "limitations_and_references",
        REQUIREMENT_LIMITATIONS_REPRODUCTION,
        "gap_notice",
    ),
    "method_selection": (
        "method_comparison",
        REQUIREMENT_SELECTION,
        "planned_action",
    ),
    "experiment_planning": (
        "experiment_plan",
        REQUIREMENT_EXPERIMENT_DESIGN,
        "planned_action",
    ),
}

CHAPTER_REQUIREMENTS = _REQUIREMENTS
TEMPLATE_EMPHASIS = _TEMPLATE_EMPHASIS

# These requirements are not satisfied by a compatible use cited from another id.
_EXPLICIT_REQUIREMENTS = frozenset(
    {
        REQUIREMENT_PROBLEM_QUESTION,
        REQUIREMENT_PROBLEM_CRITERIA,
        REQUIREMENT_LANDSCAPE_RELATION,
        REQUIREMENT_SELECTION,
        REQUIREMENT_DECISION_ALTERNATIVE,
        REQUIREMENT_EXPERIMENT_DESIGN,
        REQUIREMENT_LIMITATIONS_REPRODUCTION,
    }
)

_EXECUTION_LIMIT_RE = re.compile(
    r"\b\d+\s*(?:minutes?|hours?|分钟|小时)\b|needs approval|需审批|"
    r"max_runtime_minutes|最长运行时间",
    re.IGNORECASE,
)
_UNCONDITIONAL_RE = re.compile(
    r"最佳|best overall|best method|无条件推荐",
    re.IGNORECASE,
)
_URL_COUNT_RE = re.compile(
    r"^(?:\d+\s+urls?|url count\b.*)$",
    re.IGNORECASE,
)


def _is_execution_limit(text: str) -> bool:
    return bool(_EXECUTION_LIMIT_RE.search(text))


def _github_repos(contract: ResearchContract) -> list[str]:
    return [item for item in contract.approved_objects if "github.com" in item.casefold()]


def _ref_matches(entry: SupportEntry, repo_url: str) -> bool:
    return any(
        evidence_belongs_to_repo(ref, repo_url) or evidence_belongs_to_repo(repo_url, ref)
        for ref in entry.object_refs
    )


def _is_explicit_gap(entry: SupportEntry) -> bool:
    if entry.kind == "gap":
        return True
    label = entry.label.value if entry.label is not None else ""
    return entry.kind == "claim" and label == "pending" and "gap_notice" in entry.allowed_uses


def _is_citable_gap(entry: SupportEntry) -> bool:
    return _is_explicit_gap(entry) and coverage_gap_is_citable(entry.text)


def _is_comparison_assertion(entry: SupportEntry) -> bool:
    label = entry.label.value if entry.label is not None else ""
    return (
        entry.kind == "claim"
        and label not in {"", "pending"}
        and "assertion" in entry.allowed_uses
        and bool(entry.evidence_refs)
        and bool(entry.object_refs)
        and bool(entry.criterion_id)
    )


def _is_conditional_proposal(entry: SupportEntry) -> bool:
    if entry.kind != "proposal" or "planned_action" not in entry.allowed_uses:
        return False
    if "assertion" in entry.allowed_uses or _UNCONDITIONAL_RE.search(entry.text):
        return False
    lowered = entry.text.casefold()
    return "条件：" in entry.text or "condition:" in lowered


def _explicit_question(contract: ResearchContract, catalog: SupportCatalog) -> bool:
    goal = contract.goal.casefold().strip()
    for entry in catalog.entries:
        if _is_execution_limit(entry.text):
            continue
        if REQUIREMENT_PROBLEM_QUESTION in entry.affected_requirement_ids:
            return True
        if goal and entry.text.casefold().strip() == goal:
            return True
    return False


def _execution_limit_cannot_frame(contract: ResearchContract, catalog: SupportCatalog) -> bool:
    """A time budget is not a research question, even when other notes exist."""
    if not catalog.entries or not contract.goal.strip():
        return False
    return not _explicit_question(contract, catalog)


def _comparison_axis_entries(catalog: SupportCatalog) -> list[SupportEntry]:
    """Comparison rows only. A run-log gap's repo list is not an axis."""
    return [
        entry
        for entry in catalog.entries
        if entry.criterion_id
        and entry.criterion_id not in EXPERIMENT_PLAN_SLOTS
        and entry.object_refs
        and (_is_comparison_assertion(entry) or _is_explicit_gap(entry))
    ]


def _shared_criteria(catalog: SupportCatalog, repos: list[str]) -> set[str]:
    """A shared criterion is one the comparison actually places on two repos."""
    covered: dict[str, set[str]] = {}
    for entry in _comparison_axis_entries(catalog):
        holders = covered.setdefault(entry.criterion_id or "", set())
        holders.update(repo for repo in repos if _ref_matches(entry, repo))
    return {criterion for criterion, holders in covered.items() if len(holders) >= 2}


def _recorded_contradiction_entries(catalog: SupportCatalog) -> list[SupportEntry]:
    """Both sides of a recorded conflict. Absence of a row is not a side."""
    by_id = {entry.support_id: entry for entry in catalog.entries}
    chosen: list[SupportEntry] = []
    for relation in catalog.relations:
        if relation.kind != "contradiction":
            continue
        sides = [
            by_id[support_id]
            for support_id in relation.subject_support_ids
            if support_id in by_id
        ]
        if len(sides) < 2:
            continue
        chosen.extend(sides)
    return chosen


def _method_axis_incomplete(contract: ResearchContract, catalog: SupportCatalog) -> bool:
    """Repo-name text and a run-log gap do not cover a shared comparison axis."""
    repos = _github_repos(contract)
    if len(repos) < 2:
        return False
    if not _comparison_axis_entries(catalog):
        return True
    shared = _shared_criteria(catalog, repos)
    if not shared:
        return False
    for repo in repos:
        for criterion in shared:
            covered = any(
                _ref_matches(entry, repo)
                and entry.criterion_id == criterion
                and (_is_comparison_assertion(entry) or _is_explicit_gap(entry))
                for entry in _comparison_axis_entries(catalog)
            )
            if not covered:
                return True
    return False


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


def _packet_has_citable_gap(packet: SectionEvidencePacketV2) -> bool:
    return any(_is_citable_gap(entry) for entry in packet.selected_support_entries)


def assert_section_writable(packet: SectionEvidencePacketV2) -> None:
    """Refuse a paid outline or section call when this chapter cannot be written."""
    from .report_support_policy import SupportUseError, project_anchor_catalog

    if not packet.selected_support_entries or not project_anchor_catalog(packet):
        raise SupportUseError("EMPTY_SUPPORT_PACKET", "section support is empty")
    disposition = packet.chapter_plan.write_disposition
    if disposition == "bounded_gap" and not _packet_has_citable_gap(packet):
        raise SupportUseError("REQUIREMENT_UNSATISFIED", "required coverage is missing")
    if disposition == "block" or packet.chapter_plan.blocking_codes:
        raise SupportUseError("REQUIREMENT_UNSATISFIED", "required coverage is missing")
    if disposition not in {"write", "bounded_gap"}:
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
        entry = next(item for item in catalog.entries if item.support_id == support_id)
        use = _primary_use(chapter, support_id)
        if use not in entry.allowed_uses and entry.allowed_uses:
            use = entry.allowed_uses[0]
        selected.append(resolve_support(catalog, support_id, use))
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


def _unique_entries(entries: list[SupportEntry]) -> list[SupportEntry]:
    chosen: list[SupportEntry] = []
    seen: set[str] = set()
    for entry in entries:
        if entry.support_id in seen:
            continue
        seen.add(entry.support_id)
        chosen.append(entry)
    return chosen


def _use_satisfied(
    requirement_id: str,
    required_use: str,
    matched: list[SupportEntry],
    contract: ResearchContract,
    catalog: SupportCatalog,
) -> bool:
    if requirement_id == REQUIREMENT_CONCLUSION_ANSWER:
        return any(
            (
                entry.kind == "claim"
                and "assertion" in entry.allowed_uses
                and entry.evidence_refs
                and (entry.label is None or entry.label.value != "pending")
                and not _is_execution_limit(entry.text)
            )
            or _is_conditional_proposal(entry)
            for entry in matched
            if REQUIREMENT_CONCLUSION_ANSWER in entry.affected_requirement_ids
            or _is_conditional_proposal(entry)
        )
    if requirement_id == REQUIREMENT_CONCLUSION_SCOPE:
        return any(not _is_execution_limit(entry.text) for entry in matched)
    if requirement_id == REQUIREMENT_PROBLEM_QUESTION:
        return any(
            REQUIREMENT_PROBLEM_QUESTION in entry.affected_requirement_ids
            and not _is_execution_limit(entry.text)
            for entry in matched
        ) or _explicit_question(contract, catalog)
    if requirement_id == REQUIREMENT_PROBLEM_SCOPE:
        return any(not _is_execution_limit(entry.text) for entry in matched)
    if requirement_id == REQUIREMENT_PROBLEM_CRITERIA:
        return any(
            REQUIREMENT_PROBLEM_CRITERIA in entry.affected_requirement_ids
            and not _is_execution_limit(entry.text)
            for entry in matched
        )
    if requirement_id == REQUIREMENT_LANDSCAPE_RELATION:
        return any(
            REQUIREMENT_LANDSCAPE_RELATION in entry.affected_requirement_ids
            and entry.evidence_refs
            and not _is_explicit_gap(entry)
            for entry in matched
        )
    if requirement_id == REQUIREMENT_COMPARE:
        assertions = [entry for entry in matched if _is_comparison_assertion(entry)]
        repos = _github_repos(contract)
        if len(repos) < 2:
            return bool(assertions) or any(
                entry.kind == "claim"
                and "assertion" in entry.allowed_uses
                and entry.evidence_refs
                and (entry.label is None or entry.label.value != "pending")
                for entry in matched
            )
        shared = _shared_criteria(catalog, repos)
        if not shared:
            return False
        return all(
            any(
                _is_comparison_assertion(entry)
                and _ref_matches(entry, repo)
                and entry.criterion_id == criterion
                for entry in matched
            )
            for repo in repos
            for criterion in shared
        )
    if requirement_id == REQUIREMENT_SELECTION:
        return any(
            _is_conditional_proposal(entry)
            and REQUIREMENT_SELECTION in entry.affected_requirement_ids
            and entry.depends_on
            for entry in matched
        )
    if requirement_id == REQUIREMENT_GAPS:
        if any(_is_citable_gap(entry) for entry in matched):
            return True
        selected = {entry.support_id for entry in matched}
        for relation in catalog.relations:
            if relation.kind != "contradiction":
                continue
            sides = [
                support_id
                for support_id in relation.subject_support_ids
                if any(entry.support_id == support_id for entry in catalog.entries)
            ]
            if len(sides) >= 2 and set(sides) <= selected:
                return True
        return False
    if requirement_id == REQUIREMENT_EXPERIMENT_PROPOSAL:
        slots = {
            entry.criterion_id
            for entry in matched
            if entry.criterion_id in EXPERIMENT_PLAN_SLOTS
            and "planned_action" in entry.allowed_uses
        }
        return set(EXPERIMENT_PLAN_SLOTS) <= slots
    if requirement_id == REQUIREMENT_EXPERIMENT_DESIGN:
        return any(
            REQUIREMENT_EXPERIMENT_DESIGN in entry.affected_requirement_ids
            and "planned_action" in entry.allowed_uses
            for entry in matched
        )
    if requirement_id == REQUIREMENT_DECISION_ANSWER:
        return any(
            entry.kind == "claim"
            and entry.evidence_refs
            and (entry.label is None or entry.label.value != "pending")
            and not _is_execution_limit(entry.text)
            for entry in matched
        )
    if requirement_id == REQUIREMENT_DECISION_PROPOSAL:
        return any(_is_conditional_proposal(entry) for entry in matched)
    if requirement_id == REQUIREMENT_DECISION_ALTERNATIVE:
        if len(_github_repos(contract)) < 2:
            return True
        return any(
            REQUIREMENT_DECISION_ALTERNATIVE in entry.affected_requirement_ids
            for entry in matched
        )
    if requirement_id == REQUIREMENT_LIMITATIONS_BOUNDARY:
        return any(not _URL_COUNT_RE.match(entry.text.strip()) for entry in matched)
    if required_use == "gap_notice":
        return any(_is_explicit_gap(entry) for entry in matched)
    return bool(matched)


def _chapter(
    contract: ResearchContract,
    catalog: SupportCatalog,
    section_key: str,
) -> ChapterSupportPlan:
    requirements: list[ChapterRequirement] = []
    support_ids: list[str] = []
    satisfied_flags: list[bool] = []
    pairs = list(_REQUIREMENTS[section_key])
    emphasis = _TEMPLATE_EMPHASIS.get(contract.template)
    if emphasis is not None and emphasis[0] == section_key:
        pairs.append((emphasis[1], emphasis[2]))
    for requirement_id, required_use in pairs:
        matched_entries = [
            entry
            for entry in catalog.entries
            if _support_matches(
                catalog, section_key, entry, requirement_id, required_use
            )
        ]
        gap_entries = [
            entry
            for entry in catalog.entries
            if requirement_id in entry.affected_requirement_ids and _is_citable_gap(entry)
        ]
        # An empty comparison stays empty. A gap is cited only beside a real claim.
        if requirement_id == REQUIREMENT_COMPARE and not any(
            _is_comparison_assertion(entry)
            or (
                entry.kind == "claim"
                and "assertion" in entry.allowed_uses
                and entry.evidence_refs
                and (entry.label is None or entry.label.value != "pending")
            )
            for entry in matched_entries
        ):
            gap_entries = []
        conditional = []
        if requirement_id == REQUIREMENT_CONCLUSION_ANSWER:
            conditional = [
                entry
                for entry in catalog.entries
                if _is_conditional_proposal(entry)
                and REQUIREMENT_CONCLUSION_ANSWER in entry.affected_requirement_ids
            ]
        contradiction_entries = (
            _recorded_contradiction_entries(catalog)
            if requirement_id == REQUIREMENT_GAPS
            else []
        )
        chosen_entries = _unique_entries(
            [*matched_entries, *gap_entries, *conditional, *contradiction_entries]
        )
        matched_entries = _unique_entries([*matched_entries, *conditional])
        if requirement_id == REQUIREMENT_GAPS:
            matched_entries = chosen_entries
        chosen = tuple(entry.support_id for entry in chosen_entries)
        gap_ids = tuple(
            entry.support_id for entry in chosen_entries if _is_explicit_gap(entry)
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
        satisfied_flags.append(
            _use_satisfied(
                requirement_id,
                required_use,
                matched_entries,
                contract,
                catalog,
            )
        )
    support_ids = list(dict.fromkeys(support_ids))
    ceiling = _ceiling(section_key, catalog, requirements)
    if not support_ids:
        write_disposition = "block"
        blocking_codes: tuple[str, ...] = ("EMPTY_SUPPORT_PACKET",)
    elif all(satisfied_flags):
        write_disposition = "write"
        blocking_codes = ()
    elif _bounded_requirements(requirements, satisfied_flags, catalog):
        write_disposition = "bounded_gap"
        blocking_codes = ()
    else:
        write_disposition = "block"
        blocking_codes = ("REQUIREMENT_UNSATISFIED",)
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


def _bounded_requirements(requirements, satisfied_flags, catalog: SupportCatalog) -> bool:
    """A bounded chapter cites a real gap for every unsatisfied requirement."""
    by_id = {entry.support_id: entry for entry in catalog.entries}
    if not satisfied_flags or all(satisfied_flags):
        return False
    for requirement, satisfied in zip(requirements, satisfied_flags, strict=True):
        if satisfied:
            continue
        cited = [
            by_id[support_id]
            for support_id in requirement.support_ids
            if support_id in by_id and _is_citable_gap(by_id[support_id])
        ]
        if not cited:
            return False
    return True


def _support_matches(
    catalog: SupportCatalog,
    section_key: str,
    entry: SupportEntry,
    requirement_id: str,
    required_use: str,
) -> bool:
    linked = requirement_id in entry.affected_requirement_ids
    if requirement_id in _EXPLICIT_REQUIREMENTS:
        if not linked:
            return False
    else:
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
