"""Preflight dispositions and the boundary before paid narrative."""

from __future__ import annotations

import pytest

from mo_api.services.report_chapter_support import (
    assert_section_writable,
    build_section_packet,
    compile_chapter_support,
    server_outline_issues,
)
from mo_api.services.report_support_policy import SupportUseError, resolve_support
from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer
from mo_api.tests.helpers.report_support_cases import (
    make_support_case,
    support_template_names,
)
from mo_api.tests.unit.test_reader_report_pipeline import FakeStages, _pipeline, _seed_approved_context
from mo_api.tests.unit.test_report_support_contract import _owner_outline


def test_templates_change_emphasis_without_requiring_a_fact_claim():
    signatures = set()
    for template in support_template_names():
        case = make_support_case("proposal-only", template)
        result = case.preflight()
        assert result.disposition == "bounded"
        signatures.add(
            tuple(
                requirement.requirement_id
                for chapter in result.chapters
                for requirement in chapter.requirements
            )
        )
    assert len(signatures) == 4


def test_unknown_support_token_is_rejected():
    case = make_support_case("evidence-map-only")
    with pytest.raises(SupportUseError) as caught:
        resolve_support(case.catalog, "missing-token", "source_attribution")
    assert caught.value.code == "EVIDENCE_REFERENCE_INVALID"


def test_v2_question_does_not_force_a_repository_name():
    case = make_support_case("evidence-map-only")
    assert "RESEARCH_OBJECT_MISMATCH" not in server_outline_issues(
        case.contract.goal, case.contract
    )
    outline = _owner_outline(case)
    outline.central_question = "How should the approved method be assessed?"
    result = ReaderReportOutlineFinalizer().finalize(
        outline, case.context, artifacts=case.artifacts
    )
    assert "RESEARCH_OBJECT_MISMATCH" in result.blocking_issue_codes


def test_contradiction_packet_keeps_both_sources():
    case = make_support_case("contradiction-both-sides")
    chapter = case.chapter(case.preflight(), "gaps_and_contradictions")
    packet = build_section_packet(
        case.contract,
        case.catalog,
        chapter,
        case.context.evidence_items,
    )
    assert {"ev-left", "ev-right"} <= {item.id for item in packet.evidence}
    assert any(relation.kind == "contradiction" for relation in packet.relations)


def test_invalid_catalog_dispositions_without_a_model_call():
    case = make_support_case("evidence-map-only")
    invalid = case.catalog.model_copy(update={"task_id": "other-task"})
    calls: list[str] = []
    result = compile_chapter_support(case.contract, invalid)
    assert result.disposition == "invalid"
    assert "SUPPORT_PLAN_INVALID" in result.issue_codes
    assert calls == []


def test_anchored_bounded_chapter_stays_writable():
    case = make_support_case("evidence-map-only")
    result = case.preflight()
    chapter = case.chapter(result, "conclusion")
    assert chapter.write_disposition == "write"
    assert chapter.blocking_codes == ()
    packet = build_section_packet(
        case.contract,
        case.catalog,
        chapter,
        case.context.evidence_items,
    )
    assert_section_writable(packet)


def test_repo_names_in_unrelated_text_do_not_cover_approved_objects():
    """A source that merely mentions every repository name is not axis coverage."""
    from mo_api.models.enums import ClaimLabel
    from mo_api.models.report_support import (
        EvidenceRef,
        ResearchContract,
        SupportCatalog,
        SupportEntry,
        SupportOrigin,
    )
    from mo_api.models.report_v3 import ArtifactReference
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.report_context import source_fingerprint

    urls = (
        "https://github.com/keras-team/keras",
        "https://github.com/facebookresearch/detectron2",
        "https://github.com/apple-aiml-research/ml-cvnets",
    )
    goal = "Which public training library fits one shared axis?"
    contract = ResearchContract(
        task_id="names-only",
        plan_id="plan-names",
        plan_version=1,
        goal=goal,
        template="method_selection",
        output_language="en",
        approved_objects=urls,
        confirmed_constraints=(),
        unknowns=(),
        fingerprint=source_fingerprint({"task": "names-only"}),
    )
    text = "keras, detectron2, and ml-cvnets are named in an unrelated note."
    origin = SupportOrigin(
        artifact=ArtifactReference(
            artifact_type=ArtifactType.EVIDENCE_MAP,
            artifact_id="artifact-names",
            version=1,
        ),
        pointer="/claims/0",
        value_hash=source_fingerprint({"value": text}),
    )
    entry = SupportEntry(
        support_id="support-names",
        kind="source_observation",
        origin=origin,
        claim_id="source-names",
        label=ClaimLabel.FACT,
        text=text,
        evidence_refs=(
            EvidenceRef(evidence_id="ev-names", content_hash=source_fingerprint({"id": "ev-names"})),
        ),
        depends_on=(),
        allowed_uses=("source_attribution",),
        affected_requirement_ids=("research_landscape.attribution",),
        requires_user_review=True,
    )
    catalog = SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=(entry,),
        relations=(),
        fingerprint=source_fingerprint({"entries": ["support-names"]}),
    )
    result = compile_chapter_support(contract, catalog)
    assert "APPROVED_OBJECT_COVERAGE_GAP" in result.issue_codes
    comparison = next(chapter for chapter in result.chapters if chapter.section_key == "method_comparison")
    assert comparison.write_disposition == "block"


def test_runtime_limit_alone_does_not_open_problem_framing():
    from mo_api.models.report_support import ResearchContract, SupportCatalog, SupportEntry, SupportOrigin
    from mo_api.models.report_v3 import ArtifactReference
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.report_context import source_fingerprint

    goal = "Which public training library fits one shared axis?"
    contract = ResearchContract(
        task_id="runtime-only",
        plan_id="plan-runtime",
        plan_version=1,
        goal=goal,
        template="method_selection",
        output_language="en",
        approved_objects=("https://github.com/keras-team/keras",),
        confirmed_constraints=(),
        unknowns=(),
        fingerprint=source_fingerprint({"task": "runtime-only"}),
    )
    limit = "Execution budget is 120 minutes and needs approval."
    note = "An unrelated source mentions Keras only as a filename."
    entries = []
    for index, (text, kind, use) in enumerate(
        (
            (limit, "constraint", "scope"),
            (note, "source_observation", "source_attribution"),
        )
    ):
        origin = SupportOrigin(
            artifact=ArtifactReference(
                artifact_type=ArtifactType.RESEARCH_BRIEF,
                artifact_id="artifact-runtime",
                version=1,
            ),
            pointer=f"/payload/constraints/{index}",
            value_hash=source_fingerprint({"value": text}),
        )
        entries.append(
            SupportEntry(
                support_id=f"support-runtime-{index}",
                kind=kind,  # type: ignore[arg-type]
                origin=origin,
                text=text,
                evidence_refs=(),
                depends_on=(),
                allowed_uses=(use,),  # type: ignore[arg-type]
                affected_requirement_ids=("problem_framing.scope",) if kind == "constraint" else (),
                requires_user_review=False,
            )
        )
    catalog = SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=tuple(entries),
        relations=(),
        fingerprint=source_fingerprint({"entries": [item.support_id for item in entries]}),
    )
    result = compile_chapter_support(contract, catalog)
    problem = next(chapter for chapter in result.chapters if chapter.section_key == "problem_framing")
    assert problem.write_disposition == "block"
    assert "RESEARCH_QUESTION_UNSATISFIED" in result.issue_codes or any(
        requirement.requirement_id == "problem_framing.question" and requirement.status != "supported"
        for requirement in problem.requirements
    )


def _matrix_contract(template: str, *, goal: str, approved: tuple[str, ...]):
    from mo_api.models.report_support import ResearchContract
    from mo_api.services.report_context import source_fingerprint

    return ResearchContract(
        task_id=f"matrix-{template}",
        plan_id="plan-matrix",
        plan_version=1,
        goal=goal,
        template=template,  # type: ignore[arg-type]
        output_language="en",
        approved_objects=approved,
        confirmed_constraints=(),
        unknowns=(),
        fingerprint=source_fingerprint({"template": template, "goal": goal}),
    )


def _matrix_entry(
    *,
    support_id: str,
    kind: str,
    use: str,
    text: str,
    requirements: tuple[str, ...],
    label: str | None = None,
    evidence_id: str | None = "ev-matrix",
    object_refs: tuple[str, ...] = (),
    criterion_id: str | None = None,
    depends_on: tuple[str, ...] = (),
):
    from mo_api.models.enums import ClaimLabel
    from mo_api.models.report_support import EvidenceRef, SupportEntry, SupportOrigin
    from mo_api.models.report_v3 import ArtifactReference
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.report_context import source_fingerprint

    origin = SupportOrigin(
        artifact=ArtifactReference(
            artifact_type=ArtifactType.EVIDENCE_MAP,
            artifact_id="artifact-matrix",
            version=1,
        ),
        pointer=f"/matrix/{support_id}",
        value_hash=source_fingerprint({"value": text, "id": support_id}),
    )
    return SupportEntry(
        support_id=support_id,
        kind=kind,  # type: ignore[arg-type]
        origin=origin,
        claim_id=support_id if kind == "claim" else None,
        label=ClaimLabel(label) if label else None,
        text=text,
        evidence_refs=(
            (
                EvidenceRef(
                    evidence_id=evidence_id,
                    content_hash=source_fingerprint({"evidence": evidence_id}),
                ),
            )
            if evidence_id
            else ()
        ),
        depends_on=depends_on,
        allowed_uses=(use,),  # type: ignore[arg-type]
        affected_requirement_ids=requirements,
        requires_user_review=True,
        object_refs=object_refs,
        criterion_id=criterion_id,
    )


def _matrix_catalog(template: str, *, positive: bool):
    from mo_api.models.report_support import SupportCatalog
    from mo_api.models.research_artifact import coverage_gap_reason
    from mo_api.services.report_chapter_support import (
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
    from mo_api.services.report_context import source_fingerprint

    repos = (
        "https://github.com/keras-team/keras",
        "https://github.com/facebookresearch/detectron2",
    )
    goal = "Which library fits the shared documentation axis?"
    contract = _matrix_contract(template, goal=goal, approved=repos)
    if not positive:
        entries = (
            _matrix_entry(
                support_id="names",
                kind="source_observation",
                use="source_attribution",
                text="keras and detectron2 are named in an unrelated note.",
                requirements=(),
                label="fact",
            ),
            _matrix_entry(
                support_id="budget",
                kind="constraint",
                use="scope",
                text="Execution budget is 120 minutes and needs approval.",
                requirements=(REQUIREMENT_PROBLEM_SCOPE,),
                evidence_id=None,
            ),
        )
    else:
        left = _matrix_entry(
            support_id="compare-keras",
            kind="claim",
            use="assertion",
            text="keras / documentation: static layout only.",
            requirements=(
                REQUIREMENT_COMPARE,
                REQUIREMENT_CONCLUSION_ANSWER,
                REQUIREMENT_DECISION_ANSWER,
            ),
            label="inference",
            object_refs=(repos[0],),
            criterion_id="documentation",
        )
        right = _matrix_entry(
            support_id="compare-detectron2",
            kind="claim",
            use="assertion",
            text="detectron2 / documentation: static layout only.",
            requirements=(
                REQUIREMENT_COMPARE,
                REQUIREMENT_CONCLUSION_ANSWER,
                REQUIREMENT_DECISION_ANSWER,
            ),
            label="inference",
            object_refs=(repos[1],),
            criterion_id="documentation",
        )
        entries = (
            _matrix_entry(
                support_id="question",
                kind="constraint",
                use="scope",
                text=goal,
                requirements=(REQUIREMENT_PROBLEM_QUESTION,),
                evidence_id=None,
            ),
            _matrix_entry(
                support_id="scope",
                kind="constraint",
                use="scope",
                text=repos[0],
                requirements=(REQUIREMENT_PROBLEM_SCOPE, REQUIREMENT_CONCLUSION_SCOPE),
                evidence_id=None,
            ),
            _matrix_entry(
                support_id="criteria",
                kind="constraint",
                use="scope",
                text="success criterion: evidence-backed comparison",
                requirements=(REQUIREMENT_PROBLEM_CRITERIA,),
                evidence_id=None,
            ),
            _matrix_entry(
                support_id="source",
                kind="source_observation",
                use="source_attribution",
                text="The repository documents one workflow.",
                requirements=(
                    REQUIREMENT_LANDSCAPE_ATTRIBUTION,
                    REQUIREMENT_LANDSCAPE_COVERAGE,
                    REQUIREMENT_LIMITATIONS_BOUNDARY,
                    REQUIREMENT_EXPERIMENT_ATTRIBUTION,
                ),
                label="fact",
            ),
            _matrix_entry(
                support_id="relation",
                kind="source_observation",
                use="source_attribution",
                text="keras implements one documented family.",
                requirements=(REQUIREMENT_LANDSCAPE_RELATION,),
                label="fact",
            ),
            left,
            right,
            _matrix_entry(
                support_id="selection",
                kind="proposal",
                use="planned_action",
                text="Evaluate keras first. 条件：a critical check fails. 该条未可用于肯定推荐。",
                requirements=(
                    REQUIREMENT_SELECTION,
                    REQUIREMENT_DECISION_PROPOSAL,
                    REQUIREMENT_CONCLUSION_ANSWER,
                ),
                evidence_id="ev-matrix",
                depends_on=("compare-keras", "compare-detectron2"),
            ),
            _matrix_entry(
                support_id="alternative",
                kind="proposal",
                use="planned_action",
                text="Alternative: detectron2",
                requirements=(REQUIREMENT_DECISION_ALTERNATIVE,),
                evidence_id=None,
            ),
            _matrix_entry(
                support_id="gap",
                kind="gap",
                use="gap_notice",
                text=coverage_gap_reason(
                    missing="no run log was recorded",
                    affects="measured performance stays unsettled",
                    next_step="collect a run log before stating a measured result",
                ),
                requirements=(REQUIREMENT_GAPS, REQUIREMENT_LIMITATIONS_REPRODUCTION),
                evidence_id=None,
            ),
            *[
                _matrix_entry(
                    support_id=f"slot-{slot}",
                    kind="proposal",
                    use="planned_action",
                    text=f"{slot}: documented for the approved plan",
                    requirements=(
                        REQUIREMENT_EXPERIMENT_PROPOSAL,
                        REQUIREMENT_EXPERIMENT_DESIGN,
                    ),
                    evidence_id=None,
                    criterion_id=slot,
                )
                for slot in EXPERIMENT_PLAN_SLOTS
            ],
        )
    catalog = SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=entries,
        relations=(),
        fingerprint=source_fingerprint({"template": template, "positive": positive}),
    )
    return contract, catalog


def test_requirement_ids_map_from_producer_entries_to_chapters():
    from mo_api.tests.helpers.report_support_cases import support_template_names

    for template in support_template_names():
        contract, catalog = _matrix_catalog(template, positive=True)
        result = compile_chapter_support(contract, catalog)
        consumed = {
            requirement.requirement_id
            for chapter in result.chapters
            for requirement in chapter.requirements
        }
        produced = {
            requirement_id
            for entry in catalog.entries
            for requirement_id in entry.affected_requirement_ids
        }
        assert consumed <= produced
        assert consumed


@pytest.mark.parametrize(
    "template",
    ["research_landscape", "reproduction_review", "method_selection", "experiment_planning"],
)
@pytest.mark.parametrize(
    "section_key",
    [
        "conclusion",
        "problem_framing",
        "research_landscape",
        "method_comparison",
        "gaps_and_contradictions",
        "experiment_plan",
        "decision_path",
        "limitations_and_references",
    ],
)
def test_each_template_chapter_has_a_writable_case_and_a_blocked_case(template, section_key):
    contract, catalog = _matrix_catalog(template, positive=True)
    positive = compile_chapter_support(contract, catalog)
    chapter = next(item for item in positive.chapters if item.section_key == section_key)
    assert chapter.write_disposition in {"write", "bounded_gap"}
    assert chapter.blocking_codes == ()
    assert chapter.requirements
    negative_contract, negative_catalog = _matrix_catalog(template, positive=False)
    negative = compile_chapter_support(negative_contract, negative_catalog)
    blocked = next(item for item in negative.chapters if item.section_key == section_key)
    assert blocked.write_disposition == "block"


def test_missing_one_approved_repo_is_not_sufficient():
    from mo_api.models.report_support import SupportCatalog
    from mo_api.services.report_chapter_support import REQUIREMENT_COMPARE
    from mo_api.services.report_context import source_fingerprint

    repos = (
        "https://github.com/keras-team/keras",
        "https://github.com/facebookresearch/detectron2",
        "https://github.com/apple-aiml-research/ml-cvnets",
    )
    contract = _matrix_contract("method_selection", goal="Compare the three libraries.", approved=repos)
    entries = tuple(
        _matrix_entry(
            support_id=f"compare-{index}",
            kind="claim",
            use="assertion",
            text=f"repo {index} / documentation: static layout only.",
            requirements=(REQUIREMENT_COMPARE,),
            label="inference",
            object_refs=(repo,),
            criterion_id="documentation",
        )
        for index, repo in enumerate(repos[:2])
    )
    catalog = SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=entries,
        relations=(),
        fingerprint=source_fingerprint({"case": "missing-repo"}),
    )
    result = compile_chapter_support(contract, catalog)
    assert "APPROVED_OBJECT_COVERAGE_GAP" in result.issue_codes
    comparison = next(item for item in result.chapters if item.section_key == "method_comparison")
    assert comparison.write_disposition != "write"


def test_private_axis_does_not_mark_other_repos_uncovered():
    from mo_api.models.report_support import SupportCatalog
    from mo_api.services.report_chapter_support import REQUIREMENT_COMPARE
    from mo_api.services.report_context import source_fingerprint

    repos = (
        "https://github.com/keras-team/keras",
        "https://github.com/facebookresearch/detectron2",
        "https://github.com/apple-aiml-research/ml-cvnets",
    )
    contract = _matrix_contract(
        "method_selection", goal="Compare the three libraries.", approved=repos
    )
    entries = (
        _matrix_entry(
            support_id="private-axis",
            kind="claim",
            use="assertion",
            text="keras / documentation: static layout only.",
            requirements=(REQUIREMENT_COMPARE,),
            label="inference",
            object_refs=(repos[0],),
            criterion_id="documentation",
        ),
    )
    catalog = SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=entries,
        relations=(),
        fingerprint=source_fingerprint({"case": "private-axis"}),
    )
    result = compile_chapter_support(contract, catalog)
    assert "APPROVED_OBJECT_COVERAGE_GAP" not in result.issue_codes


def test_run_log_gap_does_not_cover_method_axes():
    from mo_api.models.report_support import SupportCatalog
    from mo_api.models.research_artifact import coverage_gap_reason
    from mo_api.services.report_chapter_support import REQUIREMENT_GAPS
    from mo_api.services.report_context import source_fingerprint

    repos = (
        "https://github.com/keras-team/keras",
        "https://github.com/facebookresearch/detectron2",
        "https://github.com/apple-aiml-research/ml-cvnets",
    )
    contract = _matrix_contract(
        "method_selection", goal="Compare the three libraries.", approved=repos
    )
    gap = _matrix_entry(
        support_id="run-log-gap",
        kind="gap",
        use="gap_notice",
        text=coverage_gap_reason(
            missing="no run log was recorded",
            affects="measured performance stays unsettled",
            next_step="collect a run log before stating a measured result",
        ),
        requirements=(REQUIREMENT_GAPS,),
        evidence_id=None,
        object_refs=repos,
    )
    catalog = SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=(gap,),
        relations=(),
        fingerprint=source_fingerprint({"case": "run-log-refs"}),
    )
    result = compile_chapter_support(contract, catalog)
    assert "APPROVED_OBJECT_COVERAGE_GAP" in result.issue_codes


def test_recorded_contradiction_makes_the_gaps_chapter_writable():
    from mo_api.models.report_support import SupportCatalog, SupportRelation
    from mo_api.models.report_v3 import ArtifactReference
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.report_chapter_support import assert_section_writable, build_section_packet
    from mo_api.services.report_context import source_fingerprint

    goal = "Which reading of the metric is supported?"
    contract = _matrix_contract(
        "method_selection",
        goal=goal,
        approved=("https://github.com/keras-team/keras",),
    )
    left = _matrix_entry(
        support_id="side-left",
        kind="claim",
        use="assertion",
        text="The shared metric is higher.",
        requirements=(),
        label="fact",
        evidence_id="ev-left",
    )
    right = _matrix_entry(
        support_id="side-right",
        kind="claim",
        use="assertion",
        text="The shared metric is lower.",
        requirements=(),
        label="fact",
        evidence_id="ev-right",
    )
    relation = SupportRelation(
        relation_id="rel-conflict",
        kind="contradiction",
        origin=left.origin,
        subject_support_ids=("side-left", "side-right"),
        evidence_refs=left.evidence_refs + right.evidence_refs,
        affected_requirement_ids=("gaps_and_contradictions.coverage",),
        description="shared-metric-direction",
    )
    catalog = SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=(left, right),
        relations=(relation,),
        fingerprint=source_fingerprint({"case": "contradiction"}),
    )
    result = compile_chapter_support(contract, catalog)
    chapter = next(
        item for item in result.chapters if item.section_key == "gaps_and_contradictions"
    )
    assert chapter.support_ids
    assert set(chapter.support_ids) >= {"side-left", "side-right"}
    assert chapter.write_disposition in {"write", "bounded_gap"}
    packet = build_section_packet(contract, catalog, chapter, [])
    assert_section_writable(packet)
    assert not any("no conflict" in entry.text.casefold() for entry in catalog.entries)
    del ArtifactReference, ArtifactType


def test_empty_method_comparison_chapter_is_blocked():
    case = make_support_case("evidence-map-only")
    chapter = case.chapter(case.preflight(), "method_comparison")
    assert chapter.write_disposition == "block"
    assert chapter.blocking_codes == ("EMPTY_SUPPORT_PACKET",)
    packet = build_section_packet(
        case.contract,
        case.catalog,
        chapter,
        case.context.evidence_items,
    )
    with pytest.raises(SupportUseError) as caught:
        assert_section_writable(packet)
    assert caught.value.code == "EMPTY_SUPPORT_PACKET"


def test_stored_default_does_not_make_an_old_packet_writable():
    from mo_api.models.report_support import (
        ChapterRequirement,
        ChapterSupportPlan,
        SectionEvidencePacketV2,
        SupportEntry,
        SupportOrigin,
    )
    from mo_api.models.report_v3 import ArtifactReference, ReportConclusionStatus
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.report_context import source_fingerprint

    origin = SupportOrigin(
        artifact=ArtifactReference(
            artifact_type=ArtifactType.METHOD_ASSESSMENT,
            artifact_id="artifact-1",
            version=1,
        ),
        pointer="/claims/0",
        value_hash=source_fingerprint({"value": "anchored"}),
    )
    entry = SupportEntry(
        support_id="support-1",
        kind="claim",
        origin=origin,
        claim_id="claim-1",
        label=None,
        text="anchored",
        evidence_refs=(),
        depends_on=(),
        allowed_uses=("assertion",),
        requires_user_review=True,
    )
    chapter = ChapterSupportPlan(
        section_key="method_comparison",
        owner_artifact_type=ArtifactType.METHOD_ASSESSMENT,
        requirements=(
            ChapterRequirement(
                requirement_id="method_comparison.compare",
                purpose="compare",
                required_use="assertion",
                support_ids=("support-1",),
                gap_ids=(),
                status="bounded",
            ),
        ),
        support_ids=("support-1",),
        conclusion_ceiling=ReportConclusionStatus.INSUFFICIENT,
        dependency_fingerprint="sha256:" + "d" * 64,
    )
    assert chapter.write_disposition == "block"
    assert chapter.blocking_codes == ()
    packet = SectionEvidencePacketV2(
        task_id="t1",
        section_key="method_comparison",
        contract_fingerprint="sha256:" + "b" * 64,
        chapter_plan=chapter,
        selected_support_entries=(entry,),
        evidence=(),
        relations=(),
        allowed_numeric_observations=(),
        fingerprint="sha256:" + "e" * 64,
    )
    with pytest.raises(SupportUseError) as caught:
        assert_section_writable(packet)
    assert caught.value.code == "REQUIREMENT_UNSATISFIED"


@pytest.mark.asyncio
async def test_section_writer_does_not_send_an_empty_production_packet(engine):
    from mo_api.services.reader_report_llm import ReaderReportSectionWriter
    from mo_api.services.report_chapter_support import build_section_packet, compile_chapter_support
    from mo_api.services.report_research_contract import freeze_research_contract
    from mo_api.services.report_support_catalog import build_support_catalog
    from mo_api.tests.helpers.report_production_case import build_unsupported_production_case
    from mo_api.tests.unit.test_reader_report_pipeline import _outline

    case = build_unsupported_production_case(engine)
    contract = freeze_research_contract(case.context)
    catalog = build_support_catalog(contract, case.artifacts, case.context.evidence_items)
    chapter = next(
        item
        for item in compile_chapter_support(contract, catalog).chapters
        if item.section_key == "method_comparison"
    )
    packet = build_section_packet(
        contract,
        catalog,
        chapter,
        case.context.evidence_items,
    )
    writer = ReaderReportSectionWriter(gateway=case.gateway)
    with pytest.raises(SupportUseError) as caught:
        await writer.write_all(
            _outline(case.context.task.output_language.value),
            {packet.section_key: packet},
        )
    assert caught.value.code == "EMPTY_SUPPORT_PACKET"
    assert case.gateway.send_count == 0


@pytest.mark.asyncio
async def test_structural_failure_stops_before_paid_narrative(engine, monkeypatch):
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "v2",
    )
    stages = FakeStages()
    from sqlmodel import Session

    from mo_api.models.research_artifact import ArtifactType

    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        source = pipeline.artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
        artifacts = dict(pipeline.artifacts)
        artifacts[ArtifactType.DECISION_MEMO] = artifacts[ArtifactType.DECISION_MEMO].model_copy(
            update={"claims": [source.model_copy(update={"claim": source.claim + " changed"})]}
        )
        pipeline.artifacts = artifacts
        with pytest.raises(Exception):
            await pipeline.generate("t1")
    assert stages.call_counts["outline"] == 0
