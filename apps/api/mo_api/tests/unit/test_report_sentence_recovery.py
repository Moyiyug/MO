"""Regressions from the three-repository live report's sentence gate."""
from types import SimpleNamespace

import pytest

from mo_api.models.reader_report import (
    NarrativeClaimAnchor, NarrativeSectionDraft, NarrativeSentence,
    NarrativeSentenceKind, NarrativeSentenceLocation,
)
from mo_api.services.report_support_policy import (
    bindings_from_production_draft, project_anchor_catalog, review_model_sentences,
    validate_bindings,
)
from mo_api.services.report_sentence_revision import apply_v2_production_revision
from mo_api.services.reader_report_pipeline import ReaderReadyReportPipeline, ReaderReportPipelineError
from mo_api.tests.unit.test_report_support_v2 import _binding_case


def production_case():
    projected, packet, catalog = _binding_case('README describes installation.', 'source_attribution')
    location = NarrativeSentenceLocation(field='lead')
    draft = NarrativeSectionDraft(
        section_key='experiment_plan', title='来源', lead=projected.lead,
        paragraphs=[],
        sentence_annotations=[
            NarrativeSentence(location=NarrativeSentenceLocation(field='title'), text='来源', kind='teaching'),
            NarrativeSentence(location=location, text=projected.lead, kind='teaching'),
        ],
        claim_anchors=[NarrativeClaimAnchor(location=location, claim_id='support-1',
                                          evidence_ids=['e1'], label='fact', relationship='support')],
    )
    return draft, packet, catalog, location


def test_prompt_catalog_explains_the_authorized_sentence_use():
    _, packet, _, _ = production_case()
    assert project_anchor_catalog(packet)[0]['allowed_uses'] == ['source_attribution']


def test_binding_errors_keep_the_exact_sentence_location():
    draft, packet, catalog, location = production_case()
    issues = review_model_sentences(catalog, {'experiment_plan': packet}, {'experiment_plan': draft})
    assert issues
    assert all(issue.field == location.model_dump_json() for issue in issues)


def test_authorized_revision_replaces_kind_and_anchor_together():
    draft, packet, catalog, location = production_case()
    second = catalog.entries[0].model_copy(update={'support_id': 'support-2', 'claim_id': 'source-e2'})
    catalog = catalog.model_copy(update={'entries': (*catalog.entries, second)})
    packet = packet.model_copy(update={'selected_support_entries': (*packet.selected_support_entries, second)})
    candidate = draft.model_copy(deep=True)
    candidate.lead = 'The supplied README describes installation.'
    candidate.title = 'Unauthorized title'
    candidate.sentence_annotations[1] = candidate.sentence_annotations[1].model_copy(update={
        'text': candidate.lead, 'kind': NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM,
    })
    candidate.claim_anchors[0].claim_id = 'support-2'
    revised = apply_v2_production_revision(draft, candidate, packet, catalog, {location.model_dump_json()})
    assert revised.title == draft.title
    assert revised.lead == candidate.lead
    assert revised.sentence_annotations[1].kind == NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
    assert revised.claim_anchors[0].claim_id == 'support-2'
    assert not review_model_sentences(catalog, {'experiment_plan': packet}, {'experiment_plan': revised})
    assert draft.sentence_annotations[1].kind == NarrativeSentenceKind.TEACHING


def test_projection_checks_both_anchors_in_a_sentence():
    draft, packet, catalog, _ = production_case()
    draft.sentence_annotations[1].kind = NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
    draft.claim_anchors.append(draft.claim_anchors[0].model_copy(update={'claim_id': 'foreign-support'}))
    issues = review_model_sentences(catalog, {'experiment_plan': packet}, {'experiment_plan': draft})
    assert 'EVIDENCE_REFERENCE_INVALID' in {i.code for i in issues}


def test_authorized_title_revision_keeps_other_sentences_and_checks_factual_content():
    from mo_api.services.report_sentence_revision import SectionRevisionRejected

    draft, packet, catalog, _ = production_case()
    title_location = draft.sentence_annotations[0].location
    candidate = draft.model_copy(deep=True)
    candidate.title = '来源与范围'
    candidate.sentence_annotations[0].text = candidate.title
    revised = apply_v2_production_revision(
        draft, candidate, packet, catalog, {title_location.model_dump_json()},
    )
    assert revised.title == candidate.title
    assert revised.sentence_annotations[0].text == candidate.title
    assert revised.lead == draft.lead
    assert draft.title == '来源'
    candidate.title = '实验已经验证准确率达到 99%'
    candidate.sentence_annotations[0].text = candidate.title
    with pytest.raises(SectionRevisionRejected):
        apply_v2_production_revision(
            draft, candidate, packet, catalog, {title_location.model_dump_json()},
        )


def test_authorized_optional_field_removal_updates_text_annotations_and_anchors():
    from mo_api.services.report_sentence_revision import SectionRevisionRejected

    draft, packet, catalog, lead = production_case()
    location = NarrativeSentenceLocation(field='teaching_example', item_index=0)
    draft.teaching_examples = ['来源阅读示例']
    draft.sentence_annotations.append(NarrativeSentence(
        location=location, text=draft.teaching_examples[0], kind='teaching',
    ))
    draft.claim_anchors.append(draft.claim_anchors[0].model_copy(update={'location': location}))
    candidate = draft.model_copy(deep=True)
    candidate.teaching_examples = []
    candidate.sentence_annotations = [a for a in candidate.sentence_annotations if a.location != location]
    candidate.claim_anchors = [a for a in candidate.claim_anchors if a.location != location]
    revised = apply_v2_production_revision(
        draft, candidate, packet, catalog, {location.model_dump_json()},
    )
    assert revised.teaching_examples == []
    assert all(a.location != location for a in revised.sentence_annotations + revised.claim_anchors)
    assert revised.lead == draft.lead
    assert draft.teaching_examples == ['来源阅读示例']
    candidate.lead = ''
    candidate.sentence_annotations = [a for a in candidate.sentence_annotations if a.location != lead]
    with pytest.raises(SectionRevisionRejected, match='UNIT_NOT_AUTHORIZED'):
        apply_v2_production_revision(draft, candidate, packet, catalog, {lead.model_dump_json()})


def test_future_success_criterion_is_not_a_completed_experiment():
    draft, packet, catalog = _binding_case('候选方案小样本基准的成功标准：优于基线。', 'proposal')
    assert not validate_bindings(draft, packet, catalog)
    actual = draft.model_copy(update={'lead': '实验已经验证方案优于基线。'})
    assert 'PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED' in {i.code for i in validate_bindings(actual, packet, catalog)}


@pytest.mark.asyncio
async def test_pipeline_repairs_only_the_bad_locations_before_rejecting(monkeypatch):
    draft, packet, catalog, location = production_case()
    pipeline = object.__new__(ReaderReadyReportPipeline)
    pipeline.reader_mode = 'v2'
    pipeline.support_catalog = catalog
    pipeline.v2_packets = {'experiment_plan': packet}
    calls = []

    async def repair(**kwargs):
        calls.append(kwargs)
        repaired = draft.model_copy(deep=True)
        repaired.sentence_annotations[1].kind = NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
        return {'experiment_plan': repaired}

    pipeline._write_sections = repair
    result = await pipeline._repair_model_sentences({'experiment_plan': draft}, {'experiment_plan': packet}, outline=SimpleNamespace(), stage_name='section_support_regeneration')
    assert result['experiment_plan'].sentence_annotations[1].kind == NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
    assert len(calls) == 1
    assert calls[0]['only'] == ['experiment_plan']
    assert calls[0]['authorized_revision_locations'] == {'experiment_plan': {location.model_dump_json()}}
    feedback = calls[0]['revisions']['experiment_plan'].feedback
    assert 'only source_attribution' in feedback
    assert 'source_attributed_claim' in feedback
    assert draft.lead in feedback
    assert catalog.entries[0].text in feedback
    assert 'Do not preserve the unsupported claim' in feedback


def test_unrepaired_failure_keeps_section_and_received_response():
    draft, packet, catalog, _ = production_case()
    pipeline = object.__new__(ReaderReadyReportPipeline)
    pipeline.reader_mode = 'v2'
    pipeline.support_catalog = catalog
    with pytest.raises(ReaderReportPipelineError) as failure:
        pipeline._reject_model_sentences({'experiment_plan': draft}, {'experiment_plan': packet})
    assert failure.value.failure is not None
    assert failure.value.failure.section_key == 'experiment_plan'
    assert failure.value.failure.request_state == 'response_recorded'
    assert 'ASSERTION_KIND_MISMATCH' in failure.value.failure.issue_codes


def test_grounding_revision_explains_legal_kinds_even_when_review_requests_attribution():
    from mo_api.models.reader_report import GroundingReview
    from mo_api.services.reader_report_pipeline import _grounding_revision_directives

    _, packet, _ = _binding_case('文档评估记录。', 'source_attribution')
    entry = packet.selected_support_entries[0].model_copy(update={
        'kind': 'claim', 'allowed_uses': ('assertion',),
    })
    packet = packet.model_copy(update={'selected_support_entries': (entry,)})
    review = GroundingReview(review_stage='pre_edit', status='pass', summary='Review complete.')
    directive = _grounding_revision_directives(
        review, ['experiment_plan'], packets={'experiment_plan': packet},
    )['experiment_plan']
    assert 'assertion -> claim' in directive.feedback
    assert 'Do not use source_attributed_claim' in directive.feedback
    assert 'Explicit attribution can be written with kind=claim' in directive.feedback


def test_binding_recovery_uses_the_stored_failure_category():
    from mo_api.services.report_generation_failure import failure_for_output
    from mo_api.services.report_operation_close import recovery_allowed_actions

    failure = failure_for_output(stage_name='section_support_regeneration',
                                 issue_codes=('ASSERTION_KIND_MISMATCH',), local_repair_used=True)
    actions, ack = recovery_allowed_actions(failure_code='ASSERTION_KIND_MISMATCH',
                                           failure_data=failure.model_dump(mode='json'))
    assert actions == ['approve_retry', 'reject']
    assert not ack


@pytest.mark.parametrize('stage,phase', [
    ('section_support_regeneration', 'grounding'),
    ('section_post_edit_support_regeneration', 'editing'),
])
def test_support_repair_progress_stays_in_the_report_phase(engine, stage, phase):
    from sqlmodel import Session
    from mo_api.services.report_progress import ReportProgressService
    from mo_api.tests.unit.test_report_progress import _operation, _stage, NOW

    with Session(engine) as session:
        session.add(_operation())
        session.add(_stage('research_landscape', status='running', created_at=NOW, stage_name=stage))
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get('task-1')
    assert progress.phase == phase
    assert progress.progress_percent < 100
