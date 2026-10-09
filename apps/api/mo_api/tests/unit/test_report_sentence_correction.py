"""A last correction edits reviewed sentences without rewriting a chapter."""
import json
import pytest

from mo_api.models.reader_report import GlobalEditGeneration, GroundingReview, GroundingBindingAssessment
from mo_api.services.reader_report_validation import narrative_sentence_hash
from mo_api.tests.unit.test_report_final_support import _case


def _inputs():
    from mo_api.services.report_sentence_correction import correction_payload
    draft, packet, _ = _case()
    anchor=draft.claim_anchors[0]
    review=GroundingReview(status='needs_revision',summary='Remove the unsupported clause.',
        binding_assessments=[GroundingBindingAssessment(section_key=draft.section_key,
            location=anchor.location,sentence_hash=anchor.sentence_content_hash,
            claim_id=anchor.claim_id,evidence_ids=anchor.evidence_ids,relationship=anchor.relationship,
            status='unsupported',rationale='Remove the unsupported consequence.')])
    payload=correction_payload({draft.section_key:draft},{draft.section_key:packet},review,[],[])
    return draft,packet,payload


@pytest.mark.parametrize('bad', ['unknown_location','unchanged','omitted','whole_draft'])
def test_sentence_correction_refuses_bad_or_ineffective_edits(bad):
    from mo_api.services.report_sentence_correction import apply_corrections
    draft,_,payload=_inputs()
    edit={'section_key':draft.section_key,'location':draft.claim_anchors[0].location.model_dump(mode='json'),
          'replacement_text':'The supplied README describes installation.'}
    body={'sentence_edits':[edit],'change_summary':'Correct the reviewed sentence.'}
    if bad=='unknown_location': edit['location']={'field':'title'}
    if bad=='unchanged': edit['replacement_text']=draft.lead
    if bad=='omitted': body['sentence_edits']=[]
    if bad=='whole_draft': body['edited_section_drafts']=[draft.model_dump(mode='json')]
    with pytest.raises(ValueError):
        apply_corrections([draft],payload,GlobalEditGeneration.model_validate(body))


def test_sentence_correction_preserves_other_units_and_rebinds_exact_anchors():
    from mo_api.services.report_sentence_correction import apply_corrections
    draft,packet,payload=_inputs()
    before=draft.model_dump_json()
    assert payload['correction_items'][0]['support_entries'][0]['text']==packet.selected_support_entries[0].text
    result=apply_corrections([draft],payload,GlobalEditGeneration.model_validate({
        'sentence_edits':[{'section_key':draft.section_key,'location':draft.claim_anchors[0].location.model_dump(mode='json'),
            'replacement_text':'The supplied README describes installation.'}], 'change_summary':'Precise correction.'}))[0]
    assert result.title==draft.title
    assert result.claim_anchors[0].claim_id==draft.claim_anchors[0].claim_id
    assert result.claim_anchors[0].sentence_content_hash==narrative_sentence_hash(result.lead)
    assert draft.model_dump_json()==before


def test_sentence_correction_ignores_stale_rejection_for_previous_sentence_text():
    from mo_api.services.report_sentence_correction import correction_payload
    draft,packet,_=_inputs()
    anchor=draft.claim_anchors[0]
    review=GroundingReview(status='needs_revision',summary='Old review.',
        binding_assessments=[GroundingBindingAssessment(section_key=draft.section_key,
            location=anchor.location,sentence_hash=narrative_sentence_hash('Earlier draft text.'),
            claim_id=anchor.claim_id,evidence_ids=anchor.evidence_ids,relationship=anchor.relationship,
            status='unsupported',rationale='Earlier rejection.')])
    assert not correction_payload({draft.section_key:draft},{draft.section_key:packet},review,[],[])['correction_items']


def test_sentence_correction_cache_identity_covers_unedited_units():
    from mo_api.services.report_sentence_correction import correction_payload
    draft,packet,before=_inputs()
    draft.title='A changed title outside the requested patch'
    after=correction_payload({draft.section_key:draft},{draft.section_key:packet},
        GroundingReview(status='pass',summary='No current rejection.'),[],[])
    assert before['draft_fingerprints'][draft.section_key]!=after['draft_fingerprints'][draft.section_key]


@pytest.mark.asyncio
async def test_sentence_correction_sends_exact_cached_prompt_through_reasoning_recipe():
    from mo_api.services.reader_report_llm import ReaderReportGlobalEditor
    from mo_api.services.reader_report_prompts import build_sentence_correction_messages,sent_prompt_text
    from mo_api.tests.unit.test_reader_report_llm import AsyncFakeGateway
    draft,_,payload=_inputs()
    reply={'sentence_edits':[{'section_key':draft.section_key,
        'location':draft.claim_anchors[0].location.model_dump(mode='json'),
        'replacement_text':'The supplied README describes installation.'}], 'change_summary':'Corrected.'}
    gateway=AsyncFakeGateway(lambda *_:json.dumps(reply))
    result=await ReaderReportGlobalEditor(gateway=gateway).correct_sentences(payload,[draft])
    assert result.edited_section_drafts[0].lead==reply['sentence_edits'][0]['replacement_text']
    assert gateway.calls[0]['recipe_id']=='report.section_repair'
    assert '\n'.join(x['content'] for x in gateway.calls[0]['messages'])==sent_prompt_text(build_sentence_correction_messages(payload))


@pytest.mark.asyncio
@pytest.mark.parametrize('invalid_binding', [False, True])
async def test_pipeline_correction_rechecks_real_support_and_only_reviews_changed_sections(monkeypatch,invalid_binding):
    from types import SimpleNamespace
    from mo_api.services import reader_report_pipeline as module
    from mo_api.services.report_sentence_correction import apply_corrections
    from mo_api.tests.unit.test_report_sentence_recovery import production_case
    draft,packet,payload=_inputs()
    from mo_api.services.reader_report_validation import bind_narrative_draft_fingerprints
    unchanged=bind_narrative_draft_fingerprints(draft.model_copy(update={'section_key':'conclusion'},deep=True))
    drafts={d.section_key:d for d in [draft,unchanged]}
    packets={key:packet.model_copy(update={'section_key':key}) for key in drafts}
    _,_,catalog,_=production_case()
    p=object.__new__(module.ReaderReadyReportPipeline)
    p.reader_mode='v2'
    p.support_catalog=catalog.model_copy(update={'entries':packet.selected_support_entries})
    p._frozen_source_entities=lambda: []
    monkeypatch.setattr(module,'CANONICAL_SECTION_KEYS',tuple(drafts))
    review=GroundingReview(status='needs_revision',summary='Must still be reviewed.')
    from mo_api.services.artifact_validation import ValidationIssue
    issues=[ValidationIssue(code='INTERNAL_ID_LEAKED',message='Correct the lead.',
        section_key=draft.section_key,field=f'{draft.section_key}.lead',blocking=True)]
    async def correct(payload,draft_list):
        result=apply_corrections(draft_list,payload,GlobalEditGeneration.model_validate({
            'sentence_edits':[{'section_key':draft.section_key,'location':draft.claim_anchors[0].location.model_dump(mode='json'),
                'replacement_text':'The supplied README describes installation.'}], 'change_summary':'Corrected.'}))
        if invalid_binding:
            result[0].claim_anchors[0].claim_id='foreign-support'
        from mo_api.models.reader_report import GlobalEditResult
        return GlobalEditResult(edited_section_drafts=result,change_summary='Corrected.')
    p.stages=SimpleNamespace(correct_sentences=correct)
    async def stage(**kw):
        assert kw['stage_name']=='final_sentence_correction'
        return await kw['call']()
    p._stage=stage
    reviewed=[]
    async def ground(*args,**kw):
        reviewed.append(kw)
        return review
    p._review_grounding=ground
    call=p._repair_final_sentences(drafts=drafts,packets=packets,review=review,issues=issues)
    if invalid_binding:
        with pytest.raises(module.ReaderReportPipelineError): await call
        assert not reviewed
    else:
        result,checked=await call
        assert result['conclusion']==unchanged
        assert reviewed[0]['only']==['experiment_plan']
        assert reviewed[0]['stage_name']=='grounding_review_final_sentences'
        assert reviewed[0]['previous_review'] is review
        assert checked.status=='needs_revision'
