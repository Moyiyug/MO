"""Final validator must consume the same scoped V2 support as the writer."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from mo_api.models.evidence import EvidenceItem
from mo_api.services.reader_report_evidence import iter_numeric_tokens
from mo_api.services.reader_report_validation import ReaderReportValidator, bind_narrative_draft_fingerprints
from mo_api.services.report_support_catalog import _evidence_ref
from mo_api.tests.unit.test_report_sentence_recovery import production_case


def _case():
    draft, packet, _, _ = production_case()
    from mo_api.models.reader_report import NarrativeSentenceKind
    draft.sentence_annotations[1].kind = NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM
    draft.claim_anchors[0].requires_user_review = True
    item = EvidenceItem(id='e1', task_id='t1', source_type='repo_file',
        source_uri='https://github.com/owner/project', quote_or_summary=draft.lead,
        strength='medium', created_at=datetime.now(timezone.utc))
    entry = packet.selected_support_entries[0].model_copy(update={'evidence_refs': (_evidence_ref(item),)})
    packet = packet.model_copy(update={'evidence': (item,), 'selected_support_entries': (entry,)})
    return bind_narrative_draft_fingerprints(draft), packet, item


def _anchor_issues(draft, packet, item):
    return ReaderReportValidator._validate_claim_anchors(stage_name='edited_drafts', drafts=[draft],
        packets={'experiment_plan': SimpleNamespace(task_id='t1', evidence=[], relationships=[], forbidden_claims=[])},
        claims={}, evidence_by_id={item.id:item}, task_id='t1', artifact_task_ids={'t1'},
        support_packets={'experiment_plan':packet})[0]


@pytest.mark.parametrize('alias', [False, True])
def test_final_anchor_accepts_exact_v2_source_and_unique_alias(alias):
    draft, packet, item = _case()
    if alias:
        draft.claim_anchors[0].claim_id = packet.selected_support_entries[0].claim_id
        draft = bind_narrative_draft_fingerprints(draft)
    assert not _anchor_issues(draft, packet, item)


@pytest.mark.parametrize('mutation', ['foreign', 'unselected', 'wrong_label', 'wrong_evidence', 'stale_evidence', 'ambiguous_alias'])
def test_final_anchor_rejects_v2_identity_corruption(mutation):
    draft, packet, item = _case()
    if mutation == 'foreign':
        item = item.model_copy(update={'task_id':'another-task'})
    elif mutation == 'unselected':
        packet = packet.model_copy(update={'selected_support_entries':()})
    elif mutation == 'wrong_label':
        from mo_api.models.enums import ClaimLabel
        draft.claim_anchors[0].label = ClaimLabel.INFERENCE
    elif mutation == 'wrong_evidence':
        draft.claim_anchors[0].evidence_ids = []
    elif mutation == 'stale_evidence':
        item = item.model_copy(update={'quote_or_summary':'Changed source.'})
    else:
        first = packet.selected_support_entries[0]
        packet = packet.model_copy(update={'selected_support_entries':(first, first.model_copy(update={'support_id':'other'}))})
        draft.claim_anchors[0].claim_id = first.claim_id
    draft = bind_narrative_draft_fingerprints(draft)
    assert _anchor_issues(draft, packet, item)


def test_numeric_tokens_distinguish_identifiers_from_quantities():
    assert not iter_numeric_tokens('family-1, family-2, detectron2, model_3')
    assert [v for v,_ in iter_numeric_tokens('score 0.90 and -2 ms, 120 minutes')] == ['0.90','-2','120']
    assert [v for v,_ in iter_numeric_tokens('评分为0.90，耗时120分钟')] == ['0.90','120']


def test_v2_numeric_source_requires_exact_binding_and_grounding():
    from mo_api.models.reader_report import NarrativeSentenceKind
    from mo_api.services.reader_report_validation import _v2_numeric_sentence_covered
    draft, packet, item = _case()
    item = item.model_copy(update={'quote_or_summary':'[documentation] score=0.90: Python documentation.'})
    entry = packet.selected_support_entries[0].model_copy(update={'text':item.quote_or_summary,'evidence_refs':(_evidence_ref(item),)})
    packet = packet.model_copy(update={'selected_support_entries':(entry,), 'evidence':(item,)})
    draft.lead = '来源记录的 documentation 评分为 0.90。'
    draft.sentence_annotations[1].text = draft.lead
    draft = bind_narrative_draft_fingerprints(draft)
    common=dict(draft=draft, location=draft.sentence_annotations[1].location,
        packet=packet,evidence_by_id={item.id:item},task_id='t1')
    assert not _v2_numeric_sentence_covered(draft.lead, **common, supported=False)
    assert _v2_numeric_sentence_covered(draft.lead, **common, supported=True)
    assert not _v2_numeric_sentence_covered(draft.lead.replace('0.90','0.99'), **common, supported=True)
    assert not _v2_numeric_sentence_covered(draft.lead.replace('0.90','0.90%'), **common, supported=True)
    assert not _v2_numeric_sentence_covered('在 0.90 秒完成。', **common, supported=True)


def test_cross_language_review_eligibility_preserves_numeric_and_negation_checks():
    from mo_api.services.reader_report_validation import _cross_language_lexical_miss
    assert _cross_language_lexical_miss('来源记录 keras 有 2 个核心模块。',
        ['Code understanding for keras: 2 core modules.'])
    assert not _cross_language_lexical_miss('来源记录 keras 有 3 个核心模块。',
        ['Code understanding for keras: 2 core modules.'])
    assert not _cross_language_lexical_miss('keras 没有 documentation。',
        ['Keras has documentation.'])
    assert not _cross_language_lexical_miss('keras 没有 documentation。',
        ['Keras has no documentation.'])
    assert _cross_language_lexical_miss('keras 没有 documentation。',
        ['Keras has no documentation.'], polarity_sources=['Keras has no documentation.'])
    assert not _cross_language_lexical_miss('keras 没有 documentation。',
        ['Keras has documentation.','Keras has no benchmarks.'],
        polarity_sources=['Keras has documentation.'])


@pytest.mark.parametrize('sentence,source', [
    ('keras 非常适合构建模型。', 'Keras is highly suitable for building models.'),
    ('来源指出 detectron2 有基于 pytest 的测试。', 'Detectron2 has pytest-based testing.'),
    ('ml-cvnets 不太适合生产部署。', 'ml-cvnets is less ideal for production deployment.'),
    ('来源记录 YAML 配置支持扩展。', 'YAML-based configuration supports extension.'),
    ('来源记录 Sphinx 文档覆盖接口。', 'Sphinx-based documentation covers interfaces.'),
    ('keras 的基准测试可能不稳定。', 'Keras benchmarks may be flaky.'),
])
def test_cross_language_eligibility_handles_intensifiers_and_source_modifiers(sentence, source):
    from mo_api.services.reader_report_validation import _cross_language_lexical_miss
    assert _cross_language_lexical_miss(sentence,[source],polarity_sources=[source])


def test_source_modifier_does_not_authorize_new_entity_or_changed_number():
    from mo_api.services.reader_report_validation import _cross_language_lexical_miss
    source='Keras is less ideal for production deployment and has pytest-based testing.'
    assert not _cross_language_lexical_miss('Keras 使用 unittest 测试。',[source],polarity_sources=[source])
    assert not _cross_language_lexical_miss('Keras 有 99 个测试。',[source],polarity_sources=[source])
    assert not _cross_language_lexical_miss('Keras 已完成实验。',[source],polarity_sources=[source])
    assert not _cross_language_lexical_miss('Keras 的基准测试不稳定。',
        ['Keras benchmarks are stable.'],polarity_sources=['Keras benchmarks are stable.'])
    assert not _cross_language_lexical_miss('Keras 基准不稳定且没有文档。',
        ['Keras benchmarks may be flaky and documentation is complete.'],
        polarity_sources=['Keras benchmarks may be flaky and documentation is complete.'])


def test_scope_polarity_must_belong_to_each_exact_approved_clause():
    from mo_api.services.reader_report_validation import _scope_contradiction
    sources=['纳入已批准任务和计划中的来源','排除已批准范围之外且未经核验的来源']
    assert not _scope_contradiction('证据取舍遵循两条准则：'+sources[0]+'；'+sources[1]+'。',sources)
    assert _scope_contradiction('纳入已批准任务和计划中的来源；没有文档可用。',sources)
    assert _scope_contradiction('使用 99 个数据集；'+sources[1]+'。',sources)


@pytest.mark.parametrize('mutation',[None,'version','task','hash','relation','ambiguous'])
def test_readable_relation_uses_only_its_exact_frozen_artifact(mutation):
    from mo_api.services.reader_report_validation import _readable_relation_text
    from mo_api.models.research_artifact import ArtifactType,LandscapeEntity,LandscapeRelationship
    from mo_api.models.report_v3 import ArtifactReference
    from mo_api.models.report_support import SupportOrigin
    from mo_api.services.report_context import source_fingerprint
    _,packet,_=_case()
    text='repo-a implements family-a'
    entry=packet.selected_support_entries[0].model_copy(update={'text':text,'origin':SupportOrigin(
        artifact=ArtifactReference(artifact_type='research_landscape',artifact_id='landscape',version=1),
        pointer='/payload/relationships/0',value_hash=source_fingerprint({'value':text}))})
    entities=[LandscapeEntity(id='repo-a',name='keras',entity_type='repository'),
              LandscapeEntity(id='family-a',name='machine learning library',entity_type='approach')]
    artifact=SimpleNamespace(id='landscape',version=1,task_id='t1',payload=SimpleNamespace(entities=entities,
        relationships=[LandscapeRelationship(source_id='repo-a',target_id='family-a',relationship='implements')]))
    if mutation=='version': artifact.version=2
    if mutation=='task': artifact.task_id='foreign'
    if mutation=='hash': entry=entry.model_copy(update={'origin':entry.origin.model_copy(update={'value_hash':'sha256:'+'0'*64})})
    if mutation=='relation': artifact.payload.relationships[0].relationship='outperforms'
    if mutation=='ambiguous': entities.append(LandscapeEntity(id='repo-a',name='another',entity_type='repository'))
    result=_readable_relation_text(entry,{ArtifactType.RESEARCH_LANDSCAPE:artifact},'t1')
    assert result==('keras implements machine learning library' if mutation is None else None)


@pytest.mark.asyncio
@pytest.mark.parametrize('prior_failure',[None,'UNIT_NOT_AUTHORIZED','ASSERTION_KIND_MISMATCH'])
async def test_final_repair_is_targeted_and_always_grounded_again(prior_failure):
    from mo_api.models.reader_report import GroundingReview
    from mo_api.services.reader_report_pipeline import ReaderReadyReportPipeline
    from mo_api.services.artifact_validation import ValidationIssue
    draft, packet, _ = _case()
    pipeline = object.__new__(ReaderReadyReportPipeline)
    pipeline.operation_key='op'
    pipeline.stage_repo=SimpleNamespace(list_for_operation=lambda _key: [SimpleNamespace(
        stage_name='section_final_validation_regeneration',section_key='experiment_plan',
        failure_data={'issue_codes':[prior_failure]})] if prior_failure else [])
    calls = []
    async def write(**kw):
        calls.append(('write',kw)); return kw['existing']
    async def ground(*args,**kw):
        calls.append(('ground',kw)); return review.model_copy(update={'summary':'still requires revision'})
    pipeline._write_sections=write
    pipeline._review_grounding=ground
    pipeline._reject_model_sentences=lambda *args: calls.append(('validate',{}))
    review=GroundingReview(status='needs_revision',summary='numeric mismatch')
    drafts={'experiment_plan':draft}
    revised, final = await pipeline._repair_final_validation(outline=None,drafts=drafts,
        packets={'experiment_plan':packet},review=review,
        issues=[ValidationIssue(code='NUMERIC_SOURCE_CONTEXT_MISSING',message='missing exact quantity',
            section_key='experiment_plan',blocking=True)])
    assert [c[0] for c in calls] == ['write','validate','ground']
    assert calls[0][1]['only']==['experiment_plan']
    assert ('Do NOT delete' in calls[0][1]['revisions']['experiment_plan'].feedback) is (prior_failure=='UNIT_NOT_AUTHORIZED')
    assert ('assertion rows MUST use kind=claim' in calls[0][1]['revisions']['experiment_plan'].feedback) is (prior_failure=='ASSERTION_KIND_MISMATCH')
    assert calls[0][1]['authorized_revision_locations']=={'experiment_plan':{
        a.location.model_dump_json() for a in draft.sentence_annotations}}
    assert calls[2][1]['previous_review'] is review
    assert final.status=='needs_revision'  # Repair does not manufacture a passing gate.


def test_exact_grounding_requires_all_bindings_and_current_fingerprint():
    from mo_api.models.reader_report import GroundingReview, GroundingBindingAssessment
    from mo_api.services.reader_report_validation import _exact_sentence_supported,narrative_report_fingerprint
    draft,_,_=_case()
    a=draft.claim_anchors[0]
    assessment=GroundingBindingAssessment(section_key=draft.section_key,location=a.location,
        sentence_hash=a.sentence_content_hash,claim_id=a.claim_id,evidence_ids=a.evidence_ids,
        relationship=a.relationship,status='supported',rationale='source-faithful')
    fp=narrative_report_fingerprint([draft])
    review=GroundingReview(status='pass',summary='checked',draft_fingerprint=fp,binding_assessments=[assessment])
    assert _exact_sentence_supported(draft,a.location,[review],fp)
    assert not _exact_sentence_supported(draft,a.location,[review],'changed')
    incomplete=review.model_copy(update={'binding_assessments':[]})
    assert not _exact_sentence_supported(draft,a.location,[incomplete],fp)
    wrong=review.model_copy(update={'binding_assessments':[assessment.model_copy(update={'claim_id':'wrong'})]})
    assert not _exact_sentence_supported(draft,a.location,[wrong],fp)
