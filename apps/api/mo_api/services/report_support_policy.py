"""Single support-use resolver shared by outline, packets, sentences, and confirm."""

from __future__ import annotations

import re

from ..models.report_support import (
    NarrativeSectionDraftV2,
    SectionEvidencePacketV2,
    SupportCatalog,
    SupportEntry,
)
from ..services.artifact_validation import ValidationIssue

_COMPLETED = re.compile(
    r"已经验证|已验证|已完成实验|has been verified|outperformed the baseline",
    re.IGNORECASE,
)
_REPRODUCED = re.compile(r"已复现|复现成功|reproduced successfully|reproduction succeeded", re.IGNORECASE)
_NUMERIC = re.compile(r"\d+(?:\.\d+)?\s*(?:%|倍|ms|秒|s)(?!\w)", re.IGNORECASE)
_COMPARISON = re.compile(r"优于|better than|outperform", re.IGNORECASE)


class SupportUseError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def canonical_support_id(catalog: SupportCatalog, token: str) -> str:
    """Map a support id or a unique claim alias to one catalog id."""
    return _unique_support_id(catalog.entries, token)


def resolve_packet_support(
    catalog: SupportCatalog,
    packet: SectionEvidencePacketV2,
    support_id: str,
    use: str,
) -> SupportEntry:
    """Resolve one support inside this task, packet, and content hash."""
    if packet.task_id != catalog.task_id:
        raise SupportUseError("EVIDENCE_REFERENCE_INVALID", "support is outside this task")
    entry = resolve_support(catalog, support_id, use)
    selected = next(
        (item for item in packet.selected_support_entries if item.support_id == entry.support_id),
        None,
    )
    if selected is None:
        raise SupportUseError("EDITOR_UNAPPROVED_CLAIM", "support is outside this chapter packet")
    if (
        selected.origin.value_hash != entry.origin.value_hash
        or selected.text != entry.text
    ):
        raise SupportUseError("EVIDENCE_REFERENCE_INVALID", "support content hash changed")
    return entry


def _unique_support_id(entries, token: str) -> str:
    exact = [item.support_id for item in entries if item.support_id == token]
    if len(exact) > 1:
        raise SupportUseError("CLAIM_ID_COLLISION", "support id is ambiguous")
    if len(exact) == 1:
        return exact[0]
    aliased = [item.support_id for item in entries if item.claim_id == token]
    if len(aliased) > 1:
        raise SupportUseError("CLAIM_ID_COLLISION", "support alias is ambiguous")
    if len(aliased) == 1:
        return aliased[0]
    raise SupportUseError("EVIDENCE_REFERENCE_INVALID", "support id is unknown")


def resolve_support(catalog: SupportCatalog, support_id: str, use: str) -> SupportEntry:
    canonical = canonical_support_id(catalog, support_id)
    entry = next(item for item in catalog.entries if item.support_id == canonical)
    if use not in entry.allowed_uses:
        raise SupportUseError(
            "ASSERTION_KIND_MISMATCH",
            "support is not authorized for this use",
        )
    if use == "assertion" and entry.kind == "source_observation":
        raise SupportUseError(
            "ASSERTION_KIND_MISMATCH",
            "source attribution cannot authorize a run conclusion",
        )
    if (
        use == "assertion"
        and entry.label is not None
        and entry.label.value != "pending"
        and not entry.evidence_refs
    ):
        raise SupportUseError(
            "EVIDENCE_REFERENCE_INVALID",
            "non-pending assertion has no evidence",
        )
    return entry


def project_anchor_catalog(packet) -> list[dict[str, object]]:
    """One prompt row per selected support. The cited id is the support id."""
    rows: list[dict[str, object]] = []
    seen: set[tuple[object, ...]] = set()
    for entry in getattr(packet, "selected_support_entries", ()) or ():
        evidence_ids = [ref.evidence_id for ref in entry.evidence_refs]
        label_value = entry.label.value if getattr(entry, "label", None) is not None else ""
        if entry.kind == "gap" or label_value == "pending":
            label = "pending"
            relationship = "gap"
        elif entry.kind in {"proposal", "constraint"}:
            # Scope and planned actions stay pending support rows, not completed facts.
            label = "pending"
            relationship = "support"
        else:
            label = label_value or "pending"
            relationship = "support"
        identity = (entry.support_id, tuple(evidence_ids), label, relationship)
        if identity in seen:
            continue
        seen.add(identity)
        rows.append(
            {
                "claim_id": entry.support_id,
                "evidence_ids": evidence_ids,
                "label": label,
                "relationship": relationship,
                "requires_user_review": bool(entry.requires_user_review),
                "topic": entry.text,
                "allowed_uses": list(entry.allowed_uses),
            }
        )
    return rows


def bindings_from_production_draft(draft, packet):
    """Join a shipped NarrativeSectionDraft to the packet's support ids."""
    from ..models.reader_report import NarrativeSentenceField, NarrativeSentenceKind
    from ..models.report_support import NarrativeSectionDraftV2, SentenceBindingV2

    kind_map = {
        NarrativeSentenceKind.TRANSITION: ("structural", "transition"),
        NarrativeSentenceKind.QUESTION: ("structural", "question"),
        NarrativeSentenceKind.PROPOSAL: ("proposal", None),
        NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM: ("source_attribution", None),
        NarrativeSentenceKind.CLAIM: ("assertion", None),
        NarrativeSentenceKind.RUNTIME_CLAIM: ("assertion", None),
        NarrativeSentenceKind.TEACHING: ("assertion", None),
        NarrativeSentenceKind.LIMITATION: ("gap", None),
    }
    heading_fields = {
        NarrativeSentenceField.TITLE,
        NarrativeSentenceField.TEACHING_EXAMPLE,
    }
    bindings = []
    for annotation in getattr(draft, "sentence_annotations", ()) or ():
        if (
            annotation.kind is NarrativeSentenceKind.TEACHING
            and annotation.location.field in heading_fields
        ):
            kind, reason = "structural", "heading"
        else:
            mapped = kind_map.get(annotation.kind)
            if mapped is None:
                continue
            kind, reason = mapped
        support_ids: tuple[str, ...] = ()
        if kind != "structural":
            anchors = _anchors_for_annotation(draft, annotation)
            support_ids = tuple(dict.fromkeys(
                _support_id_for_claim(packet, anchor.claim_id) or anchor.claim_id
                for anchor in anchors
            ))
            if support_ids:
                kinds = {_kind_for_support(packet, token, kind) for token in support_ids}
                if len(kinds) == 1:
                    kind = kinds.pop()
        bindings.append(
            SentenceBindingV2(
                location=annotation.location,
                sentence_hash="sha256:" + "0" * 64,
                kind=kind,  # type: ignore[arg-type]
                support_ids=support_ids,
                structural_reason=reason,  # type: ignore[arg-type]
            )
        )
    if not bindings:
        return None
    return NarrativeSectionDraftV2(
        section_key=draft.section_key,
        title=draft.title,
        lead=draft.lead,
        paragraphs=tuple(draft.paragraphs),
        teaching_examples=tuple(getattr(draft, "teaching_examples", ()) or ()),
        misconception_corrections=tuple(getattr(draft, "misconception_corrections", ()) or ()),
        project_implications=tuple(getattr(draft, "project_implications", ()) or ()),
        limitations=tuple(getattr(draft, "limitations", ()) or ()),
        follow_up_questions=tuple(getattr(draft, "follow_up_questions", ()) or ()),
        bindings=tuple(bindings),
    )


def _anchor_for_annotation(draft, annotation):
    return next(iter(_anchors_for_annotation(draft, annotation)), None)


def _anchors_for_annotation(draft, annotation):
    location = annotation.location
    location_key = location.model_dump(mode="json")
    anchors = []
    for anchor in getattr(draft, "claim_anchors", ()) or ():
        anchor_location = getattr(anchor, "location", None)
        if anchor_location is not None and anchor_location.model_dump(mode="json") == location_key:
            anchors.append(anchor)
    for anchor in getattr(draft, "claim_anchors", ()) or ():
        if getattr(anchor, "location", None) is not None:
            continue
        if (
            getattr(location, "paragraph_anchor", None)
            and getattr(anchor, "paragraph_anchor", None) == location.paragraph_anchor
            and getattr(anchor, "sentence_index", None) == location.sentence_index
        ):
            anchors.append(anchor)
    return anchors


def _support_id_for_claim(packet, claim_id: str) -> str | None:
    try:
        return _unique_support_id(
            tuple(getattr(packet, "selected_support_entries", ()) or ()),
            claim_id,
        )
    except SupportUseError:
        return None


def review_model_sentences(catalog: SupportCatalog, packets, drafts) -> list[ValidationIssue]:
    """Check the model's own sentences against the v2 packet, not the support text."""
    issues: list[ValidationIssue] = []
    for key, draft in drafts.items():
        packet = packets.get(key) if isinstance(packets, dict) else None
        if packet is None or not getattr(draft, "sentence_annotations", ()):
            continue
        projected = bindings_from_production_draft(draft, packet)
        if projected is None:
            continue
        for binding in projected.bindings:
            found = validate_bindings(
                projected.model_copy(update={"bindings": (binding,)}), packet, catalog
            )
            issues.extend(issue.model_copy(update={
                "field": binding.location.model_dump_json(),
                "regeneration_target": key,
            }) for issue in found)
    return issues


def confirm_v2_support(snapshot) -> None:
    """Confirm uses the same resolver as packets and sentence checks."""
    manifest = getattr(snapshot, "support_manifest", None) or {}
    raw = manifest.get("catalog") if isinstance(manifest, dict) else None
    if not isinstance(raw, dict):
        return
    from ..models.report_support import SupportCatalog

    catalog = SupportCatalog.model_validate(raw)
    for entry in catalog.entries:
        if "assertion" in entry.allowed_uses:
            resolve_support(catalog, entry.support_id, "assertion")


def materialize_v2_bindings(draft, catalog, aliases: dict[str, str]):
    """Replace model hashes and aliases. Unknown aliases stay unresolved."""
    from .reader_report_validation import narrative_sentence_hash

    known = {entry.support_id for entry in catalog.entries}
    field_order = {
        "title": 0,
        "lead": 1,
        "paragraph": 2,
        "teaching_example": 3,
        "misconception_correction": 4,
        "project_implication": 5,
        "limitation": 6,
        "follow_up_question": 7,
    }
    texts = {"title": draft.title, "lead": draft.lead}
    issues: list[str] = []
    bindings = []
    for binding in draft.bindings:
        mapped: list[str] = []
        for token in binding.support_ids:
            if token in aliases:
                mapped.append(aliases[token])
            elif token in known:
                mapped.append(token)
            else:
                issues.append("SEMANTIC_ALIAS_UNRESOLVED")
        field = binding.location.field.value
        text = texts.get(field) or draft.lead
        bindings.append(
            binding.model_copy(
                update={
                    "support_ids": tuple(mapped),
                    "sentence_hash": narrative_sentence_hash(text),
                }
            )
        )
    bindings.sort(
        key=lambda item: (
            field_order.get(item.location.field.value, 99),
            item.location.sentence_index,
            item.location.item_index or 0,
        )
    )
    return draft.model_copy(update={"bindings": tuple(bindings)}), tuple(dict.fromkeys(issues))


def validate_bindings(
    draft: NarrativeSectionDraftV2,
    packet: SectionEvidencePacketV2,
    catalog: SupportCatalog,
) -> list[ValidationIssue]:
    """Grounding, editing, and confirmation all call this function."""
    allowed = {item.support_id for item in packet.selected_support_entries}
    issues: list[ValidationIssue] = []
    for binding in draft.bindings:
        sentence = _located_text(draft, binding.location)
        if binding.kind == "structural":
            if binding.support_ids or binding.structural_reason is None:
                issues.append(_issue("ASSERTION_KIND_MISMATCH", draft.section_key))
            if (
                _NUMERIC.search(sentence)
                or _COMPARISON.search(sentence)
                or _COMPLETED.search(sentence)
                or _REPRODUCED.search(sentence)
            ):
                issues.append(_issue("ASSERTION_KIND_MISMATCH", draft.section_key))
            continue
        if binding.structural_reason is not None or not binding.support_ids:
            issues.append(_issue("ASSERTION_KIND_MISMATCH", draft.section_key))
            continue
        if binding.kind in {"proposal", "gap", "scope"} and (
            _COMPLETED.search(sentence) or _REPRODUCED.search(sentence)
        ):
            issues.append(_issue("PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED", draft.section_key))
        if binding.kind == "source_attribution" and _REPRODUCED.search(sentence):
            issues.append(_issue("STATIC_EVIDENCE_PRESENTED_AS_RUNTIME", draft.section_key))
        if binding.kind == "proposal" and (
            _NUMERIC.search(sentence) or _unplanned_comparison(sentence)
        ):
            issues.append(_issue("ASSERTION_KIND_MISMATCH", draft.section_key))
        packet_evidence = {item.id for item in packet.evidence}
        cited_evidence: set[str] = set()
        for support_id in binding.support_ids:
            try:
                canonical = canonical_support_id(catalog, support_id)
            except SupportUseError as exc:
                issues.append(_issue(exc.code, draft.section_key))
                continue
            if canonical not in allowed:
                code = (
                    "EDITOR_UNAPPROVED_CLAIM"
                    if any(item.support_id == canonical for item in catalog.entries)
                    else "EVIDENCE_REFERENCE_INVALID"
                )
                issues.append(_issue(code, draft.section_key))
                continue
            try:
                entry = resolve_packet_support(
                    catalog, packet, canonical, _use_for_kind(binding.kind)
                )
            except SupportUseError as exc:
                issues.append(_issue(exc.code, draft.section_key))
                continue
            cited_evidence.update(ref.evidence_id for ref in entry.evidence_refs)
        if binding.kind == "assertion" and (
            not cited_evidence or not cited_evidence <= packet_evidence
        ):
            issues.append(_issue("EVIDENCE_REFERENCE_INVALID", draft.section_key))
    return issues


def _located_text(draft: NarrativeSectionDraftV2, location) -> str:
    """Check the sentence at the binding, not the rest of the chapter."""
    from .reader_report_evidence import split_narrative_sentence_spans

    text = _located_field_text(draft, location)
    spans = split_narrative_sentence_spans(text)
    return spans[location.sentence_index][0] if location.sentence_index < len(spans) else ""


def _unplanned_comparison(sentence: str) -> bool:
    """An explicit future success criterion is not an observed comparison."""
    for clause in re.split(r"[。；;]", sentence):
        for match in _COMPARISON.finditer(clause):
            prefix = clause[:match.start()]
            if not re.search(r"(?:成功标准|验收标准|目标|是否|success criterion|target)\s*[：:]?[^，,。；;]{0,30}$", prefix, re.I):
                return True
    return False


def _located_field_text(draft: NarrativeSectionDraftV2, location) -> str:
    field = location.field.value if hasattr(location.field, "value") else str(location.field)
    if field == "title":
        return draft.title
    if field == "lead":
        return draft.lead
    if field == "paragraph":
        anchor = getattr(location, "paragraph_anchor", None)
        for paragraph in draft.paragraphs:
            if paragraph.anchor == anchor:
                return paragraph.text
        return ""
    collections = {
        "teaching_example": draft.teaching_examples,
        "misconception_correction": draft.misconception_corrections,
        "project_implication": draft.project_implications,
        "limitation": draft.limitations,
        "follow_up_question": draft.follow_up_questions,
    }
    items = collections.get(field, ())
    index = location.item_index if location.item_index is not None else 0
    if 0 <= index < len(items):
        return items[index]
    return ""


def _kind_for_support(packet, support_id: str, kind: str) -> str:
    """Keep proposal, gap, and scope rows on the use the entry actually allows."""
    entry = next(
        (item for item in packet.selected_support_entries if item.support_id == support_id),
        None,
    )
    if entry is None:
        return kind
    uses = set(entry.allowed_uses)
    if uses == {"scope"}:
        return "scope"
    if uses == {"planned_action"} and kind == "assertion":
        return "proposal"
    if uses == {"gap_notice"} and kind == "assertion":
        return "gap"
    return kind


def _use_for_kind(kind: str) -> str:
    return {
        "assertion": "assertion",
        "source_attribution": "source_attribution",
        "scope": "scope",
        "proposal": "planned_action",
        "gap": "gap_notice",
    }.get(kind, "assertion")


def _issue(code: str, section_key: str) -> ValidationIssue:
    return ValidationIssue(
        code=code,
        message="sentence support does not match the frozen catalog",
        blocking=True,
        section_key=section_key,  # type: ignore[arg-type]
    )
