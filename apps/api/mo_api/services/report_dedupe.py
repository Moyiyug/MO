"""Deterministic cross-chapter de-duplication of near-identical sentences (2026-10-12).

Runs on final drafts before the evidence ledger, so the ledger only sees surviving
sentences. The first occurrence (canonical chapter order, then reading order) is kept;
later near-duplicates are removed from their field. A sentence that is a field's only
content in title/lead/paragraph is never removed (the draft schema needs it); list items
are removed whole. Anchors and annotations follow their sentence text.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence

logger = logging.getLogger(__name__)
_MIN_CHARS = 15
_THRESHOLD = 0.8
_PUNCT = re.compile(r"[\s，。！？；：、,.!?;:（）()\[\]【】“”\"'`《》<>—\-…]+")
_LIST_FIELDS = ("teaching_examples", "misconception_corrections", "project_implications",
                "limitations", "follow_up_questions")


def normalize(text: str) -> str:
    return _PUNCT.sub("", text).lower()


def _grams(text: str) -> set[str]:
    return {text[i:i + 3] for i in range(max(1, len(text) - 2))}


def near_duplicate(a: str, b: str) -> bool:
    na, nb = normalize(a), normalize(b)
    if len(na) < _MIN_CHARS or len(nb) < _MIN_CHARS:
        return False
    if na == nb or (na in nb or nb in na) and min(len(na), len(nb)) / max(len(na), len(nb)) >= 0.7:
        return True
    ga, gb = _grams(na), _grams(nb)
    return len(ga & gb) / len(ga | gb) >= _THRESHOLD


def _remove_from_field(data: dict, text: str, *, whole: bool = False) -> bool:
    if whole:
        paragraphs = data.get("paragraphs", [])
        for index, paragraph in enumerate(paragraphs):
            if paragraph["text"].strip() == text.strip() and len(paragraphs) > 1:
                del paragraphs[index]
                return True
    for field in ("lead", "title"):
        value = data.get(field) or ""
        if text in value and value.strip() != text.strip():
            data[field] = value.replace(text, "", 1).strip()
            return True
    for paragraph in data.get("paragraphs", []):
        value = paragraph["text"]
        if text in value and value.strip() != text.strip():
            paragraph["text"] = value.replace(text, "", 1).strip()
            return True
    for field in _LIST_FIELDS:
        values = data.get(field) or []
        for index, value in enumerate(values):
            if value.strip() == text.strip():
                del values[index]
                return True
            if text in value:
                values[index] = value.replace(text, "", 1).strip()
                return True
    return False


def _rebuild(draft, data):
    """Re-derive annotations/anchors for the edited prose, keyed by sentence text."""
    from .reader_report_validation import bind_narrative_draft_fingerprints, iter_narrative_sentences

    old_text = {a.location.model_dump_json(): a.text for a in draft.sentence_annotations}
    kind_by_text = {a.text: a.kind for a in draft.sentence_annotations}
    anchors_by_text: dict[str, list] = {}
    for anchor in draft.claim_anchors:
        if anchor.location is not None:
            text = old_text.get(anchor.location.model_dump_json())
            if text is not None:
                anchors_by_text.setdefault(text, []).append(anchor)
    data["sentence_annotations"], data["claim_anchors"] = [], []
    bare = type(draft).model_validate(data)
    annotations, anchors = [], []
    for loc, text in iter_narrative_sentences(bare):
        kind = kind_by_text.get(text)
        if kind is None:
            return None
        annotations.append({"location": loc.model_dump(mode="json"), "text": text, "kind": kind})
        for anchor in anchors_by_text.get(text, []):
            anchors.append({**anchor.model_dump(mode="json"), "location": loc.model_dump(mode="json"),
                            "sentence_index": loc.sentence_index,
                            "paragraph_anchor": loc.paragraph_anchor})
    data["sentence_annotations"], data["claim_anchors"] = annotations, anchors[:24]
    return bind_narrative_draft_fingerprints(type(draft).model_validate(data))


def dedupe_drafts(drafts: Mapping, order: Sequence) -> tuple[dict, list[tuple[str, str]]]:
    """Returns (drafts, removed[(section_key, text)])."""
    from .reader_report_validation import iter_narrative_sentences

    kept: list[str] = []
    out = dict(drafts)
    removed: list[tuple[str, str]] = []
    for key in order:
        draft = out.get(key)
        if draft is None:
            continue
        drop = []
        for loc, text in iter_narrative_sentences(draft):
            if loc.field.value == "title":
                continue
            if any(near_duplicate(text, seen) for seen in kept):
                drop.append(text)
            else:
                kept.append(text)
        if not drop:
            continue
        data = draft.model_dump(mode="json")
        actually = [t for t in drop if _remove_from_field(data, t)]
        if not actually:
            continue
        try:
            rebuilt = _rebuild(draft, data)
        except Exception:  # noqa: BLE001 - keep the original section on any doubt
            rebuilt = None
        if rebuilt is None:
            continue
        out[key] = rebuilt
        removed.extend((str(getattr(key, "value", key)), t) for t in actually)
    if removed:
        logger.info("REPORT_DEDUPE removed=%d", len(removed))
    return out, removed


def drop_sentences(drafts: Mapping, targets: Mapping[str, Sequence[str]]) -> tuple[dict, list[tuple[str, str]]]:
    """Remove exact sentences per section (used for critical sentences that stayed unsupported)."""
    out = dict(drafts)
    removed: list[tuple[str, str]] = []
    for key, draft in drafts.items():
        texts = targets.get(str(getattr(key, "value", key))) or []
        if not texts:
            continue
        data = draft.model_dump(mode="json")
        actually = [t for t in texts if _remove_from_field(data, t, whole=True)]
        if not actually:
            continue
        try:
            rebuilt = _rebuild(draft, data)
        except Exception:  # noqa: BLE001
            rebuilt = None
        if rebuilt is not None:
            out[key] = rebuilt
            removed.extend((str(getattr(key, "value", key)), t) for t in actually)
    return out, removed


# ---------------------------------------------------------------- boilerplate clauses
# 2026-10-12: paraphrased boilerplate ("MO 对代码和文档做静态推断，给 X 的「Y」打了 0.7 分
# （满分一分），这一分数未经实测") repeats with different values, so whole-sentence
# near-duplicate checks miss it. Within one chapter we keep the first occurrence of each
# boilerplate clause and drop later ones. A clause that carries a digit is never dropped,
# so no number or fact disappears.

_HEDGE_KEYS = ("未经实测", "未经过实测", "尚未实测", "静态推断", "静态评估", "满分一分", "满分 1 分", "仅供参考")
_CLAUSE_SPLIT = re.compile(r"(?<=[，；,;])")
_QUOTED = re.compile(r"「[^」]*」|“[^”]*”")
_ASCII_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_./+-]*")
_DIGITS = re.compile(r"\d")
_PAREN_HEDGE = re.compile(r"[（(][^（）()]*(?:满分|未经实测|未经过实测|静态推断|静态评估|静态分析)[^（）()]*[）)]")


def _drop_hedge_paren(match: re.Match[str]) -> str:
    """Drop a repeated hedge parenthetical unless it carries a measurement."""
    inner = re.sub(r"满分\s*(?:一|1)\s*分", "", match.group(0))
    return match.group(0) if re.search(r"\d", inner) else ""


def _split_clauses(text: str) -> list[str]:
    """Split after ，；,; that sit outside parentheses/quotes."""
    parts: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char in "（(「“":
            depth += 1
        elif char in "）)」”" and depth:
            depth -= 1
        elif char in "，；,;" and depth == 0:
            parts.append(text[start:index + 1])
            start = index + 1
    if start < len(text):
        parts.append(text[start:])
    return parts


def clause_skeleton(text: str) -> str:
    masked = _QUOTED.sub("Q", text)
    masked = _ASCII_WORD.sub("W", masked)
    masked = _DIGITS.sub("0", masked)
    return normalize(masked)


def _hedge_key(clause: str) -> str | None:
    return next((key for key in _HEDGE_KEYS if key in clause), None)


def _tidy(text: str) -> str:
    text = re.sub(r"^[，；,;\s]+", "", text)
    text = re.sub(r"[，；,;]\s*([。！？.!?])", r"\1", text)
    text = re.sub(r"[，；,;]\s*$", "。", text)
    # dropping the leading subject clause leaves "给 X 的「Y」打了 0.7 分" -> "X 的「Y」得 0.7 分"
    match = re.match(r"^给\s*(.+?)\s*(?:打了\s*)?(\d[\d.]*\s*分.*)$", text)
    if match:
        text = f"{match.group(1)}得 {match.group(2)}"
    return text.strip()


_CONTRAST_LEAD = re.compile(r"^(但|但是|不过|然而|可是|却|而且|并且|所以|因此)")


def collapse_boilerplate(sentences: Sequence[str]) -> list[str]:
    """One chapter's sentences in reading order -> same-length list with repeats collapsed."""
    seen_skeletons: set[str] = set()
    seen_hedges: set[str] = set()
    paren_seen = False
    out: list[str] = []
    for sentence in sentences:
        text = sentence
        if _PAREN_HEDGE.search(text):
            if paren_seen:
                text = _PAREN_HEDGE.sub(_drop_hedge_paren, text)
            paren_seen = True
        clauses = [c for c in _split_clauses(text) if c]
        # questions / rhetorical leads mention a hedge without stating it; they never seed
        seeds = not text.rstrip().endswith(("？", "?"))
        kept: list[str] = []
        dropped_prev = False
        orphaned = False
        for clause in clauses:
            skeleton = clause_skeleton(clause)
            hedge = _hedge_key(clause)
            repeat = (len(skeleton) >= 6 and skeleton in seen_skeletons) or (
                hedge is not None and hedge in seen_hedges
            )
            carries_number = bool(_DIGITS.search(_QUOTED.sub("", clause)))
            if repeat and not carries_number and len(clauses) > 1:
                dropped_prev = True
                continue
            if dropped_prev and kept and _CONTRAST_LEAD.match(clause.lstrip("，,；; ")):
                orphaned = True  # "X 时，[dropped]，但 Y" would read as broken grammar
            dropped_prev = False
            kept.append(clause)
            if not seeds:
                continue
            if len(skeleton) >= 6:
                seen_skeletons.add(skeleton)
            if hedge is not None:
                seen_hedges.add(hedge)
        candidate = _tidy("".join(kept))
        if orphaned or not candidate or sorted(_DIGITS.findall(candidate)) != sorted(_DIGITS.findall(text)):
            candidate = text  # never lose a number; fall back to the (paren-trimmed) text
        out.append(candidate)
    return out
