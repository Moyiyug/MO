"""Final V2 review must bind judgments by explicit identity, not prose order."""
import json

import pytest

from mo_api.services.reader_report_llm import ReaderReportGroundingReviewer
from mo_api.services.reader_report_prompts import build_review_messages, sent_prompt_text
from mo_api.tests.unit.test_reader_report_llm import AsyncFakeGateway, _draft
from mo_api.tests.unit.test_report_final_support import _case


CONTRACT = "indexed-bindings-v1"


def _data(request):
    return json.loads(request.messages[-1]["content"].split(
        "<untrusted_source_data>\n", 1)[1].split("\n</untrusted_source_data>", 1)[0])["review_payload"]


def test_review_items_join_sentence_and_all_sources_in_anchor_order():
    draft, packet, _ = _case()
    extra = packet.selected_support_entries[0].model_copy(update={
        "support_id": "second", "claim_id": "second-alias", "text": "Second source context."})
    unrelated = extra.model_copy(update={"support_id": "unrelated", "claim_id": "unrelated-alias",
                                         "text": "Must not enter review."})
    packet = packet.model_copy(update={"selected_support_entries": (
        *packet.selected_support_entries, extra, unrelated)})
    first = draft.claim_anchors[0]
    draft.claim_anchors = [first.model_copy(update={"claim_id": "second-alias"}), first]
    payload = {"review_contract": CONTRACT, "drafts": [draft], "packets": [packet]}
    before = draft.model_dump_json(), packet.model_dump_json()
    request = build_review_messages("grounding", payload)
    data = _data(request)
    items = data["binding_review_items"]
    assert [item["review_index"] for item in items] == [0, 1]
    assert all(item["text"] == draft.lead for item in items)
    assert all(len(item["sentence_bindings"]) == 2 for item in items)
    assert items[0]["binding"]["claim_id"] == "second-alias"
    entries = data["packets"][0]["selected_support_entries"]
    assert {entry["support_id"] for entry in entries} == {first.claim_id, "second"}
    assert entries[0]["text"] == packet.selected_support_entries[0].text
    assert "Must not enter review." not in sent_prompt_text(request)
    assert "review_index" in request.messages[0]["content"]
    assert before == (draft.model_dump_json(), packet.model_dump_json())


@pytest.mark.asyncio
@pytest.mark.parametrize("corruption", [None, "duplicate", "missing", "unknown", "no_index", "unsupported"])
async def test_review_ids_reorder_results_and_fail_closed_on_bad_identity(corruption):
    draft = _draft("conclusion")
    # The model replies in a different order. Index 0 still belongs to the title.
    judgments = [{"review_index": i, "status": "supported", "rationale": f"binding-{i}"}
                 for i in reversed(range(len(draft.claim_anchors)))]
    if corruption == "duplicate":
        judgments[0]["review_index"] = judgments[1]["review_index"]
    elif corruption == "missing":
        judgments.pop()
    elif corruption == "unknown":
        judgments[0]["review_index"] = 99
    elif corruption == "no_index":
        for item in judgments:
            item.pop("review_index")
    elif corruption == "unsupported":
        judgments[0]["status"] = "unsupported"
    response = {"status": "pass", "summary": "Review.", "binding_judgments": judgments,
                "resolved_issue_fingerprints": ["old-issue"]}
    reviewer = ReaderReportGroundingReviewer(gateway=AsyncFakeGateway(lambda *_: json.dumps(response)))
    result = await reviewer.review({"review_contract": CONTRACT, "drafts": [draft],
        "review_stage": "post_edit", "allowed_resolution_fingerprints": ["old-issue"]})
    if corruption is None:
        assert [item.rationale for item in result.binding_assessments] == ["binding-0", "binding-1", "binding-2"]
        assert result.status == "pass"
    else:
        assert result.status == "needs_revision"
        assert not result.resolved_issue_fingerprints
        if corruption != "unsupported":
            assert not result.binding_assessments


def test_review_batches_keep_nonadjacent_sentence_anchors_together():
    draft = _draft("conclusion")
    # 24 interleaved anchors: each of three sentences has eight sources.
    draft.claim_anchors *= 8
    payloads = ReaderReportGroundingReviewer.send_payloads({
        "review_contract": CONTRACT, "drafts": [draft]})
    locations = []
    for payload in payloads:
        anchors = payload["drafts"][0].claim_anchors
        assert len(anchors) <= 12
        locations.append({anchor.location.model_dump_json() for anchor in anchors})
    assert len(payloads) == 3
    assert all(not left.intersection(right) for i, left in enumerate(locations) for right in locations[i+1:])


def test_one_oversized_sentence_group_is_rejected_before_any_request():
    draft = _draft("conclusion")
    draft.claim_anchors = [draft.claim_anchors[0]] * 13
    with pytest.raises(ValueError, match="sentence.*budget"):
        ReaderReportGroundingReviewer.send_payloads({"review_contract": CONTRACT, "drafts": [draft]})


def test_legacy_prompt_keeps_original_contract_and_payload():
    payload = {"drafts": [_draft("conclusion").model_dump(mode="json")]}
    assert _data(build_review_messages("grounding", payload)) == payload


def test_semantic_review_contract_preserves_translation_and_source_constraints():
    request = build_review_messages("grounding", {"review_contract": "indexed-bindings-v2", "drafts": []})
    system = request.messages[0]["content"]
    assert "faithful Chinese translation" in system
    assert "independent source clauses may be omitted" in system
    assert "preserve negation" in system
    assert "review_index" in system


@pytest.mark.parametrize('proposal',[True,False])
def test_final_sentence_review_puts_frozen_plan_at_exact_item_without_hiding_evidence(proposal):
    draft,packet,item=_case()
    entry=packet.selected_support_entries[0]
    if proposal:
        from mo_api.models.reader_report import NarrativeSentenceKind
        draft.sentence_annotations[1].kind=NarrativeSentenceKind.PROPOSAL
        entry=entry.model_copy(update={'kind':'proposal','text':'Evaluate only if the condition is verified; not a recommendation.',
            'allowed_uses':('planned_action',)})
        packet=packet.model_copy(update={'selected_support_entries':(entry,)})
    request=build_review_messages('grounding',{'review_contract':'indexed-bindings-precise-v1',
        'plan_grounding':'frozen-plan-v1','drafts':[draft],'packets':[packet]})
    data=_data(request)
    reviewed=data['binding_review_items'][0]
    assert bool(reviewed.get('authorized_plan_support')) is proposal
    if proposal:
        assert reviewed['authorized_plan_support'][0]['text']==entry.text
        assert reviewed['authorized_plan_support'][0]['origin']==entry.origin.model_dump(mode='json')
    assert data['packets'][0]['evidence'][0]['quote_or_summary']==item.quote_or_summary
    assert data['packets'][0]['selected_support_entries'][0]['evidence_refs']==[r.model_dump(mode='json') for r in entry.evidence_refs]
    assert 'future condition' in request.messages[0]['content']
    assert 'completed work remains unsupported' in request.messages[0]['content']


@pytest.mark.asyncio
async def test_semantic_review_repairs_missing_indices_once():
    draft = _draft("conclusion")
    def respond(_profile, _messages, index):
        judgments = [{"status":"supported", "rationale":"Exact."} for _ in draft.claim_anchors]
        if index:
            for i, item in enumerate(judgments): item["review_index"] = i
        return json.dumps({"status":"pass","summary":"Reviewed.","binding_judgments":judgments})
    gateway = AsyncFakeGateway(respond)
    result = await ReaderReportGroundingReviewer(gateway=gateway).review({
        "review_contract":"indexed-bindings-v2", "drafts":[draft]})
    assert len(gateway.calls) == 2
    assert result.status == "pass"
    assert len(result.binding_assessments) == len(draft.claim_anchors)


@pytest.mark.parametrize("bad_id", ["unknown", "ambiguous"])
def test_review_does_not_borrow_unresolved_or_ambiguous_support(bad_id):
    from mo_api.services.report_support_policy import SupportUseError
    draft, packet, _ = _case()
    entry = packet.selected_support_entries[0]
    if bad_id == "ambiguous":
        packet = packet.model_copy(update={"selected_support_entries": (
            entry.model_copy(update={"claim_id": bad_id}),
            entry.model_copy(update={"support_id": "duplicate", "claim_id": bad_id}))})
    draft.claim_anchors[0].claim_id = bad_id
    with pytest.raises(SupportUseError):
        build_review_messages("grounding", {"review_contract": CONTRACT,
            "drafts": [draft], "packets": [packet]})


@pytest.mark.asyncio
@pytest.mark.parametrize("contract,plan_context", [(CONTRACT,False), ("indexed-bindings-v2",False),
    ("indexed-bindings-precise-v1",False), ("indexed-bindings-precise-v1",True)])
async def test_indexed_review_cache_text_matches_actual_sent_prompt(contract,plan_context):
    drafts = [_draft(key) for key in ("conclusion", "problem_framing", "research_landscape",
                                      "method_comparison", "experiment_plan")]
    def respond(_profile, messages, _index):
        data = json.loads(messages[-1]["content"].split("<untrusted_source_data>\n", 1)[1].split(
            "\n</untrusted_source_data>", 1)[0])["review_payload"]
        return json.dumps({"status": "pass", "summary": "Bounded review.", "binding_judgments": [
            {"review_index": item["review_index"], "status": "supported", "rationale": "Exact item."}
            for item in data["binding_review_items"]]})
    gateway = AsyncFakeGateway(respond)
    payload = {"review_contract": contract, "drafts": drafts, "review_stage": "post_edit"}
    if plan_context:
        payload["plan_grounding"] = "frozen-plan-v1"
    if contract == "indexed-bindings-precise-v1":
        payload["source_entities"] = [{"id": "entity-id", "name": "repository-name", "artifact_version": 1}]
    result = await ReaderReportGroundingReviewer(gateway=gateway).review(payload)
    expected = [sent_prompt_text(build_review_messages("grounding", batch))
                for batch in ReaderReportGroundingReviewer.send_payloads(payload)]
    assert expected == ["\n".join(message["content"] for message in call["messages"])
                        for call in gateway.calls]
    assert result.status == "pass"
    assert len(result.binding_assessments) == sum(len(d.claim_anchors) for d in drafts)
    expected_route = "report.grounding_precise" if contract == "indexed-bindings-precise-v1" else "report.grounding"
    assert all(call["recipe_id"] == expected_route for call in gateway.calls)
    if contract == "indexed-bindings-precise-v1":
        assert all("repository-name" in text for text in expected)
