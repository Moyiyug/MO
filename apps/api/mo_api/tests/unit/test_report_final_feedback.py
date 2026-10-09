"""Latest final review must reach a bounded correction without oversized ID lists."""
from types import SimpleNamespace
import pytest

from mo_api.models.reader_report import GroundingReview, GroundingReviewIssue, GroundingBindingAssessment
from mo_api.services.artifact_validation import ValidationIssue
from mo_api.services.reader_report_pipeline import ReaderReadyReportPipeline
from mo_api.tests.unit.test_report_final_support import _case


def test_precise_stage_routes_require_reasoning_without_changing_prior_stage_routes():
    from mo_api.services.reader_report_pipeline import DefaultReaderReportStages
    from mo_api.tests.unit.test_reader_report_llm import AsyncFakeGateway
    from mo_api.adapters.model_gateway.recipes import get_recipe
    stages=DefaultReaderReportStages(AsyncFakeGateway(lambda *_:'{}'))
    for stage,route in [('section_final_precise_regeneration','report.section_repair'),
                        ('grounding_review_final_precise','report.grounding_precise')]:
        identity=stages.identity(stage)
        assert identity.logical_route==route and identity.paid
        assert get_recipe(route).role.value=='thinking'
        assert get_recipe(route).thinking.value=='high'
    assert stages.identity('section_final_feedback_regeneration').logical_route=='report.section'


def test_precise_writer_projects_full_support_text_without_duplicate_evidence_bodies():
    from mo_api.services.reader_report_prompts import build_section_messages, PreciseRevisionDirective
    from mo_api.models.report_v3 import RevisionDirective
    import json
    draft,packet,item=_case()
    directive=PreciseRevisionDirective(target_section='experiment_plan',feedback='Fix the lead.',
        correction_items=[{'location':draft.claim_anchors[0].location.model_dump(mode='json'),
            'text':draft.lead,'reason':'Unsupported clause.'}],source_entities=[])
    # Parent-typed writer validation must not silently strip server-owned fields.
    validated=RevisionDirective.model_validate(directive)
    request=build_section_messages(None,packet,revision_request=validated,previous_draft=draft)
    data=json.loads(request.messages[-1]['content'].split('<untrusted_source_data>\n',1)[1].split('\n</untrusted_source_data>',1)[0])
    assert request.logical_route=='report.section_repair'
    assert data['revision_request']['correction_items'][0]['reason']=='Unsupported clause.'
    assert data['section_evidence_packet']['selected_support_entries'][0]['text']==packet.selected_support_entries[0].text
    assert data['section_evidence_packet']['evidence'][0]['id']==item.id
    assert 'quote_or_summary' not in data['section_evidence_packet']['evidence'][0]


@pytest.mark.asyncio
async def test_final_feedback_preserves_exact_latest_reason_and_ignores_historical_findings():
    draft, packet, _ = _case()
    anchor = draft.claim_anchors[0]
    review = GroundingReview(status='needs_revision',summary='Latest review.',
        issues=[GroundingReviewIssue(section_key='experiment_plan',issue_code='SOURCE_SCOPE_MISMATCH',
            severity='warning',message='latest reason',revision_instruction='Remove unsupported causal condition.',
            evidence_ids=[f'evidence-{i}' for i in range(160)])],
        binding_assessments=[GroundingBindingAssessment(section_key='experiment_plan',location=anchor.location,
            sentence_hash=anchor.sentence_content_hash,claim_id=anchor.claim_id,evidence_ids=anchor.evidence_ids,
            relationship=anchor.relationship,status='unsupported',rationale='Remove unsupported causal condition.')])
    p=object.__new__(ReaderReadyReportPipeline)
    calls=[]
    async def write(**kw): calls.append(('write',kw)); return kw['existing']
    async def ground(*args,**kw): calls.append(('review',kw)); return review
    p._write_sections=write; p._review_grounding=ground
    p._reject_model_sentences=lambda *args: None
    p.stage_repo=SimpleNamespace(list_for_operation=lambda key:[])
    p.operation_key='op'
    revised, checked=await p._repair_final_feedback(outline=None,drafts={'experiment_plan':draft},
        packets={'experiment_plan':packet},review=review,issues=[
            ValidationIssue(code='OLD_ERROR',section_key='conclusion',field='drafts.conclusion.lead',
                message='historical only',blocking=True)])
    assert len(calls)==2
    kw=calls[0][1]
    assert kw['only']==['experiment_plan']
    assert kw['stage_name']=='section_final_feedback_regeneration'
    feedback=kw['revisions']['experiment_plan'].feedback
    assert len(feedback)<=4000
    assert 'Remove unsupported causal condition.' in feedback
    assert 'field=lead' in feedback
    assert 'evidence-159' not in feedback
    assert calls[1][1]['stage_name']=='grounding_review_final_feedback'
    assert checked.status=='needs_revision'


@pytest.mark.asyncio
@pytest.mark.parametrize('failed_stage', ['section_final_precise_regeneration', 'other_stage'])
async def test_precise_recovery_lists_required_auxiliary_coordinates_only_for_failed_stage(failed_stage):
    from mo_api.models.reader_report import NarrativeSentenceField
    draft, packet, _ = _case()
    auxiliary = draft.sentence_annotations[1].model_copy(deep=True)
    auxiliary.location.field = NarrativeSentenceField.PROJECT_IMPLICATION
    auxiliary.location.item_index = 0
    draft.project_implications = [auxiliary.text]
    draft.sentence_annotations.append(auxiliary)
    review = GroundingReview(status='needs_revision',summary='Correct the auxiliary.',issues=[
        GroundingReviewIssue(section_key='experiment_plan',issue_code='SOURCE_SCOPE_MISMATCH',
            severity='warning',message='Conditional proposal.',revision_instruction='Preserve the condition.')])
    p=object.__new__(ReaderReadyReportPipeline)
    calls=[]
    async def write(**kw): calls.append(kw); return kw['existing']
    async def ground(*args,**kw): return review
    p._write_sections=write; p._review_grounding=ground
    p._reject_model_sentences=lambda *args: None
    p._frozen_source_entities=lambda: []
    p.operation_key='op'
    p.stage_repo=SimpleNamespace(list_for_operation=lambda _: [SimpleNamespace(stage_name=failed_stage,
        section_key='experiment_plan',failure_data={'issue_codes':['UNIT_NOT_AUTHORIZED']})])
    await p._repair_final_feedback(outline=None,drafts={'experiment_plan':draft},
        packets={'experiment_plan':packet},review=review,issues=[],precise=True)
    directive=calls[0]['revisions']['experiment_plan']
    item=next(x for x in directive.correction_items if x['location']['field']=='project_implication')
    if failed_stage == 'section_final_precise_regeneration':
        assert item['required'] is True
        assert 'project_implications' in directive.feedback
        assert 'Do NOT delete' in directive.feedback
    else:
        assert 'required' not in item
        assert 'UNIT_NOT_AUTHORIZED' not in directive.feedback
