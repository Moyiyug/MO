"""Select exact final-gate corrections and apply only text patches to frozen bindings."""
import hashlib
import json

from ..models.reader_report import GlobalEditGeneration
from .report_final_gate import current_publish_blockers
from .report_support_policy import _unique_support_id


_LIST_FIELDS = {
    "teaching_example": "teaching_examples", "misconception_correction": "misconception_corrections",
    "project_implication": "project_implications", "limitation": "limitations",
    "follow_up_question": "follow_up_questions",
}


def _matches(issue, section, location):
    if issue.section_key != section:
        return False
    field = issue.field or ""
    kind = location.field.value
    if field == f"edited_drafts.{section}.{kind}.{location.sentence_index}":
        return True
    if kind == "paragraph":
        return field == f"{section}.paragraphs.{location.paragraph_anchor}"
    if kind in _LIST_FIELDS:
        return field == f"{section}.{_LIST_FIELDS[kind]}.{location.item_index}"
    return field == f"{section}.{kind}"


def correction_payload(drafts, packets, review, issues, source_entities):
    items = []
    for key, draft in drafts.items():
        for annotation in draft.sentence_annotations:
            anchors = [a for a in draft.claim_anchors if a.location == annotation.location]
            rejected = [a for a in review.binding_assessments if a.section_key == key
                        and a.location == annotation.location and a.status != "supported"
                        and any(a.sentence_hash == anchor.sentence_content_hash
                                and a.claim_id == anchor.claim_id
                                and set(a.evidence_ids) == set(anchor.evidence_ids)
                                and a.relationship == anchor.relationship for anchor in anchors)]
            findings = [i for i in current_publish_blockers(issues) if _matches(i, key, annotation.location)]
            if not rejected and not findings:
                continue
            packet = packets[key]
            ids = {_unique_support_id(packet.selected_support_entries, a.claim_id) for a in anchors}
            items.append({"section_key": key, "location": annotation.location.model_dump(mode="json"),
                "text": annotation.text, "kind": annotation.kind.value,
                "must_change": bool(rejected) or any(i.code == "INTERNAL_ID_LEAKED" for i in findings),
                "feedback": list(dict.fromkeys([a.rationale for a in rejected] + [i.message for i in findings])),
                "bindings": [a.model_dump(mode="json") for a in anchors],
                "support_entries": [e.model_dump(mode="json") for e in packet.selected_support_entries if e.support_id in ids]})
    if len(items) > 16:
        raise ValueError("Sentence correction exceeds the bounded patch capacity")
    return {"correction_items": items, "source_entities": source_entities,
            "draft_fingerprints": {
                key: hashlib.sha256(json.dumps(draft.model_dump(mode="json"),
                    sort_keys=True,ensure_ascii=False).encode("utf-8")).hexdigest()
                for key,draft in drafts.items()}}


def apply_corrections(drafts, payload, generated: GlobalEditGeneration):
    from .reader_report_llm import _apply_global_sentence_edits
    from .reader_report_validation import bind_narrative_draft_fingerprints
    key = lambda section, location: (section, json.dumps(location, sort_keys=True))
    allowed = {key(item["section_key"],item["location"]): item for item in payload["correction_items"]}
    if "edited_section_drafts" in generated.model_fields_set or not generated.sentence_edits:
        raise ValueError("Sentence correction requires compact text patches")
    supplied = {}
    for edit in generated.sentence_edits:
        identity = key(edit.section_key, edit.location.model_dump(mode="json"))
        if identity not in allowed or edit.replacement_text.strip() == allowed[identity]["text"].strip():
            raise ValueError("Sentence correction must change only an authorized sentence")
        supplied[identity] = edit
    if any(item["must_change"] and identity not in supplied for identity,item in allowed.items()):
        raise ValueError("Sentence correction omitted a rejected sentence")
    return [bind_narrative_draft_fingerprints(draft)
            for draft in _apply_global_sentence_edits(drafts, generated)]
