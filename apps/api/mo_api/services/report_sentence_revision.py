"""Apply one section's text and bindings together, or return the draft unchanged."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection

from ..models.reader_report import NarrativeSectionDraft
from ..models.report_revision import NarrativeUnit, SectionRevision, UnitReplacement
from ..models.report_support import (
    NarrativeSectionDraftV2,
    SectionEvidencePacketV2,
    SentenceBindingV2,
    SupportCatalog,
)
from .reader_report_evidence import split_narrative_sentence_spans
from .report_support_policy import (
    SupportUseError,
    bindings_from_production_draft,
    resolve_packet_support,
    validate_bindings,
)


class SectionRevisionRejected(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def section_fingerprint(units: tuple[NarrativeUnit, ...]) -> str:
    payload = [
        {
            "unit_id": unit.unit_id,
            "position": unit.position,
            "role": unit.role,
            "text": unit.text,
            "support_ids": list(unit.support_ids),
        }
        for unit in units
    ]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def _field_name(field: object) -> str:
    return str(getattr(field, "value", field))


def _sentence_hash(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def _binding_at(
    draft: NarrativeSectionDraftV2,
    *,
    field: str,
    paragraph_anchor: str | None,
    sentence_index: int,
    item_index: int | None = None,
) -> SentenceBindingV2 | None:
    for item in draft.bindings:
        location = item.location
        if _field_name(location.field) != field:
            continue
        if getattr(location, "paragraph_anchor", None) != paragraph_anchor:
            continue
        if getattr(location, "item_index", None) != item_index:
            continue
        if int(getattr(location, "sentence_index", 0) or 0) != sentence_index:
            continue
        return item
    return None


def _unit_from_binding(
    *,
    unit_id: str,
    position: int,
    text: str,
    binding: SentenceBindingV2 | None,
    optional: bool = False,
) -> NarrativeUnit:
    return NarrativeUnit(
        unit_id=unit_id,
        position=position,
        role=(binding.kind if binding is not None else "structural"),
        text=text,
        support_ids=(tuple(binding.support_ids) if binding is not None else ()),
        optional=optional,
    )


# Follow-up questions and teaching examples can be removed. Lead, paragraph, and limitation cannot.
_OPTIONAL_LIST_FIELDS = frozenset({"teaching_example", "follow_up_question"})
_LIST_FIELD_ATTRS = (
    ("teaching_example", "teaching_examples"),
    ("misconception_correction", "misconception_corrections"),
    ("project_implication", "project_implications"),
    ("limitation", "limitations"),
    ("follow_up_question", "follow_up_questions"),
)
_LIST_FIELD_NAMES = frozenset(field for field, _attr in _LIST_FIELD_ATTRS)


def units_from_draft(draft: NarrativeSectionDraftV2) -> tuple[NarrativeUnit, ...]:
    stored = getattr(draft, "units", ()) or ()
    if stored:
        return tuple(stored)
    units: list[NarrativeUnit] = []
    position = 0
    if draft.title:
        units.append(_unit_from_binding(
            unit_id="title", position=position, text=draft.title,
            binding=_binding_at(draft, field="title", paragraph_anchor=None, sentence_index=0),
        ))
        position += 1
    if draft.lead:
        binding = next(
            (
                item
                for item in draft.bindings
                if _field_name(item.location.field) == "lead"
            ),
            None,
        )
        units.append(
            _unit_from_binding(
                unit_id="lead",
                position=position,
                text=draft.lead,
                binding=binding,
            )
        )
        position += 1
    for paragraph in draft.paragraphs:
        spans = split_narrative_sentence_spans(paragraph.text)
        # One-sentence paragraphs keep the anchor id so revisions of "p1" still resolve.
        if len(spans) < 2:
            binding = next(
                (
                    item
                    for item in draft.bindings
                    if getattr(item.location, "paragraph_anchor", None) == paragraph.anchor
                ),
                None,
            )
            units.append(
                _unit_from_binding(
                    unit_id=paragraph.anchor,
                    position=position,
                    text=paragraph.text,
                    binding=binding,
                )
            )
            position += 1
            continue
        for index, (sentence, _span) in enumerate(spans):
            units.append(
                _unit_from_binding(
                    unit_id=f"paragraph:{paragraph.anchor}:{index}",
                    position=position,
                    text=sentence,
                    binding=_binding_at(
                        draft,
                        field="paragraph",
                        paragraph_anchor=paragraph.anchor,
                        sentence_index=index,
                    ),
                )
            )
            position += 1
    for field, attr in _LIST_FIELD_ATTRS:
        for item_index, text in enumerate(getattr(draft, attr, ()) or ()):
            spans = split_narrative_sentence_spans(text)
            if not spans and text.strip():
                spans = [(text.strip(), (0, len(text)))]
            for sentence_index, (sentence, _span) in enumerate(spans):
                units.append(
                    _unit_from_binding(
                        unit_id=f"{field}:{item_index}:{sentence_index}",
                        position=position,
                        text=sentence,
                        binding=_binding_at(
                            draft,
                            field=field,
                            paragraph_anchor=None,
                            sentence_index=sentence_index,
                            item_index=item_index,
                        ),
                        optional=field in _OPTIONAL_LIST_FIELDS,
                    )
                )
                position += 1
    return tuple(units)


def apply_section_revision(
    current: NarrativeSectionDraftV2,
    revision: SectionRevision,
    packet: SectionEvidencePacketV2,
    catalog: SupportCatalog,
) -> NarrativeSectionDraftV2:
    """Replace authorized units. Any rejection leaves the previous draft unchanged."""
    if revision.section_key != current.section_key:
        raise SectionRevisionRejected("SECTION_MISMATCH")
    units = units_from_draft(current)
    if revision.base_fingerprint != section_fingerprint(units):
        raise SectionRevisionRejected("STALE_BASE_FINGERPRINT")
    by_id = {unit.unit_id: unit for unit in units}
    if any(item.unit_id not in by_id for item in revision.replacements):
        raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
    if revision.authorized_unit_ids and any(
        item.unit_id not in revision.authorized_unit_ids
        for item in revision.replacements
    ):
        raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
    updated = dict(by_id)
    for replacement in revision.replacements:
        previous = by_id[replacement.unit_id]
        if previous.role == "structural" and replacement.support_ids:
            raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
        for support_id in replacement.support_ids:
            try:
                resolve_packet_support(catalog, packet, support_id, _use_for_role(previous.role))
            except SupportUseError as exc:
                raise SectionRevisionRejected(exc.code) from exc
        if previous.role == "proposal" and _states_finished_result(replacement.text):
            raise SectionRevisionRejected("PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED")
        updated[replacement.unit_id] = previous.model_copy(
            update={"text": replacement.text, "support_ids": replacement.support_ids}
        )
    for unit_id in revision.deleted_optional_unit_ids:
        unit = by_id.get(unit_id)
        if unit is None or not unit.optional:
            raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
        updated.pop(unit_id, None)
    ordered = tuple(
        updated[unit.unit_id] for unit in units if unit.unit_id in updated
    )
    replaced_ids = frozenset(item.unit_id for item in revision.replacements)
    return _draft_with_units(
        current,
        ordered,
        replaced_ids,
        frozenset(revision.deleted_optional_unit_ids),
    )


def _annotation_for_key(draft: object, key: str):
    for item in getattr(draft, "sentence_annotations", ()) or ():
        if item.location.model_dump_json() == key:
            return item
    return None


def _server_unit_id(projected: NarrativeSectionDraftV2, location: object) -> str | None:
    """Server-owned id for a title, lead, paragraph, or list sentence."""
    field = _field_name(getattr(location, "field", ""))
    if field == "title":
        return "title" if projected.title and location.sentence_index == 0 else None
    if field == "lead":
        return "lead" if projected.lead else None
    if field == "paragraph":
        anchor = getattr(location, "paragraph_anchor", None)
        paragraph = next(
            (item for item in projected.paragraphs if item.anchor == anchor),
            None,
        )
        if paragraph is None or not anchor:
            return None
        spans = split_narrative_sentence_spans(paragraph.text)
        if len(spans) < 2:
            return str(anchor)
        index = int(getattr(location, "sentence_index", 0) or 0)
        if index < 0 or index >= len(spans):
            return None
        return f"paragraph:{anchor}:{index}"
    if field not in _LIST_FIELD_NAMES:
        return None
    item_index = getattr(location, "item_index", None)
    if not isinstance(item_index, int) or item_index < 0:
        return None
    attr = dict(_LIST_FIELD_ATTRS)[field]
    items = tuple(getattr(projected, attr, ()) or ())
    if item_index >= len(items):
        return None
    text = str(items[item_index])
    spans = split_narrative_sentence_spans(text)
    if not spans and text.strip():
        spans = [(text.strip(), (0, len(text)))]
    index = int(getattr(location, "sentence_index", 0) or 0)
    if index < 0 or index >= len(spans):
        return None
    return f"{field}:{item_index}:{index}"


def apply_v2_production_revision(
    previous: NarrativeSectionDraft,
    candidate: NarrativeSectionDraft,
    packet: SectionEvidencePacketV2,
    catalog: SupportCatalog | None,
    allowed_location_keys: Collection[str],
) -> NarrativeSectionDraft:
    """Replace authorized production sentences without a bounded prose merge."""
    if catalog is None:
        raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")

    projected = bindings_from_production_draft(previous, packet)
    if projected is None:
        raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
    candidate_projection = bindings_from_production_draft(candidate, packet)
    if candidate_projection is None:
        raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
    replacements_by_location = {
        binding.location.model_dump_json(): binding
        for binding in candidate_projection.bindings
        if binding.location.model_dump_json() in allowed_location_keys
    }
    # A full optional field may be removed when every old coordinate in it is
    # authorized. Partial deletions have ambiguous shifted indices without an
    # explicit patch payload and must still fail closed.
    deleted_location_keys: set[str] = set()
    for field, attr in _LIST_FIELD_ATTRS:
        if field not in _OPTIONAL_LIST_FIELDS or getattr(candidate, attr):
            continue
        field_keys = {annotation.location.model_dump_json()
                      for annotation in previous.sentence_annotations
                      if _field_name(annotation.location.field) == field}
        if field_keys and field_keys <= set(allowed_location_keys):
            deleted_location_keys.update(field_keys)
    if set(replacements_by_location) | deleted_location_keys != set(allowed_location_keys):
        raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
    issues = validate_bindings(candidate_projection.model_copy(update={
        "bindings": tuple(replacements_by_location.values()),
    }), packet, catalog)
    if issues:
        raise SectionRevisionRejected(issues[0].code)
    # The server authorizes only these coordinates; validate their new metadata
    # against the frozen packet before applying text and bindings atomically.
    projected = projected.model_copy(update={"bindings": tuple(
        replacements_by_location.get(binding.location.model_dump_json(), binding)
        for binding in projected.bindings
    )})
    units = units_from_draft(projected)
    by_id = {unit.unit_id: unit for unit in units}
    authorized: list[str] = []
    priors: list[str] = []
    replacements: list[UnitReplacement] = []
    deleted_unit_ids: list[str] = []
    for key in sorted(allowed_location_keys):
        previous_sentence = _annotation_for_key(previous, key)
        candidate_sentence = _annotation_for_key(candidate, key)
        location = None
        if previous_sentence is not None:
            location = previous_sentence.location
        elif candidate_sentence is not None:
            location = candidate_sentence.location
        unit_id = _server_unit_id(projected, location) if location is not None else None
        unit = by_id.get(unit_id) if unit_id is not None else None
        if key in deleted_location_keys and unit is not None and unit.optional:
            deleted_unit_ids.append(unit.unit_id)
            continue
        if unit is None or candidate_sentence is None:
            raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
        authorized.append(unit.unit_id)
        priors.append(unit.text)
        replacements.append(
            UnitReplacement(
                unit_id=unit.unit_id,
                text=candidate_sentence.text,
                support_ids=tuple(unit.support_ids),
            )
        )
    revision = SectionRevision(
        section_key=previous.section_key,
        base_fingerprint=section_fingerprint(units),
        replacements=tuple(replacements),
        deleted_optional_unit_ids=tuple(deleted_unit_ids),
        payload_version=2,
        authorized_unit_ids=tuple(authorized),
        prior_texts=tuple(priors),
    )
    revised = apply_section_revision(projected, revision, packet, catalog)
    copied = previous.model_copy(deep=True)
    by_anchor = {item.anchor: item.text for item in revised.paragraphs}
    paragraphs = [
        (
            paragraph.model_copy(update={"text": by_anchor[paragraph.anchor]})
            if paragraph.anchor in by_anchor
            and by_anchor[paragraph.anchor] != paragraph.text
            else paragraph
        )
        for paragraph in copied.paragraphs
    ]
    text_by_location = {
        item.location.model_dump_json(): item.text
        for item in candidate.sentence_annotations
    }
    sentence_annotations = [
        (
            annotation.model_copy(
                update={
                    "text": text_by_location[annotation.location.model_dump_json()],
                    "kind": _annotation_for_key(candidate, annotation.location.model_dump_json()).kind,
                }
            )
            if annotation.location.model_dump_json() in allowed_location_keys
            else annotation
        )
        for annotation in copied.sentence_annotations
        if annotation.location.model_dump_json() not in deleted_location_keys
    ]
    produced = copied.model_copy(
        update={
            "title": revised.title,
            "lead": revised.lead,
            "paragraphs": paragraphs,
            "sentence_annotations": sentence_annotations,
            "claim_anchors": [
                anchor for anchor in copied.claim_anchors
                if anchor.location is None or anchor.location.model_dump_json() not in allowed_location_keys
            ] + [
                anchor.model_copy(deep=True) for anchor in candidate.claim_anchors
                if anchor.location is not None and anchor.location.model_dump_json() in allowed_location_keys
            ],
            "teaching_examples": list(revised.teaching_examples),
            "misconception_corrections": list(revised.misconception_corrections),
            "project_implications": list(revised.project_implications),
            "limitations": list(revised.limitations),
            "follow_up_questions": list(revised.follow_up_questions),
        }
    )
    from .reader_report_validation import bind_narrative_draft_fingerprints

    return bind_narrative_draft_fingerprints(produced)


def _use_for_role(role: str) -> str:
    return {
        "assertion": "assertion",
        "source_attribution": "source_attribution",
        "scope": "scope",
        "proposal": "planned_action",
        "gap": "gap_notice",
    }.get(role, "assertion")


def _states_finished_result(text: str) -> bool:
    lowered = text.casefold()
    markers = ("已经验证", "已达到", "已完成", "has been verified", "reached 90%")
    return any(marker in lowered for marker in markers)


def _replacement_target(unit_id: str) -> tuple[str, str | None, int] | None:
    if unit_id in {"title", "lead"}:
        return (unit_id, None, 0)
    if unit_id.startswith("paragraph:"):
        anchor, index_text = unit_id[len("paragraph:") :].rsplit(":", 1)
        if not index_text.isdigit():
            return None
        return ("paragraph", anchor, int(index_text))
    return ("paragraph", unit_id, 0)


def _splice_sentences(text: str, edits: list[tuple[int, str]]) -> str:
    spans = split_narrative_sentence_spans(text)
    if len(spans) < 2 and len(edits) == 1 and edits[0][0] == 0:
        if len(spans) == 1:
            start, end = spans[0][1]
            return text[:start] + edits[0][1] + text[end:]
        return edits[0][1]
    updated = text
    for index, sentence in sorted(edits, key=lambda item: item[0], reverse=True):
        if index >= len(spans):
            continue
        start, end = spans[index][1]
        updated = updated[:start] + sentence + updated[end:]
    return updated


def _parse_list_unit_id(unit_id: str) -> tuple[str, int, int] | None:
    pieces = unit_id.rsplit(":", 2)
    if len(pieces) != 3:
        return None
    field, item_text, sentence_text = pieces
    if (
        field not in _LIST_FIELD_NAMES
        or not item_text.isdigit()
        or not sentence_text.isdigit()
    ):
        return None
    return field, int(item_text), int(sentence_text)


def _surviving_list_index_map(
    units: tuple[NarrativeUnit, ...],
) -> dict[tuple[str, int, int], tuple[int, int]]:
    grouped: dict[str, dict[int, list[int]]] = {}
    for unit in units:
        parsed = _parse_list_unit_id(unit.unit_id)
        if parsed is None:
            continue
        field, item_index, sentence_index = parsed
        grouped.setdefault(field, {}).setdefault(item_index, []).append(sentence_index)
    mapping: dict[tuple[str, int, int], tuple[int, int]] = {}
    for field, items in grouped.items():
        for new_item, old_item in enumerate(sorted(items)):
            for new_sentence, old_sentence in enumerate(sorted(items[old_item])):
                mapping[(field, old_item, old_sentence)] = (new_item, new_sentence)
    return mapping


def _rebuilt_list_texts(
    field: str,
    units: tuple[NarrativeUnit, ...],
) -> tuple[str, ...]:
    grouped: dict[int, list[tuple[int, str]]] = {}
    for unit in units:
        parsed = _parse_list_unit_id(unit.unit_id)
        if parsed is None or parsed[0] != field:
            continue
        _field, item_index, sentence_index = parsed
        grouped.setdefault(item_index, []).append((sentence_index, unit.text))
    texts: list[str] = []
    for item_index in sorted(grouped):
        sentences = [text for _index, text in sorted(grouped[item_index])]
        combined = "".join(sentences).strip()
        if combined:
            texts.append(combined)
    return tuple(texts)


def _draft_with_units(
    current: NarrativeSectionDraftV2,
    units: tuple[NarrativeUnit, ...],
    replaced_ids: frozenset[str],
    deleted_ids: frozenset[str] = frozenset(),
) -> NarrativeSectionDraftV2:
    title = current.title
    lead = current.lead
    paragraph_edits: dict[str, list[tuple[int, str]]] = {}
    replaced_fields: set[str] = set()
    binding_edits: dict[
        tuple[str, str | None, int] | tuple[str, str, int, int],
        tuple[str, tuple[str, ...]],
    ] = {}
    for unit in units:
        if unit.unit_id not in replaced_ids:
            continue
        parsed = _parse_list_unit_id(unit.unit_id)
        if parsed is not None:
            field, item_index, sentence_index = parsed
            replaced_fields.add(field)
            binding_edits[("list", field, item_index, sentence_index)] = (
                unit.text,
                tuple(unit.support_ids),
            )
            continue
        target = _replacement_target(unit.unit_id)
        if target is None:
            continue
        field, anchor, sentence_index = target
        binding_edits[target] = (unit.text, tuple(unit.support_ids))
        if field == "title":
            title = unit.text
            continue
        if field == "lead":
            lead = unit.text
            continue
        if anchor is None:
            continue
        paragraph_edits.setdefault(anchor, []).append((sentence_index, unit.text))
    paragraphs = tuple(
        paragraph.model_copy(
            update={"text": _splice_sentences(paragraph.text, paragraph_edits[paragraph.anchor])}
        )
        if paragraph.anchor in paragraph_edits
        else paragraph
        for paragraph in current.paragraphs
    )
    deleted_fields = {
        parsed[0]
        for unit_id in deleted_ids
        if (parsed := _parse_list_unit_id(unit_id)) is not None
    }
    index_map = _surviving_list_index_map(units) if deleted_fields else {}
    bindings = []
    for binding in current.bindings:
        field = _field_name(binding.location.field)
        item_index = getattr(binding.location, "item_index", None)
        sentence_index = int(getattr(binding.location, "sentence_index", 0) or 0)
        if field in deleted_fields:
            mapped = index_map.get((field, item_index, sentence_index))
            if mapped is None:
                continue
            new_item, new_sentence = mapped
            if new_item != item_index or new_sentence != sentence_index:
                binding = binding.model_copy(
                    update={
                        "location": binding.location.model_copy(
                            update={
                                "item_index": new_item,
                                "sentence_index": new_sentence,
                            }
                        )
                    }
                )
                sentence_index = new_sentence
                item_index = new_item
        if field in _LIST_FIELD_NAMES:
            key = ("list", field, item_index, sentence_index)
        else:
            key = (
                field,
                getattr(binding.location, "paragraph_anchor", None),
                sentence_index,
            )
        if key not in binding_edits:
            bindings.append(binding)
            continue
        text, support_ids = binding_edits[key]
        bindings.append(
            binding.model_copy(
                update={
                    "sentence_hash": _sentence_hash(text),
                    "support_ids": support_ids,
                }
            )
        )
    update: dict[str, object] = {
        "title": title,
        "lead": lead,
        "paragraphs": paragraphs,
        "bindings": tuple(bindings),
    }
    for field, attr in _LIST_FIELD_ATTRS:
        if field in deleted_fields or field in replaced_fields:
            update[attr] = _rebuilt_list_texts(field, units)
    if "units" in current.__class__.model_fields:
        update["units"] = units
    return current.model_copy(update=update)
