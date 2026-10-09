"""Deterministic validation for reader-ready report narrative stages."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation

from ..models.enums import ClaimLabel, OutputLanguage, SourceType
from ..models.evidence import EvidenceItem, ReportClaim
from ..models.reader_report import (
    GroundingReview,
    GroundingReviewIssue,
    NarrativeSentenceField,
    NarrativeSentenceKind,
    NarrativeSentenceLocation,
    NarrativeSectionDraft,
    NarrativeSupportRelationship,
    NumericObservationContext,
    PedagogyReview,
    ReaderReportOutline,
    ReviewSeverity,
    SectionEvidencePacket,
)
from ..models.report_support import SupportEntry, SectionEvidencePacketV2
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    CanonicalSectionKey,
    ReportConclusionStatus,
    ReportSnapshot,
)
from ..models.research_artifact import (
    ArtifactType,
    DecisionMemoPayload,
    EvidenceMapPayload,
    ResearchBriefPayload,
    ResearchArtifact,
)
from .artifact_validation import ValidationIssue
from .reader_report_evidence import (
    SectionEvidencePacketBuilder,
    iter_numeric_mentions,
    iter_numeric_tokens,
    split_narrative_sentence_spans,
)


PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD = 1
PEDAGOGY_REPEATED_REGENERATION_THRESHOLD = 2

_TOKEN_RE = re.compile(r"[a-z][a-z0-9_-]*|[\u4e00-\u9fff]+", re.IGNORECASE)
_UUID_RE = re.compile(
    r"(?<![0-9a-f])"
    r"(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
    r"|[0-9a-f]{32})"
    r"(?![0-9a-f])",
    re.IGNORECASE,
)
_INTERNAL_ASSIGNMENT_RE = re.compile(
    r"[\"']?\b(?:task_id|artifact_id|evidence_ids?|claim_id|source_fingerprint|"
    r"model_profile_id|supersedes_id|idempotency_key|schema_version)\b[\"']?"
    r"\s*[:=]\s*[\"']?[A-Za-z0-9_./:-]+",
    re.IGNORECASE,
)
_STOP_TOKENS = {
    "a",
    "an",
    "and",
    "are",
    "be",
    "behave",
    "does",
    "for",
    "how",
    "is",
    "of",
    "scope",
    "should",
    "the",
    "to",
}
_SEMANTIC_FUNCTION_TOKENS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "being",
    "by",
    "can",
    "could",
    "did",
    "do",
    "does",
    "for",
    "from",
    "had",
    "has",
    "have",
    "he",
    "her",
    "hers",
    "him",
    "his",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "its",
    "may",
    "might",
    "must",
    "of",
    "on",
    "or",
    "our",
    "ours",
    "shall",
    "she",
    "should",
    "that",
    "the",
    "their",
    "theirs",
    "them",
    "these",
    "they",
    "this",
    "those",
    "to",
    "was",
    "we",
    "were",
    "what",
    "when",
    "where",
    "which",
    "who",
    "whom",
    "whose",
    "will",
    "with",
    "would",
    "you",
    "your",
    "yours",
}
_SEMANTIC_DISCOURSE_TOKENS = {
    "although",
    "but",
    "finally",
    "first",
    "furthermore",
    "however",
    "likewise",
    "moreover",
    "second",
    "similarly",
    "therefore",
    "though",
    "thus",
    "whereas",
    "while",
}
_SEMANTIC_DISCOURSE_PHRASES = (
    "in other words",
    "for example",
    "for instance",
    "that is",
)
_SEMANTIC_CANONICAL_TOKENS = {
    "achieving": "achieve",
    "achieved": "achieve",
    "achieves": "achieve",
    "caused": "cause",
    "causes": "cause",
    "causing": "cause",
    "collapsed": "collapse",
    "collapses": "collapse",
    "collapsing": "collapse",
    "contradicted": "contradict",
    "contradicting": "contradict",
    "contradicts": "contradict",
    "covered": "cover",
    "covering": "cover",
    "covers": "cover",
    "disproved": "disprove",
    "disproves": "disprove",
    "disproving": "disprove",
    "fallen": "fall",
    "falling": "fall",
    "falls": "fall",
    "fell": "fall",
    "improved": "improve",
    "improves": "improve",
    "improving": "improve",
    "contained": "contain",
    "containing": "contain",
    "contains": "contain",
    "lower": "reduce",
    "lowered": "reduce",
    "lowers": "reduce",
    "less": "reduce",
    "passed": "pass",
    "passes": "pass",
    "passing": "pass",
    "prevented": "prevent",
    "preventing": "prevent",
    "prevents": "prevent",
    "reached": "reach",
    "reaches": "reach",
    "reaching": "reach",
    "reduced": "reduce",
    "reduces": "reduce",
    "reducing": "reduce",
    "reduction": "reduce",
    "rejected": "reject",
    "rejecting": "reject",
    "rejects": "reject",
    "supported": "support",
    "supporting": "support",
    "supports": "support",
    "usage": "use",
    "used": "use",
    "uses": "use",
    "using": "use",
}
_ENGLISH_SEMANTIC_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_PROPER_ENTITY_RE = re.compile(r"\b[A-Z][A-Za-z0-9_-]{2,}\b")
_ENGLISH_CLAUSE_BOUNDARY_RE = re.compile(
    r"[.!?;:]|"
    r",(?=\s*(?:although|and|but|or|though|whereas|while|yet)\b)|"
    r"\b(?:although|but|though|whereas|while|yet)\b",
    re.IGNORECASE,
)
_ENGLISH_COORDINATOR_RE = re.compile(r"\b(?:and|or)\b", re.IGNORECASE)
_ENGLISH_CONTRACTED_NEGATION_RE = re.compile(
    r"\b(?:cannot|[A-Za-z]+n['’]t)\b",
    re.IGNORECASE,
)
_ENGLISH_AUXILIARY_PREDICATES = {
    "am",
    "are",
    "be",
    "been",
    "being",
    "can",
    "cannot",
    "could",
    "did",
    "do",
    "does",
    "had",
    "has",
    "have",
    "is",
    "may",
    "might",
    "must",
    "shall",
    "should",
    "was",
    "were",
    "will",
    "would",
}
_ENGLISH_POLARITY_TOKENS = {
    "neither",
    "never",
    "no",
    "nor",
    "not",
    "without",
}
_ENGLISH_ENTITY_LABEL_KEYWORDS = {
    "dataset",
    "datasets",
    "group",
    "groups",
    "method",
    "methods",
    "model",
    "models",
    "project",
    "projects",
    "variant",
    "variants",
}
_CJK_CLAUSE_BOUNDARY_RE = re.compile(
    r"[。！？；：]|并且|但是|同时|然而|不过|并(?!非|不)|但|而|或|却"
)
_CJK_POLARITY_RE = re.compile(
    r"并非|并不|从未|未曾|没有|不能|无法|不是|不|未|无|非(?!常)"
)
_CJK_REVIEWED_PREDICATE_RE = re.compile(
    r"支持|反驳|提高|降低|优于|公开|列出|指出|要求|确认|提供|说明|影响|"
    r"包含|达到|测得|加速|稳定|改善|减少|导致|阻止|通过|验证|评估"
)
_CJK_COMMA_RE = re.compile("，")
_NUMBER_WORD_VALUES = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_NUMBER_WORD_SCALES = {
    "hundred": 100,
    "thousand": 1_000,
    "million": 1_000_000,
    "billion": 1_000_000_000,
}
_NUMBER_WORD_TOKENS = (
    set(_NUMBER_WORD_VALUES)
    | set(_NUMBER_WORD_SCALES)
    | {"and"}
)
_SEMANTIC_UNIT_RE = re.compile(
    r"\s*(%|毫秒|秒|分钟|小时|个核心模块|(?:ms|milliseconds?|seconds?|s|minutes?|hours?|bytes?|kb|mb|gb|"
    r"core modules?|samples?|items?|runs?|tests?|cases?|rows?|x)\b)",
    re.IGNORECASE,
)
_CJK_CONNECTORS = (
    "换句话说",
    "也就是说",
    "例如",
    "因此",
    "然而",
    "同时",
    "首先",
    "其次",
    "总之",
)


def _tokens(value: str) -> set[str]:
    return {
        token.lower()
        for token in _TOKEN_RE.findall(value)
        if token.lower() not in _STOP_TOKENS
    }


def _number_word_mentions(value: str) -> list[tuple[str, tuple[int, int]]]:
    words = list(re.finditer(r"\b[A-Za-z]+\b", value))
    result: list[tuple[str, tuple[int, int]]] = []
    index = 0
    while index < len(words):
        token = words[index].group(0).casefold()
        starts_number = token in _NUMBER_WORD_VALUES
        starts_scaled_article = (
            token == "a"
            and index + 1 < len(words)
            and words[index + 1].group(0).casefold()
            in _NUMBER_WORD_SCALES
        )
        if not starts_number and not starts_scaled_article:
            index += 1
            continue

        total = 0
        current = 0
        cursor = index
        last_numeric = index
        while cursor < len(words):
            word = words[cursor].group(0).casefold()
            if word == "and":
                if cursor == index:
                    break
                cursor += 1
                continue
            if word == "a":
                if (
                    cursor + 1 >= len(words)
                    or words[cursor + 1].group(0).casefold()
                    not in _NUMBER_WORD_SCALES
                ):
                    break
                current += 1
            elif word in _NUMBER_WORD_VALUES:
                current += _NUMBER_WORD_VALUES[word]
            elif word == "hundred":
                current = max(current, 1) * 100
            elif word in {"thousand", "million", "billion"}:
                total += max(current, 1) * _NUMBER_WORD_SCALES[word]
                current = 0
            else:
                break
            last_numeric = cursor
            cursor += 1

        result.append(
            (
                str(total + current),
                (words[index].start(), words[last_numeric].end()),
            )
        )
        index = max(cursor, index + 1)
    return result


def _canonical_digit_number(value: str) -> str:
    normalized = value.casefold().replace(",", "").lstrip("+")
    if normalized.startswith("v"):
        return normalized
    try:
        number = Decimal(normalized)
    except InvalidOperation:
        return normalized
    if number == 0:
        return "0"
    return format(number.normalize(), "f")


def _semantic_numeric_mentions(
    value: str,
) -> list[tuple[str, tuple[int, int]]]:
    digits = [
        (_canonical_digit_number(number), span)
        for number, span in iter_numeric_tokens(value)
    ]
    return sorted([*digits, *_number_word_mentions(value)], key=lambda item: item[1])


def _canonical_semantic_unit(value: str) -> str:
    unit = value.casefold()
    aliases = {
        "毫秒": "ms", "秒": "s", "分钟": "minute", "小时": "hour",
        "个核心模块": "core module", "core modules": "core module",
        "millisecond": "ms",
        "milliseconds": "ms",
        "second": "s",
        "seconds": "s",
        "minute": "minute",
        "minutes": "minute",
        "hour": "hour",
        "hours": "hour",
        "byte": "byte",
        "bytes": "byte",
        "sample": "sample",
        "samples": "sample",
        "item": "item",
        "items": "item",
        "run": "run",
        "runs": "run",
        "test": "test",
        "tests": "test",
        "case": "case",
        "cases": "case",
        "row": "row",
        "rows": "row",
    }
    return aliases.get(unit, unit)


def _semantic_numeric_inventory(
    value: str,
) -> tuple[set[str], set[tuple[str, str]]]:
    values: set[str] = set()
    quantities: set[tuple[str, str]] = set()
    for number, (_, end) in _semantic_numeric_mentions(value):
        values.add(number)
        unit_match = _SEMANTIC_UNIT_RE.match(value, end)
        if unit_match is not None:
            quantities.add(
                (number, _canonical_semantic_unit(unit_match.group(1)))
            )
        if number.startswith("v"):
            quantities.add((number, "version"))
    return values, quantities


def _semantic_clause_spans(
    value: str,
    boundary_re: re.Pattern[str],
) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    start = 0
    for boundary in boundary_re.finditer(value):
        if start < boundary.start():
            result.append((start, boundary.start()))
        start = boundary.end()
    if start < len(value):
        result.append((start, len(value)))
    return result


def _english_entity_label_indexes(
    value: str,
    word_matches: Sequence[re.Match[str]],
) -> set[int]:
    candidates: list[tuple[int, str, bool]] = []
    for index, match in enumerate(word_matches):
        raw_token = match.group(0)
        if index == 0 or len(raw_token) != 1 or not raw_token.isalpha():
            continue
        previous = word_matches[index - 1]
        previous_token = previous.group(0).casefold()
        if (
            not value[previous.end() : match.start()].isspace()
            or previous_token in _SEMANTIC_FUNCTION_TOKENS
            or previous_token in _SEMANTIC_DISCOURSE_TOKENS
            or previous_token in _NUMBER_WORD_TOKENS
            or len(previous_token) < 2
        ):
            continue
        candidates.append(
            (index, previous_token, raw_token.isupper())
        )
    prefix_counts = Counter(prefix for _, prefix, _ in candidates)
    return {
        index
        for index, prefix, is_upper in candidates
        if (
            is_upper
            or prefix in _ENGLISH_ENTITY_LABEL_KEYWORDS
            or prefix_counts[prefix] > 1
        )
    }


def _english_fragment_has_complete_semantic_span(value: str) -> bool:
    word_matches = list(_ENGLISH_SEMANTIC_RE.finditer(value))
    label_indexes = _english_entity_label_indexes(value, word_matches)
    substantive_tokens = [
        match.group(0).casefold()
        for index, match in enumerate(word_matches)
        if (
            index in label_indexes
            or (
                match.group(0).casefold()
                not in _SEMANTIC_FUNCTION_TOKENS
                and match.group(0).casefold()
                not in _SEMANTIC_DISCOURSE_TOKENS
                and match.group(0).casefold()
                not in _NUMBER_WORD_TOKENS
                and len(match.group(0)) >= 2
            )
        )
    ]
    if len(substantive_tokens) >= 3:
        return True
    predicate_tokens = {
        *_SEMANTIC_CANONICAL_TOKENS,
        *_SEMANTIC_CANONICAL_TOKENS.values(),
        *_ENGLISH_AUXILIARY_PREDICATES,
    }
    has_reviewed_predicate = (
        _ENGLISH_CONTRACTED_NEGATION_RE.search(value) is not None
        or any(token in predicate_tokens for token in substantive_tokens)
    )
    return len(substantive_tokens) >= 2 and has_reviewed_predicate


def _semantic_english_clause_spans(
    value: str,
) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for start, end in _semantic_clause_spans(
        value,
        _ENGLISH_CLAUSE_BOUNDARY_RE,
    ):
        clause_start = start
        for coordinator in _ENGLISH_COORDINATOR_RE.finditer(
            value,
            start,
            end,
        ):
            if not (
                _english_fragment_has_complete_semantic_span(
                    value[clause_start : coordinator.start()]
                )
                and _english_fragment_has_complete_semantic_span(
                    value[coordinator.end() : end]
                )
            ):
                continue
            if clause_start < coordinator.start():
                result.append((clause_start, coordinator.start()))
            clause_start = coordinator.end()
        if clause_start < end:
            result.append((clause_start, end))
    return result


def _span_overlaps(
    span: tuple[int, int],
    candidates: Sequence[tuple[int, int]],
) -> bool:
    return any(
        start < span[1] and span[0] < end
        for start, end in candidates
    )


def _semantic_english_clause_sequences(
    value: str,
) -> tuple[tuple[tuple[str, tuple[str, ...]], ...], ...]:
    result: list[tuple[tuple[str, tuple[str, ...]], ...]] = []
    for start, end in _semantic_english_clause_spans(value):
        clause = value[start:end]
        contraction_matches = list(
            _ENGLISH_CONTRACTED_NEGATION_RE.finditer(clause)
        )
        contraction_spans = [
            match.span() for match in contraction_matches
        ]
        polarity_events = [
            (match.start(), "not")
            for match in contraction_matches
        ]
        polarity_events.extend(
            (match.start(), match.group(0).casefold())
            for match in re.finditer(r"\b[A-Za-z]+\b", clause)
            if match.group(0).casefold() in _ENGLISH_POLARITY_TOKENS
            and not _span_overlaps(match.span(), contraction_spans)
        )
        polarity = tuple(
            marker
            for _, marker in sorted(
                polarity_events,
                key=lambda item: item[0],
            )
        )
        numeric_mentions = _semantic_numeric_mentions(clause)
        numeric_spans = [span for _, span in numeric_mentions]
        ignored_spans = [
            match.span()
            for phrase in _SEMANTIC_DISCOURSE_PHRASES
            for match in re.finditer(
                rf"\b{re.escape(phrase)}\b",
                clause,
                flags=re.IGNORECASE,
            )
        ]
        ordered: list[tuple[int, str]] = [
            (span[0], f"number:{number}")
            for number, span in numeric_mentions
        ]
        ordered.extend(
            (match.start(), "not")
            for match in contraction_matches
        )
        word_matches = list(_ENGLISH_SEMANTIC_RE.finditer(clause))
        entity_label_indexes = _english_entity_label_indexes(
            clause,
            word_matches,
        )
        for index, match in enumerate(word_matches):
            raw_token = match.group(0)
            token = raw_token.casefold()
            if (
                _span_overlaps(match.span(), numeric_spans)
                or _span_overlaps(match.span(), ignored_spans)
                or _span_overlaps(match.span(), contraction_spans)
            ):
                continue
            if index in entity_label_indexes:
                ordered.append((match.start(), f"label:{token}"))
                continue
            if (
                token in _SEMANTIC_FUNCTION_TOKENS
                or token in _SEMANTIC_DISCOURSE_TOKENS
                or token in _NUMBER_WORD_TOKENS
                or len(token) < 2
            ):
                continue
            ordered.append(
                (
                    match.start(),
                    _SEMANTIC_CANONICAL_TOKENS.get(token, token),
                )
            )
        semantic_clause = tuple(
            (token, polarity)
            for _, token in sorted(ordered, key=lambda item: item[0])
        )
        if semantic_clause:
            result.append(semantic_clause)
    return tuple(result)


def _semantic_cjk_clause_sequences(
    value: str,
) -> tuple[tuple[tuple[str, tuple[str, ...]], ...], ...]:
    result: list[tuple[tuple[str, tuple[str, ...]], ...]] = []
    for start, end in _semantic_clause_spans(
        value,
        _CJK_CLAUSE_BOUNDARY_RE,
    ):
        clause = value[start:end]
        polarity = tuple(
            match.group(0)
            for match in _CJK_POLARITY_RE.finditer(clause)
        )
        normalized = clause
        for connector in _CJK_CONNECTORS:
            normalized = normalized.replace(connector, " ")
        semantic_clause: list[tuple[str, tuple[str, ...]]] = []
        for chunk in re.findall(r"[\u4e00-\u9fff]+", normalized):
            if len(chunk) == 1:
                semantic_clause.append((chunk, polarity))
                continue
            semantic_clause.extend(
                (chunk[index : index + 2], polarity)
                for index in range(len(chunk) - 1)
            )
        if semantic_clause:
            result.append(tuple(semantic_clause))
    return tuple(result)


def _cjk_fragment_has_complete_semantic_span(value: str) -> bool:
    return (
        len(re.findall(r"[\u4e00-\u9fff]", value)) >= 4
        and _CJK_REVIEWED_PREDICATE_RE.search(value) is not None
    )


def _semantic_cjk_reader_clause_spans(value: str) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for start, end in _semantic_clause_spans(value, _CJK_CLAUSE_BOUNDARY_RE):
        clause_start = start
        for comma in _CJK_COMMA_RE.finditer(value, start, end):
            if not (
                _cjk_fragment_has_complete_semantic_span(
                    value[clause_start : comma.start()]
                )
                and _cjk_fragment_has_complete_semantic_span(
                    value[comma.end() : end]
                )
            ):
                continue
            if clause_start < comma.start():
                result.append((clause_start, comma.start()))
            clause_start = comma.end()
        if clause_start < end:
            result.append((clause_start, end))
    return result


def _is_ordered_semantic_subsequence(
    reader: Sequence[tuple[str, tuple[str, ...]]],
    source: Sequence[tuple[str, tuple[str, ...]]],
) -> bool:
    if not reader:
        return True
    reader_index = 0
    for source_item in source:
        if source_item != reader[reader_index]:
            continue
        reader_index += 1
        if reader_index == len(reader):
            return True
    return False


def _semantic_clauses_covered(
    reader: Sequence[Sequence[tuple[str, tuple[str, ...]]]],
    source: Sequence[Sequence[tuple[str, tuple[str, ...]]]],
) -> bool:
    source_index = 0
    for reader_clause in reader:
        while source_index < len(source):
            source_clause = source[source_index]
            covered = _is_ordered_semantic_subsequence(
                reader_clause,
                source_clause,
            )
            if covered:
                break
            source_index += 1
        if source_index == len(source):
            return False
        source_index += 1
    return True


def _semantic_unit_covered(sentence: str, source_unit: str) -> bool:
    sentence_numbers, sentence_quantities = _semantic_numeric_inventory(
        sentence
    )
    source_numbers, source_quantities = _semantic_numeric_inventory(
        source_unit
    )
    if (
        not sentence_numbers <= source_numbers
        or not sentence_quantities <= source_quantities
    ):
        return False

    source_english = _semantic_english_clause_sequences(source_unit)
    sentence_english = _semantic_english_clause_sequences(sentence)
    if not _semantic_clauses_covered(
        sentence_english,
        source_english,
    ):
        return False

    sentence_entities = {
        match.group(0).casefold()
        for match in _PROPER_ENTITY_RE.finditer(sentence)
        if match.group(0).casefold()
        not in (
            _SEMANTIC_FUNCTION_TOKENS
            | _SEMANTIC_DISCOURSE_TOKENS
        )
    }
    source_entities = {
        token.casefold()
        for token in _PROPER_ENTITY_RE.findall(source_unit)
    }
    if not sentence_entities <= source_entities:
        return False

    sentence_cjk = _semantic_cjk_clause_sequences(sentence)
    source_cjk = _semantic_cjk_clause_sequences(source_unit)
    if not _semantic_clauses_covered(sentence_cjk, source_cjk):
        return False
    return True


def _semantic_source_covered(
    sentence: str,
    trusted_fragments: Sequence[str],
) -> bool:
    source_units: list[str] = []
    for fragment in trusted_fragments:
        if not isinstance(fragment, str) or not fragment.strip():
            continue
        spans = split_narrative_sentence_spans(fragment)
        if spans:
            source_units.extend(text for text, _ in spans)
        else:
            source_units.append(fragment.strip())
    if any(
        _semantic_unit_covered(sentence, source_unit)
        for source_unit in source_units
    ):
        return True

    contains_cjk = re.search(r"[\u4e00-\u9fff]", sentence) is not None
    clause_spans = (
        _semantic_cjk_reader_clause_spans(sentence)
        if contains_cjk
        else _semantic_clause_spans(sentence, _ENGLISH_CLAUSE_BOUNDARY_RE)
    )
    reader_clauses = [
        sentence[start:end].strip()
        for start, end in clause_spans
        if sentence[start:end].strip()
    ]
    if len(reader_clauses) <= 1:
        return False
    return all(
        any(
            _semantic_unit_covered(reader_clause, source_unit)
            for source_unit in source_units
        )
        for reader_clause in reader_clauses
    )


def _trusted_source_units(trusted_fragments: Sequence[str]) -> list[str]:
    source_units: list[str] = []
    for fragment in trusted_fragments:
        if not isinstance(fragment, str) or not fragment.strip():
            continue
        spans = split_narrative_sentence_spans(fragment)
        if spans:
            source_units.extend(text for text, _ in spans)
        else:
            source_units.append(fragment.strip())
    return source_units


def _contains_cjk(value: str) -> bool:
    return re.search(r"[\u4e00-\u9fff]", value) is not None


def _cjk_bigrams(value: str) -> set[str]:
    characters = "".join(re.findall(r"[\u4e00-\u9fff]", value))
    return {
        characters[index : index + 2]
        for index in range(max(len(characters) - 1, 0))
    }


def _semantic_proper_entities(value: str) -> set[str]:
    return {
        match.group(0).casefold()
        for match in _PROPER_ENTITY_RE.finditer(value)
        if match.group(0).casefold()
        not in (
            _SEMANTIC_FUNCTION_TOKENS
            | _SEMANTIC_DISCOURSE_TOKENS
        )
    }


def _sentence_has_polarity(value: str) -> bool:
    if _CJK_POLARITY_RE.search(value) is not None:
        return True
    if _ENGLISH_CONTRACTED_NEGATION_RE.search(value) is not None:
        return True
    return any(
        token.casefold() in _ENGLISH_POLARITY_TOKENS
        for token in re.findall(r"\b[A-Za-z]+\b", value)
    )


# Completion wording stays a contradiction even when grounding says supported.
# Bare 优于 is included; the measured-result regex only has the longer phrase.
_FINISHED_RESULT_RE = re.compile(
    r"已经验证|已验证|优于基线|优于|已完成实验|已完成|已达到|"
    r"已复现|复现成功|"
    r"has been verified|outperformed the baseline|"
    r"reproduced successfully|reproduction succeeded|reached 90%",
    re.IGNORECASE,
)


def _sentence_adds_finished_result(
    sentence: str,
    trusted_fragments: Sequence[str],
) -> bool:
    source = "\n".join(
        fragment
        for fragment in trusted_fragments
        if isinstance(fragment, str)
    ).casefold()
    return any(
        match.group(0).casefold() not in source
        for match in _FINISHED_RESULT_RE.finditer(sentence)
    )


def _semantic_deterministic_contradiction(
    sentence: str,
    trusted_fragments: Sequence[str],
    *, polarity_sources: Sequence[str] = (),
) -> bool:
    """Numbers, entities, negation, and completion claims are not lexical misses."""

    units = _trusted_source_units(trusted_fragments)
    sentence_numbers, sentence_quantities = _semantic_numeric_inventory(sentence)
    source_numbers: set[str] = set()
    source_quantities: set[tuple[str, str]] = set()
    source_entities: set[str] = set()
    for unit in units:
        numbers, quantities = _semantic_numeric_inventory(unit)
        source_numbers.update(numbers)
        source_quantities.update(quantities)
        source_entities.update(_semantic_proper_entities(unit))
    source_entities.update(entity[:-6] for entity in tuple(source_entities) if entity.endswith("-based"))
    if (
        not sentence_numbers <= source_numbers
        or not sentence_quantities <= source_quantities
    ):
        return True
    if not _semantic_proper_entities(sentence) <= source_entities:
        return True
    source_polarity = len(polarity_sources) == 1 and _sentence_has_polarity(polarity_sources[0])
    # A scoped 'less ideal/suitable' observation can be translated as 不太适合.
    # Other negative clauses still need their own source polarity; no unrelated
    # evidence fragment can supply this exception. Exact grounding is required
    # by the caller before accepting this lexical fallback.
    normalized_polarity = sentence
    if len(polarity_sources) == 1:
        if re.search(r"\bless\s+(?:ideal|suitable)\b", polarity_sources[0], re.I):
            normalized_polarity = normalized_polarity.replace("不太适合", "适合")
        if re.search(r"\b(?:flaky|unstable)\b", polarity_sources[0], re.I):
            normalized_polarity = normalized_polarity.replace("不稳定", "波动")
    bounded_comparative = normalized_polarity != sentence and not _sentence_has_polarity(normalized_polarity)
    if _sentence_has_polarity(sentence) and not (source_polarity or bounded_comparative):
        return True
    return _sentence_adds_finished_result(sentence, trusted_fragments)


def _scope_contradiction(sentence: str, sources: Sequence[str]) -> bool:
    """Approved constraints may retain their own exact negative clauses only."""
    clauses = [clause.strip() for clause in re.split(r"[，,；;。.!！？?\n]", sentence)]
    negatives = [clause for clause in clauses if _sentence_has_polarity(clause)]
    if any(not any(clause in source for source in sources) for clause in negatives):
        return True
    return _semantic_deterministic_contradiction(
        sentence, sources, polarity_sources=["\n".join(sources)] if negatives else ())


def _readable_relation_text(entry, artifacts, task_id):
    """Expand exactly one frozen landscape relation, never unrelated aliases."""
    from .report_context import source_fingerprint

    ref = entry.origin.artifact
    if ref is None or ref.artifact_type != ArtifactType.RESEARCH_LANDSCAPE:
        return None
    artifact = (artifacts or {}).get(ArtifactType.RESEARCH_LANDSCAPE)
    if artifact is None or (artifact.id, artifact.version, artifact.task_id) != (ref.artifact_id, ref.version, task_id):
        return None
    match = re.fullmatch(r"/payload/relationships/(\d+)", entry.origin.pointer)
    if match is None or int(match[1]) >= len(artifact.payload.relationships):
        return None
    relation = artifact.payload.relationships[int(match[1])]
    text = f"{relation.source_id} {relation.relationship} {relation.target_id}"
    if entry.text != text or entry.origin.value_hash != source_fingerprint({"value":text}):
        return None
    names = {}
    for identity in (relation.source_id, relation.target_id):
        matches = [entity.name for entity in artifact.payload.entities if entity.id == identity]
        if len(matches) != 1:
            return None
        names[identity] = matches[0]
    return f"{names[relation.source_id]} {relation.relationship} {names[relation.target_id]}"


def _cross_language_lexical_miss(
    sentence: str,
    trusted_fragments: Sequence[str],
    *, polarity_sources: Sequence[str] = (),
) -> bool:
    """True only when CJK text fails to overlap a non-Chinese source and nothing else conflicts."""

    if not _contains_cjk(sentence):
        return False
    if _semantic_deterministic_contradiction(sentence, trusted_fragments, polarity_sources=polarity_sources):
        return False
    units = _trusted_source_units(trusted_fragments)
    non_chinese = [
        unit for unit in units if unit.strip() and not _contains_cjk(unit)
    ]
    if not non_chinese:
        return False
    sentence_bigrams = _cjk_bigrams(sentence)
    for unit in units:
        if not _contains_cjk(unit):
            continue
        if sentence_bigrams & _cjk_bigrams(unit):
            return False
    # Embedded identifiers in a translated Chinese sentence have no English
    # clause order. Keep their vocabulary exact; the bound review checks the
    # translated predicates, polarity, metric and subject/object relationships.
    english = lambda text: {t.casefold() for t in re.findall(r"[a-z][a-z0-9_-]*", text, re.I)}
    source_tokens = set().union(*(english(unit) for unit in units))
    source_tokens.update(token[:-6] for token in tuple(source_tokens) if token.endswith("-based"))
    return english(sentence) <= source_tokens


def _supported_cross_language_assessment(
    sentence: str,
    *,
    draft_fingerprint: str,
    reviews: Sequence[GroundingReview],
) -> bool:
    sentence_hash = narrative_sentence_hash(sentence)
    matched = [
        assessment
        for review in reviews
        if review.draft_fingerprint == draft_fingerprint
        for assessment in review.binding_assessments
        if assessment.sentence_hash == sentence_hash
    ]
    return bool(matched) and all(
        item.status == "supported" for item in matched
    )


def _valid_decision_identifier(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value == value.strip()
    )


def _valid_decision_references(
    value: object,
    *,
    require_nonempty: bool,
) -> bool:
    return (
        isinstance(value, list)
        and (bool(value) or not require_nonempty)
        and all(_valid_decision_identifier(item) for item in value)
        and len(value) == len(set(value))
    )


def _issue(
    code: str,
    message: str,
    *,
    blocking: bool = True,
    field: str | None = None,
    claim_id: str | None = None,
    evidence_id: str | None = None,
    section_key: CanonicalSectionKey | None = None,
    regeneration_target: CanonicalSectionKey | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        code=code,
        message=message,
        blocking=blocking,
        field=field,
        claim_id=claim_id,
        evidence_id=evidence_id,
        section_key=section_key,
        regeneration_target=regeneration_target,
    )


def _packet_map(
    packets: Mapping[CanonicalSectionKey, SectionEvidencePacket]
    | Sequence[SectionEvidencePacket],
) -> dict[CanonicalSectionKey, SectionEvidencePacket]:
    if isinstance(packets, Mapping):
        return dict(packets)
    return {packet.section_key: packet for packet in packets}


def _draft_map(
    drafts: Sequence[NarrativeSectionDraft],
) -> dict[CanonicalSectionKey, NarrativeSectionDraft]:
    return {draft.section_key: draft for draft in drafts}


def _draft_text_fields(
    draft: NarrativeSectionDraft,
) -> list[tuple[str, str]]:
    fields = [
        ("title", draft.title),
        ("lead", draft.lead),
        *(
            (f"paragraphs.{paragraph.anchor}", paragraph.text)
            for paragraph in draft.paragraphs
        ),
        *(
            (f"teaching_examples.{index}", value)
            for index, value in enumerate(draft.teaching_examples)
        ),
        *(
            (f"misconception_corrections.{index}", value)
            for index, value in enumerate(draft.misconception_corrections)
        ),
        *(
            (f"project_implications.{index}", value)
            for index, value in enumerate(draft.project_implications)
        ),
        *(
            (f"limitations.{index}", value)
            for index, value in enumerate(draft.limitations)
        ),
        *(
            (f"follow_up_questions.{index}", value)
            for index, value in enumerate(draft.follow_up_questions)
        ),
    ]
    return [(field, value) for field, value in fields if value]


def split_narrative_sentences(value: str) -> list[str]:
    """Split prose without breaking decimals, versions, or abbreviations."""

    return [
        sentence
        for sentence, _ in split_narrative_sentence_spans(value)
    ]


def _sentences(value: str) -> list[str]:
    return split_narrative_sentences(value)


def iter_narrative_sentences(
    draft: NarrativeSectionDraft,
) -> list[tuple[NarrativeSentenceLocation, str]]:
    fields: list[tuple[NarrativeSentenceField, str | None, int | None, str]] = [
        (NarrativeSentenceField.TITLE, None, None, draft.title),
        (NarrativeSentenceField.LEAD, None, None, draft.lead),
        *[
            (NarrativeSentenceField.PARAGRAPH, item.anchor, None, item.text)
            for item in draft.paragraphs
        ],
        *[
            (NarrativeSentenceField.TEACHING_EXAMPLE, None, index, value)
            for index, value in enumerate(draft.teaching_examples)
        ],
        *[
            (
                NarrativeSentenceField.MISCONCEPTION_CORRECTION,
                None,
                index,
                value,
            )
            for index, value in enumerate(draft.misconception_corrections)
        ],
        *[
            (NarrativeSentenceField.PROJECT_IMPLICATION, None, index, value)
            for index, value in enumerate(draft.project_implications)
        ],
        *[
            (NarrativeSentenceField.LIMITATION, None, index, value)
            for index, value in enumerate(draft.limitations)
        ],
        *[
            (NarrativeSentenceField.FOLLOW_UP_QUESTION, None, index, value)
            for index, value in enumerate(draft.follow_up_questions)
        ],
    ]
    result: list[tuple[NarrativeSentenceLocation, str]] = []
    for field, paragraph_anchor, item_index, value in fields:
        for sentence_index, text in enumerate(split_narrative_sentences(value)):
            result.append(
                (
                    NarrativeSentenceLocation(
                        field=field,
                        paragraph_anchor=paragraph_anchor,
                        item_index=item_index,
                        sentence_index=sentence_index,
                    ),
                    text,
                )
            )
    return result


def narrative_sentence_hash(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def narrative_section_fingerprint(draft: NarrativeSectionDraft) -> str:
    anchors = []
    for anchor in draft.claim_anchors:
        data = anchor.model_dump(mode="json")
        data.pop("sentence_content_hash", None)
        data.pop("section_draft_fingerprint", None)
        anchors.append(data)
    payload = {
        "section_key": draft.section_key,
        "title": draft.title,
        "lead": draft.lead,
        "paragraphs": [
            paragraph.model_dump(mode="json") for paragraph in draft.paragraphs
        ],
        "teaching_examples": draft.teaching_examples,
        "misconception_corrections": draft.misconception_corrections,
        "project_implications": draft.project_implications,
        "limitations": draft.limitations,
        "follow_up_questions": draft.follow_up_questions,
        "sentence_annotations": [
            annotation.model_dump(mode="json")
            for annotation in draft.sentence_annotations
        ],
        "claim_anchors": anchors,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def narrative_report_fingerprint(
    drafts: Sequence[NarrativeSectionDraft],
) -> str:
    payload = [
        {
            "section_key": draft.section_key,
            "section_fingerprint": narrative_section_fingerprint(draft),
        }
        for draft in drafts
    ]
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def is_structural_heading(annotation) -> bool:
    """Title and teaching-example headings do not need an evidence anchor."""
    return (
        annotation.kind is NarrativeSentenceKind.TEACHING
        and annotation.location.field
        in {
            NarrativeSentenceField.TITLE,
            NarrativeSentenceField.TEACHING_EXAMPLE,
        }
    )


def bind_narrative_draft_fingerprints(
    draft: NarrativeSectionDraft,
) -> NarrativeSectionDraft:
    """Server-bind model anchors to exact typed sentences and section content."""

    expected = [
        (location.model_dump_json(), text)
        for location, text in iter_narrative_sentences(draft)
    ]
    actual = [
        (annotation.location.model_dump_json(), annotation.text)
        for annotation in draft.sentence_annotations
    ]
    if actual != expected:
        raise ValueError("narrative sentence annotations do not match draft prose")
    sentence_by_location = dict(actual)
    heading_locations = {
        annotation.location.model_dump_json()
        for annotation in draft.sentence_annotations
        if is_structural_heading(annotation)
    }
    anchored_locations = {
        anchor.location.model_dump_json()
        for anchor in draft.claim_anchors
        if anchor.location is not None
    }
    if any(
        location not in anchored_locations and location not in heading_locations
        for location, _ in expected
    ):
        raise ValueError("every narrative sentence requires an evidence anchor")
    bound = draft.model_copy(deep=True)
    for anchor in bound.claim_anchors:
        if anchor.location is None:
            raise ValueError("narrative claim anchor lacks a typed location")
        location = anchor.location.model_dump_json()
        sentence = sentence_by_location.get(location)
        if sentence is None:
            raise ValueError("narrative claim anchor location is absent")
        anchor.sentence_content_hash = narrative_sentence_hash(sentence)
    section_fingerprint = narrative_section_fingerprint(bound)
    for anchor in bound.claim_anchors:
        anchor.section_draft_fingerprint = section_fingerprint
    return bound


def canonical_grounding_issue_fingerprint(
    item: GroundingReviewIssue,
    *,
    draft_fingerprint: str,
) -> str:
    payload = {
        "draft_fingerprint": draft_fingerprint,
        "issue_code": item.issue_code,
        "severity": item.severity.value,
        "section_key": item.section_key,
        "paragraph_anchor": item.paragraph_anchor,
        "claim_id": item.claim_id,
        "revision_instruction": item.revision_instruction,
        "message": item.message,
        "evidence_ids": sorted(item.evidence_ids),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def _normalized_phrase(value: str) -> str:
    return " ".join(token.casefold() for token in _TOKEN_RE.findall(value))


def _binding_identity(
    *,
    location: NarrativeSentenceLocation,
    sentence_hash: str,
    claim_id: str,
    evidence_ids: Sequence[str],
    relationship: str,
) -> tuple[str, str, str, tuple[str, ...], str]:
    return (
        location.model_dump_json(),
        sentence_hash,
        claim_id,
        tuple(sorted(evidence_ids)),
        relationship,
    )


def narrative_anchor_binding_identities(
    drafts: Sequence[NarrativeSectionDraft],
) -> list[tuple[str, str, str, tuple[str, ...], str]]:
    """Return server-derived identities for every exact narrative anchor."""

    result: list[tuple[str, str, str, tuple[str, ...], str]] = []
    for draft in drafts:
        annotations = {
            item.location.model_dump_json(): item
            for item in draft.sentence_annotations
        }
        for anchor in draft.claim_anchors:
            if anchor.location is None:
                continue
            annotation = annotations.get(anchor.location.model_dump_json())
            if annotation is None:
                continue
            result.append(
                _binding_identity(
                    location=anchor.location,
                    sentence_hash=narrative_sentence_hash(annotation.text),
                    claim_id=anchor.claim_id,
                    evidence_ids=anchor.evidence_ids,
                    relationship=anchor.relationship.value,
                )
            )
    return result


def _claim_index(
    artifacts: Mapping[ArtifactType, ResearchArtifact],
) -> dict[str, ReportClaim]:
    claims = [
        claim
        for artifact in artifacts.values()
        for claim in artifact.claims
    ]
    counts = Counter(claim.id for claim in claims)
    return {
        claim.id: claim
        for claim in claims
        if counts[claim.id] == 1
    }


def _anchor_signature(section_key: str, anchor) -> tuple:
    return (
        section_key,
        (
            anchor.location.model_dump_json()
            if anchor.location is not None
            else None
        ),
        anchor.claim_id,
        tuple(sorted(anchor.evidence_ids)),
        anchor.label.value,
        anchor.relationship.value,
        anchor.requires_user_review,
    )


_SUPPORT_MEASURED_RE = re.compile(
    r"已经验证|已验证|优于基线|已完成实验|has been verified|outperformed the baseline|"
    r"已复现|复现成功|reproduced successfully|reproduction succeeded",
    re.IGNORECASE,
)


def _pending_support_anchor_ok(anchor, annotation, support_by_id: Mapping[str, SupportEntry]) -> bool:
    """Proposal, gap, and scope rows are not ReportClaims and are not measured facts."""
    if annotation is None or anchor.label is not ClaimLabel.PENDING:
        return False
    if _SUPPORT_MEASURED_RE.search(annotation.text):
        return False
    entry = support_by_id.get(anchor.claim_id)
    if entry is None:
        return False
    evidence_ids = [ref.evidence_id for ref in entry.evidence_refs]
    if set(anchor.evidence_ids) != set(evidence_ids):
        return False
    if anchor.requires_user_review is not bool(entry.requires_user_review):
        return False
    pending_gap = entry.kind == "gap" or (
        entry.kind == "claim"
        and (entry.label is None or entry.label.value == "pending")
        and "gap_notice" in entry.allowed_uses
        and "assertion" not in entry.allowed_uses
    )
    if pending_gap:
        return anchor.relationship is NarrativeSupportRelationship.GAP
    if (
        entry.kind == "proposal"
        and "planned_action" in entry.allowed_uses
        and "assertion" not in entry.allowed_uses
    ):
        return anchor.relationship is NarrativeSupportRelationship.SUPPORT
    if entry.kind == "constraint" and tuple(entry.allowed_uses) == ("scope",):
        return anchor.relationship is NarrativeSupportRelationship.SUPPORT
    return False


def _packet_anchor_entry(anchor, packet, evidence_by_id, task_id):
    """Resolve canonical or unique legacy identity inside the frozen chapter."""
    from .report_support_policy import _unique_support_id, SupportUseError, project_anchor_catalog
    from .report_support_catalog import _evidence_ref

    if packet is None or packet.task_id != task_id:
        return None
    try:
        support_id = _unique_support_id(packet.selected_support_entries, anchor.claim_id)
    except SupportUseError:
        return None
    entry = next(e for e in packet.selected_support_entries if e.support_id == support_id)
    row = next(r for r in project_anchor_catalog(packet) if r['claim_id'] == support_id)
    if (anchor.label.value != row['label'] or anchor.relationship.value != row['relationship']
            or anchor.requires_user_review != row['requires_user_review']
            or set(anchor.evidence_ids) != set(row['evidence_ids'])):
        return None
    projected = {e.id:e for e in packet.evidence}
    for ref in entry.evidence_refs:
        source = evidence_by_id.get(ref.evidence_id)
        if (source is None or source.task_id != task_id
                or projected.get(source.id) != source or _evidence_ref(source) != ref):
            return None
    return entry


def _exact_sentence_supported(draft, location, reviews, fingerprint):
    anchors = [a for a in draft.claim_anchors if a.location == location]
    expected = Counter(_binding_identity(location=a.location, sentence_hash=a.sentence_content_hash,
        claim_id=a.claim_id, evidence_ids=a.evidence_ids, relationship=a.relationship.value) for a in anchors)
    if not expected:
        return False
    for review in reversed(reviews):
        if review.draft_fingerprint != fingerprint:
            continue
        assessments = [a for a in review.binding_assessments
            if a.section_key == draft.section_key and a.location == location]
        identities = Counter(_binding_identity(location=a.location, sentence_hash=a.sentence_hash,
            claim_id=a.claim_id, evidence_ids=a.evidence_ids, relationship=a.relationship.value) for a in assessments)
        if identities == expected:
            return all(a.status == 'supported' for a in assessments)
    return False


def _v2_numeric_sentence_covered(text, *, draft, location, packet, evidence_by_id, task_id, supported):
    """V2 quantities belong to exact bound support, including plan constraints.

    The shared numeric grammar enforces value/unit equality. A current, exact
    grounding assessment is also required for translated metrics and evaluated
    scores; merely finding the same number elsewhere in the chapter never passes.
    """
    if not supported:
        return False
    anchors = [a for a in draft.claim_anchors if a.location == location]
    if not anchors:
        return False
    fragments = []
    for anchor in anchors:
        entry = _packet_anchor_entry(anchor, packet, evidence_by_id, task_id)
        if entry is None:
            return False
        fragments.append(entry.text)
        fragments.extend(evidence_by_id[ref.evidence_id].quote_or_summary for ref in entry.evidence_refs)
    numbers, quantities = _semantic_numeric_inventory(text)
    source_numbers, source_quantities = set(), set()
    for fragment in fragments:
        values, units = _semantic_numeric_inventory(fragment)
        source_numbers.update(values)
        source_quantities.update(units)
    return bool(numbers) and numbers <= source_numbers and quantities <= source_quantities


class ReaderReportValidator:
    def semantic_revision_locations(
        self,
        *,
        drafts: Sequence[NarrativeSectionDraft],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        evidence_items: Sequence[EvidenceItem],
    ) -> dict[CanonicalSectionKey, set[str]]:
        """Return exact factual sentence locations that fail source coverage."""

        task_ids = {artifact.task_id for artifact in artifacts.values()}
        _, invalid_signatures = self._validate_semantic_source_coverage(
            stage_name="drafts",
            drafts=drafts,
            claims=_claim_index(artifacts),
            evidence_by_id={item.id: item for item in evidence_items},
            task_id=next(iter(task_ids), None),
        )
        result: dict[CanonicalSectionKey, set[str]] = {}
        for section_key, location_key, *_ in invalid_signatures:
            if location_key is None:
                continue
            result.setdefault(section_key, set()).add(location_key)
        return result

    def validate(
        self,
        *,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket]
        | Sequence[SectionEvidencePacket],
        drafts: Sequence[NarrativeSectionDraft],
        reviews: Sequence[GroundingReview | PedagogyReview],
        edited_drafts: Sequence[NarrativeSectionDraft],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        evidence_items: Sequence[EvidenceItem],
        output_language: OutputLanguage,
        editor_drafts: Sequence[NarrativeSectionDraft] | None = None,
        snapshot: ReportSnapshot | None = None,
        pre_grounding_draft_fingerprint: str | None = None,
        support_entries: Sequence[SupportEntry] | None = None,
        support_packets: Mapping[CanonicalSectionKey, SectionEvidencePacketV2] | None = None,
    ) -> list[ValidationIssue]:
        language = OutputLanguage(output_language)
        packet_by_section = _packet_map(packets)
        claims = _claim_index(artifacts)
        evidence_by_id = {item.id: item for item in evidence_items}
        task_ids = {artifact.task_id for artifact in artifacts.values()}
        task_id = next(iter(task_ids), None)

        issues: list[ValidationIssue] = []
        grounding_reviews = [
            review for review in reviews if isinstance(review, GroundingReview)
        ]
        issues.extend(
            self._validate_packet_integrity(
                outline=outline,
                packets=packets,
                artifacts=artifacts,
                evidence_items=evidence_items,
                task_id=task_id,
            )
        )
        issues.extend(
            self._validate_research_object(outline, packet_by_section)
        )
        issues.extend(
            self._validate_narrative_completeness(drafts, edited_drafts)
        )
        invalid_anchor_signatures: set[tuple] = set()
        for stage_name, stage_drafts in (
            ("drafts", drafts),
            ("edited_drafts", edited_drafts),
        ):
            issues.extend(
                self._validate_sentence_contract(
                    stage_name=stage_name,
                    drafts=stage_drafts,
                )
            )
            stage_issues, stage_invalid = self._validate_claim_anchors(
                stage_name=stage_name,
                drafts=stage_drafts,
                packets=packet_by_section,
                claims=claims,
                evidence_by_id=evidence_by_id,
                task_id=task_id,
                artifact_task_ids=task_ids,
                support_entries=support_entries or (),
                support_packets=support_packets,
            )
            issues.extend(stage_issues)
            invalid_anchor_signatures.update(stage_invalid)
            semantic_issues, semantic_invalid = (
                self._validate_semantic_source_coverage(
                    stage_name=stage_name,
                    drafts=stage_drafts,
                    claims=claims,
                    evidence_by_id=evidence_by_id,
                    task_id=task_id,
                    reviews=grounding_reviews,
                    support_packets=support_packets,
                    artifacts=artifacts,
                )
            )
            issues.extend(semantic_issues)
            invalid_anchor_signatures.update(semantic_invalid)
        issues.extend(
            self._validate_editor_integrity(
                drafts,
                editor_drafts or edited_drafts,
                invalid_anchor_signatures,
            )
        )
        issues.extend(
            self._validate_report_owned_prose(
                edited_drafts,
                packet_by_section,
                evidence_by_id,
                task_id=task_id,
                output_language=language,
                support_packets=support_packets,
                reviews=grounding_reviews,
            )
        )
        issues.extend(
            self._validate_grounding_reviews(
                grounding_reviews,
                drafts=drafts,
                edited_drafts=edited_drafts,
                pre_grounding_draft_fingerprint=(
                    pre_grounding_draft_fingerprint
                ),
            )
        )
        for review in reviews:
            if isinstance(review, PedagogyReview):
                issues.extend(self.validate_pedagogy(review, edited_drafts))

        if (
            outline.language != language.value
            or (
                snapshot is not None
                and snapshot.output_language != language
            )
        ):
            issues.append(
                _issue(
                    "REPORT_LANGUAGE_MISMATCH",
                    "Outline or snapshot language does not match the requested output language.",
                    field="output_language",
                )
            )

        conclusion_anchor_invalid = any(
            signature[0] == "conclusion"
            for signature in invalid_anchor_signatures
        )
        if not conclusion_anchor_invalid:
            derived_status = self.derive_conclusion_status(
                edited_drafts=edited_drafts,
                artifacts=artifacts,
                evidence_items=evidence_items,
            )
            declared_statuses = {outline.expected_conclusion_status}
            if snapshot is not None and snapshot.conclusion_status is not None:
                declared_statuses.add(snapshot.conclusion_status)
            if declared_statuses != {derived_status}:
                issues.append(
                    _issue(
                        "CONCLUSION_STATUS_MISMATCH",
                        "The declared conclusion status does not match the evidence-controlled status.",
                        field="conclusion_status",
                    )
                )
        return self._deduplicate(self._demote_historical_drafts(issues))

    def validate_pedagogy(
        self,
        review: PedagogyReview,
        drafts: Sequence[NarrativeSectionDraft],
    ) -> list[ValidationIssue]:
        del drafts  # The review carries machine-readable section/paragraph locations.
        counts = Counter(
            (item.section_key, item.issue_code)
            for item in review.issues
        )
        issues: list[ValidationIssue] = []
        for item in review.issues:
            targeted = (
                item.severity is ReviewSeverity.CRITICAL
                and PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD <= 1
            ) or (
                counts[(item.section_key, item.issue_code)]
                >= PEDAGOGY_REPEATED_REGENERATION_THRESHOLD
            )
            field = (
                f"{item.section_key}.targeted_regeneration"
                if targeted
                else (
                    f"{item.section_key}.{item.paragraph_anchor}"
                    if item.paragraph_anchor
                    else str(item.section_key)
                )
            )
            issues.append(
                _issue(
                    item.issue_code,
                    item.message,
                    blocking=False,
                    field=field,
                    section_key=item.section_key,
                    regeneration_target=(
                        item.section_key if targeted else None
                    ),
                )
            )
        return self._deduplicate(issues)

    @staticmethod
    def _validate_packet_integrity(
        *,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket]
        | Sequence[SectionEvidencePacket],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        evidence_items: Sequence[EvidenceItem],
        task_id: str | None,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        values = list(packets.values()) if isinstance(packets, Mapping) else list(packets)
        section_keys = [packet.section_key for packet in values]
        if (
            len(values) != len(CANONICAL_SECTION_KEYS)
            or set(section_keys) != set(CANONICAL_SECTION_KEYS)
        ):
            issues.append(
                _issue(
                    "NARRATIVE_GENERATION_INCOMPLETE",
                    "Evidence packets must contain each canonical section exactly once.",
                    field="packets",
                )
            )
        if isinstance(packets, Mapping) and any(
            key != packet.section_key for key, packet in packets.items()
        ):
            issues.append(
                _issue(
                    "NARRATIVE_GENERATION_INCOMPLETE",
                    "Evidence packet mapping keys must equal packet section keys.",
                    field="packets.mapping",
                )
            )

        chapter_by_section = {
            chapter.section_key: chapter for chapter in outline.chapter_plans
        }
        brief_artifact = artifacts.get(ArtifactType.RESEARCH_BRIEF)
        brief = (
            brief_artifact.payload
            if brief_artifact is not None
            and isinstance(brief_artifact.payload, ResearchBriefPayload)
            else None
        )
        for packet in values:
            field = f"packets.{packet.section_key}"
            chapter = chapter_by_section.get(packet.section_key)
            if (
                chapter is None
                or task_id is None
                or packet.task_id != task_id
                or brief is None
            ):
                issues.append(
                    _issue(
                        "NARRATIVE_GENERATION_INCOMPLETE",
                        "Evidence packet task or chapter context is invalid.",
                        field=field,
                        section_key=packet.section_key,
                    )
                )
                continue
            rebuilt = SectionEvidencePacketBuilder().build(
                task_id=task_id,
                chapter_plan=chapter,
                # Packet integrity and outline/packet agreement are separate
                # contracts. Rebuild from the packet's declared question here;
                # _validate_research_object reports any outline drift without
                # also misclassifying it as a corrupted packet projection.
                research_question=packet.research_question,
                scope=brief.scope,
                artifacts=artifacts,
                evidence_items=list(evidence_items),
            )
            if packet != rebuilt:
                issues.append(
                    _issue(
                        "NARRATIVE_GENERATION_INCOMPLETE",
                        "Evidence packet does not equal the canonical chapter projection.",
                        field=field,
                        section_key=packet.section_key,
                    )
                )
        return issues

    @staticmethod
    def _validate_research_object(
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
    ) -> list[ValidationIssue]:
        packet_questions = {
            packet.research_question.strip()
            for packet in packets.values()
            if packet.research_question.strip()
        }
        if not packet_questions:
            return [
                _issue(
                    "RESEARCH_OBJECT_MISMATCH",
                    "Narrative packets do not provide a research object.",
                    field="outline.central_question",
                )
            ]
        normalized_question = " ".join(
            outline.central_question.split()
        ).casefold()
        approved_questions = {
            " ".join(question.split()).casefold()
            for question in packet_questions
        }
        if approved_questions == {normalized_question}:
            return []
        return [
            _issue(
                "RESEARCH_OBJECT_MISMATCH",
                "The outline research object does not match the section evidence packets.",
                field="outline.central_question",
            )
        ]

    @staticmethod
    def _validate_narrative_completeness(
        drafts: Sequence[NarrativeSectionDraft],
        edited_drafts: Sequence[NarrativeSectionDraft],
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        expected = set(CANONICAL_SECTION_KEYS)
        for stage_name, values in (
            ("drafts", drafts),
            ("edited_drafts", edited_drafts),
        ):
            keys = [draft.section_key for draft in values]
            missing = expected - set(keys)
            if missing:
                issues.append(
                    _issue(
                        "NARRATIVE_SECTION_MISSING",
                        "One or more canonical narrative sections are missing.",
                        field=stage_name,
                    )
                )
            if len(keys) != len(set(keys)) or any(
                not draft.lead.strip()
                or not draft.paragraphs
                or any(not paragraph.text.strip() for paragraph in draft.paragraphs)
                for draft in values
            ):
                issues.append(
                    _issue(
                        "NARRATIVE_GENERATION_INCOMPLETE",
                        "Narrative generation produced duplicate or empty section content.",
                        field=stage_name,
                    )
                )
        return issues

    @staticmethod
    def _validate_sentence_contract(
        *,
        stage_name: str,
        drafts: Sequence[NarrativeSectionDraft],
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for draft in drafts:
            expected = [
                (location.model_dump_json(), text)
                for location, text in iter_narrative_sentences(draft)
            ]
            actual = [
                (item.location.model_dump_json(), item.text)
                for item in draft.sentence_annotations
            ]
            if actual != expected or len(actual) != len(set(actual)):
                issues.append(
                    _issue(
                        "NARRATIVE_CLAIM_ANCHOR_INVALID",
                        "Every report-owned sentence requires one exact typed location.",
                        field=f"{stage_name}.{draft.section_key}.sentence_annotations",
                        section_key=draft.section_key,
                    )
                )
                continue
            anchors_by_location = Counter(
                anchor.location.model_dump_json()
                for anchor in draft.claim_anchors
                if anchor.location is not None
            )
            for annotation in draft.sentence_annotations:
                location = annotation.location.model_dump_json()
                if is_structural_heading(annotation):
                    continue
                if anchors_by_location[location] == 0:
                    issues.append(
                        _issue(
                            "NARRATIVE_CLAIM_ANCHOR_INVALID",
                            "Every report-owned sentence requires at least one exact evidence anchor.",
                            field=(
                                f"{stage_name}.{draft.section_key}."
                                f"{annotation.location.field.value}."
                                f"{annotation.location.sentence_index}"
                            ),
                            section_key=draft.section_key,
                        )
                    )
        return issues

    @staticmethod
    def _validate_claim_anchors(
        *,
        stage_name: str,
        drafts: Sequence[NarrativeSectionDraft],
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        claims: Mapping[str, ReportClaim],
        evidence_by_id: Mapping[str, EvidenceItem],
        task_id: str | None,
        artifact_task_ids: set[str],
        support_entries: Sequence[SupportEntry] = (),
        support_packets: Mapping[CanonicalSectionKey, SectionEvidencePacketV2] | None = None,
    ) -> tuple[list[ValidationIssue], set[tuple]]:
        issues: list[ValidationIssue] = []
        invalid_signatures: set[tuple] = set()
        support_by_id = {entry.support_id: entry for entry in support_entries}
        task_context_valid = (
            task_id is not None
            and len(artifact_task_ids) == 1
        )
        for draft in drafts:
            packet = packets.get(draft.section_key)
            annotations_by_location = {
                annotation.location.model_dump_json(): annotation
                for annotation in draft.sentence_annotations
            }
            expected_section_fingerprint = narrative_section_fingerprint(draft)
            packet_evidence_ids = (
                {item.evidence_id for item in packet.evidence}
                if packet is not None
                else set()
            )
            packet_evidence_by_id = (
                {item.evidence_id: item for item in packet.evidence}
                if packet is not None
                else {}
            )
            relationships = packet.relationships if packet is not None else []
            for anchor in draft.claim_anchors:
                signature = _anchor_signature(draft.section_key, anchor)
                claim = claims.get(anchor.claim_id)
                linked_items = [
                    evidence_by_id.get(evidence_id)
                    for evidence_id in anchor.evidence_ids
                ]
                packet_projection_matches = all(
                    (projected := packet_evidence_by_id.get(evidence_id)) is not None
                    and (source := evidence_by_id.get(evidence_id)) is not None
                    and projected.source_type is source.source_type
                    and projected.source_uri == source.source_uri
                    and projected.locator == source.locator
                    and projected.quote_or_summary == source.quote_or_summary
                    for evidence_id in anchor.evidence_ids
                )
                relationship_matches = any(
                    relationship.claim_id == anchor.claim_id
                    and relationship.relationship is anchor.relationship
                    and set(relationship.evidence_ids) == set(anchor.evidence_ids)
                    and claim is not None
                    and relationship.topic.strip() == claim.claim.strip()
                    for relationship in relationships
                )
                pending_relationship_matches = (
                    anchor.relationship.value == "gap"
                    and (
                        any(
                            relationship.relationship.value == "gap"
                            and (
                                relationship.claim_id == anchor.claim_id
                                or anchor.claim_id
                                in relationship.affected_claim_ids
                            )
                            for relationship in relationships
                        )
                        or any(
                            forbidden.claim_id == anchor.claim_id
                            and (
                                forbidden.topic is None
                                or claim is not None
                                and forbidden.topic.strip() == claim.claim.strip()
                            )
                            for forbidden in (
                                packet.forbidden_claims if packet is not None else []
                            )
                        )
                    )
                )
                location_key = (
                    anchor.location.model_dump_json()
                    if anchor.location is not None
                    else None
                )
                annotation = (
                    annotations_by_location.get(location_key)
                    if location_key is not None
                    else None
                )
                legacy_location_matches = (
                    anchor.location is not None
                    and (
                        (
                            anchor.location.field
                            is NarrativeSentenceField.PARAGRAPH
                            and anchor.paragraph_anchor
                            == anchor.location.paragraph_anchor
                            and anchor.sentence_index
                            == anchor.location.sentence_index
                        )
                        or (
                            anchor.location.field
                            is not NarrativeSentenceField.PARAGRAPH
                            and anchor.paragraph_anchor is None
                            and anchor.sentence_index
                            == anchor.location.sentence_index
                        )
                    )
                )
                support_ok = _pending_support_anchor_ok(
                    anchor, annotation, support_by_id
                )
                if support_packets is not None:
                    support_ok = _packet_anchor_entry(
                        anchor, support_packets.get(draft.section_key), evidence_by_id, task_id
                    ) is not None
                support_evidence_ok = all(
                    item is not None and item.task_id == task_id
                    for item in linked_items
                )
                claim_ok = (
                    claim is not None
                    and anchor.label is claim.label
                    and anchor.requires_user_review is claim.requires_user_review
                    and set(anchor.evidence_ids) == set(claim.evidence_ids)
                    and all(item is not None for item in linked_items)
                    and all(item.task_id == task_id for item in linked_items if item)
                    and set(anchor.evidence_ids) <= packet_evidence_ids
                    and packet_projection_matches
                    and (
                        (
                            anchor.label is ClaimLabel.PENDING
                            and pending_relationship_matches
                        )
                        or (
                            anchor.label is not ClaimLabel.PENDING
                            and relationship_matches
                        )
                    )
                )
                valid = (
                    task_context_valid
                    and packet is not None
                    and packet.task_id == task_id
                    and annotation is not None
                    and legacy_location_matches
                    and anchor.sentence_content_hash
                    == narrative_sentence_hash(annotation.text)
                    and anchor.section_draft_fingerprint
                    == expected_section_fingerprint
                    and (
                        (support_ok and support_evidence_ok)
                        or (claim_ok and support_packets is None)
                    )
                )
                if valid:
                    continue
                invalid_signatures.add(signature)
                issues.append(
                    _issue(
                        "NARRATIVE_CLAIM_ANCHOR_INVALID",
                        "A narrative claim anchor does not exactly match current claim, evidence, relationship, and task context.",
                        field=f"{stage_name}.{draft.section_key}.{anchor.paragraph_anchor}",
                        claim_id=anchor.claim_id,
                    )
                )
        return issues, invalid_signatures

    @staticmethod
    def _validate_semantic_source_coverage(
        *,
        stage_name: str,
        drafts: Sequence[NarrativeSectionDraft],
        claims: Mapping[str, ReportClaim],
        evidence_by_id: Mapping[str, EvidenceItem],
        task_id: str | None,
        reviews: Sequence[GroundingReview] = (),
        support_packets: Mapping[CanonicalSectionKey, SectionEvidencePacketV2] | None = None,
        artifacts: Mapping[ArtifactType, ResearchArtifact] | None = None,
    ) -> tuple[list[ValidationIssue], set[tuple]]:
        issues: list[ValidationIssue] = []
        invalid_signatures: set[tuple] = set()
        stage_fingerprint = narrative_report_fingerprint(drafts)
        for draft in drafts:
            anchors_by_location: dict[str, list] = {}
            for anchor in draft.claim_anchors:
                if anchor.location is None:
                    continue
                anchors_by_location.setdefault(
                    anchor.location.model_dump_json(), []
                ).append(anchor)
            for annotation in draft.sentence_annotations:
                sentence_anchors = anchors_by_location.get(
                    annotation.location.model_dump_json(), []
                )
                if not sentence_anchors:
                    continue
                if annotation.kind not in {
                    NarrativeSentenceKind.CLAIM,
                    NarrativeSentenceKind.RUNTIME_CLAIM,
                    NarrativeSentenceKind.SOURCE_ATTRIBUTED_CLAIM,
                }:
                    continue
                trusted_fragments: list[str] = []
                scoped_entries = []
                for anchor in sentence_anchors:
                    claim = claims.get(anchor.claim_id)
                    if claim is not None:
                        trusted_fragments.append(claim.claim)
                    if support_packets is not None:
                        entry = _packet_anchor_entry(
                            anchor, support_packets.get(draft.section_key), evidence_by_id, task_id
                        )
                        if entry is not None:
                            trusted_fragments.append(entry.text)
                            scoped_entries.append(entry)
                            readable = _readable_relation_text(entry, artifacts, task_id)
                            if readable is not None:
                                trusted_fragments.append(readable)
                    evidence_ids = (
                        anchor.evidence_ids
                        if isinstance(anchor.evidence_ids, list)
                        else []
                    )
                    for evidence_id in evidence_ids:
                        item = evidence_by_id.get(evidence_id)
                        if item is None or item.task_id != task_id:
                            continue
                        trusted_fragments.extend(
                            [
                                item.quote_or_summary,
                                item.source_uri,
                                item.locator or "",
                                item.source_type.value,
                            ]
                        )
                if (
                    not trusted_fragments
                    or _semantic_source_covered(
                        annotation.text,
                        trusted_fragments,
                    )
                ):
                    continue
                if scoped_entries and len(scoped_entries) == len(sentence_anchors) and all(
                    entry.kind == "constraint" for entry in scoped_entries
                ) and _exact_sentence_supported(draft, annotation.location, reviews, stage_fingerprint):
                    # Scope rows are approved plan fields, not measured facts.
                    if not _scope_contradiction(annotation.text, [entry.text for entry in scoped_entries]):
                        continue
                if _cross_language_lexical_miss(
                    annotation.text,
                    trusted_fragments,
                    polarity_sources=[entry.text for entry in scoped_entries],
                ) and (
                    _exact_sentence_supported(draft, annotation.location, reviews, stage_fingerprint)
                    if support_packets is not None else _supported_cross_language_assessment(
                        annotation.text, draft_fingerprint=stage_fingerprint, reviews=reviews,
                    )
                ):
                    continue
                invalid_signatures.update(
                    _anchor_signature(draft.section_key, anchor)
                    for anchor in sentence_anchors
                )
                issues.append(
                    _issue(
                        "NARRATIVE_CLAIM_ANCHOR_INVALID",
                        (
                            "An anchored sentence introduces substantive "
                            "terminology not covered by its current claim "
                            "and evidence sources."
                        ),
                        field=(
                            f"{stage_name}.{draft.section_key}."
                            f"{annotation.location.field.value}."
                            f"{annotation.location.sentence_index}"
                        ),
                        section_key=draft.section_key,
                        regeneration_target=draft.section_key,
                    )
                )
        return issues, invalid_signatures

    @staticmethod
    def _validate_editor_integrity(
        drafts: Sequence[NarrativeSectionDraft],
        edited_drafts: Sequence[NarrativeSectionDraft],
        invalid_anchor_signatures: set[tuple],
    ) -> list[ValidationIssue]:
        before = {
            _anchor_signature(draft.section_key, anchor)
            for draft in drafts
            for anchor in draft.claim_anchors
        }
        after = {
            _anchor_signature(draft.section_key, anchor)
            for draft in edited_drafts
            for anchor in draft.claim_anchors
        }
        changed = before ^ after
        if not changed or changed & invalid_anchor_signatures:
            return []
        return [
            _issue(
                "EDITOR_UNAPPROVED_CLAIM",
                "The editor changed the approved claim-anchor set.",
                field="edited_drafts.claim_anchors",
            )
        ]

    def _validate_report_owned_prose(
        self,
        drafts: Sequence[NarrativeSectionDraft],
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        evidence_by_id: Mapping[str, EvidenceItem],
        *,
        task_id: str | None,
        output_language: OutputLanguage,
        support_packets: Mapping[CanonicalSectionKey, SectionEvidencePacketV2] | None = None,
        reviews: Sequence[GroundingReview] = (),
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for draft in drafts:
            packet = packets.get(draft.section_key)
            for field, text in _draft_text_fields(draft):
                location = f"{draft.section_key}.{field}"
                if _UUID_RE.search(text) or _INTERNAL_ASSIGNMENT_RE.search(text):
                    issues.append(
                        _issue(
                            "INTERNAL_ID_LEAKED",
                            "Reader-owned prose exposes an internal identifier or field name.",
                            field=location,
                            section_key=draft.section_key,
                        )
                    )
                if self._language_mismatch(text, output_language.value):
                    issues.append(
                        _issue(
                            "REPORT_LANGUAGE_MISMATCH",
                            "Reader-owned prose drifts away from the requested report language.",
                            field=location,
                            section_key=draft.section_key,
                        )
                    )
            for sentence_location, text in iter_narrative_sentences(draft):
                if not self._contains_unapproved_number(
                    text,
                    packet=packet,
                    evidence_by_id=evidence_by_id,
                    task_id=task_id,
                ):
                    continue
                if support_packets is not None and _v2_numeric_sentence_covered(
                    text, draft=draft, location=sentence_location,
                    packet=support_packets.get(draft.section_key),
                    evidence_by_id=evidence_by_id, task_id=task_id,
                    supported=_exact_sentence_supported(draft, sentence_location, reviews,
                        narrative_report_fingerprint(drafts)),
                ):
                    continue
                issues.append(
                    _issue(
                        "NUMERIC_SOURCE_CONTEXT_MISSING",
                        (
                            "Narrative numeric content lacks an exact packet "
                            "value, unit, and sentence-local source context."
                        ),
                        field=(
                            f"{draft.section_key}."
                            f"{sentence_location.field.value}."
                            f"{sentence_location.sentence_index}"
                        ),
                        section_key=draft.section_key,
                    )
                )
            anchors_by_location: dict[str, list] = {}
            for anchor in draft.claim_anchors:
                if anchor.location is None:
                    continue
                anchors_by_location.setdefault(
                    anchor.location.model_dump_json(),
                    [],
                ).append(anchor)
            for annotation in draft.sentence_annotations:
                if annotation.kind is not NarrativeSentenceKind.RUNTIME_CLAIM:
                    continue
                sentence_anchors = anchors_by_location.get(
                    annotation.location.model_dump_json(),
                    [],
                )
                linked_evidence = [
                    evidence_by_id.get(evidence_id)
                    for anchor in sentence_anchors
                    for evidence_id in anchor.evidence_ids
                ]
                has_current_run_log = bool(task_id) and any(
                    item is not None
                    and item.task_id == task_id
                    and item.source_type is SourceType.RUN_LOG
                    for item in linked_evidence
                )
                if has_current_run_log:
                    continue
                issue_code = (
                    "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED"
                    if draft.section_key == "experiment_plan"
                    else "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME"
                )
                issues.append(
                    _issue(
                        issue_code,
                        "A typed runtime claim lacks current-task run-log evidence.",
                        field=(
                            f"{draft.section_key}."
                            f"{annotation.location.field.value}."
                            f"{annotation.location.sentence_index}"
                        ),
                        section_key=draft.section_key,
                    )
                )
        return issues

    @staticmethod
    def _contains_unapproved_number(
        text: str,
        *,
        packet: SectionEvidencePacket | None,
        evidence_by_id: Mapping[str, EvidenceItem],
        task_id: str | None,
    ) -> bool:
        observations = (
            packet.allowed_numeric_observations if packet is not None else []
        )
        packet_evidence = (
            {item.evidence_id: item for item in packet.evidence}
            if packet is not None
            else {}
        )
        uuid_spans = [match.span() for match in _UUID_RE.finditer(text)]
        mentions = iter_numeric_mentions(text)
        for raw_value, span in iter_numeric_tokens(text):
            if any(
                start <= span[0] and span[1] <= end
                for start, end in uuid_spans
            ):
                continue
            value = raw_value.lstrip("+").casefold()
            detected_unit = next(
                (
                    unit
                    for _, unit, mention_span in mentions
                    if mention_span[0] == span[0]
                    and span[1] <= mention_span[1]
                ),
                None,
            )
            approved = False
            for observation in observations:
                expected = observation.value.lstrip("+").casefold()
                if value != expected:
                    continue
                sources_are_current = bool(observation.evidence_ids) and all(
                    (source := evidence_by_id.get(evidence_id)) is not None
                    and source.task_id == task_id
                    and (
                        projected := packet_evidence.get(evidence_id)
                    ) is not None
                    and projected.source_type is source.source_type
                    and projected.source_uri == source.source_uri
                    and projected.locator == source.locator
                    and projected.quote_or_summary == source.quote_or_summary
                    for evidence_id in observation.evidence_ids
                )
                unit_present = (
                    detected_unit is not None
                    and detected_unit.casefold()
                    == observation.unit.casefold()
                )
                text_tokens = _tokens(text)
                if isinstance(
                    observation.context,
                    NumericObservationContext,
                ):
                    context_terms = {
                        term.casefold()
                        for term in observation.context.condition_terms
                    }
                    required_overlap = min(2, len(context_terms))
                    context_present = (
                        len(context_terms & text_tokens)
                        >= required_overlap
                    )
                    metric_terms = {
                        token
                        for token in (
                            _tokens(observation.context.metric)
                            if observation.context.metric
                            else set()
                        )
                        if token not in _STOP_TOKENS
                    }
                    metric_present = (
                        not metric_terms or metric_terms <= text_tokens
                    )
                    sample_terms = (
                        _tokens(observation.context.sample)
                        if observation.context.sample
                        else set()
                    )
                    sample_present = (
                        not sample_terms
                        or sample_terms <= text_tokens
                    )
                    version_terms = (
                        _tokens(observation.context.version)
                        if observation.context.version
                        else set()
                    )
                    version_present = (
                        not version_terms
                        or version_terms <= text_tokens
                    )
                    context_present = (
                        context_present
                        and metric_present
                        and sample_present
                        and version_present
                    )
                else:
                    normalized_text = _normalized_phrase(text)
                    context_present = (
                        _normalized_phrase(observation.context)
                        in normalized_text
                    )
                sample_present = (
                    observation.sample_or_version is None
                    or _normalized_phrase(observation.sample_or_version)
                    in _normalized_phrase(text)
                )
                approved = (
                    sources_are_current
                    and unit_present
                    and context_present
                    and sample_present
                )
                if approved:
                    break
            if not approved:
                return True
        return False

    @staticmethod
    def _language_mismatch(text: str, output_language: str) -> bool:
        cjk_count = len(re.findall(r"[\u4e00-\u9fff]", text))
        english_words = len(re.findall(r"\b[a-z]{2,}\b", text, re.IGNORECASE))
        if output_language == "zh":
            return english_words >= 8 and cjk_count < 4
        return cjk_count >= 4

    @staticmethod
    def _validate_grounding_reviews(
        reviews: Sequence[GroundingReview],
        *,
        drafts: Sequence[NarrativeSectionDraft],
        edited_drafts: Sequence[NarrativeSectionDraft],
        pre_grounding_draft_fingerprint: str | None = None,
    ) -> list[ValidationIssue]:
        pre_fingerprint = (
            pre_grounding_draft_fingerprint
            or narrative_report_fingerprint(drafts)
        )
        edited_fingerprint = narrative_report_fingerprint(edited_drafts)
        edited_sentence_hashes = Counter(
            narrative_sentence_hash(annotation.text)
            for draft in edited_drafts
            for annotation in draft.sentence_annotations
        )
        canonical_pre_issues = {
            canonical_grounding_issue_fingerprint(
                item,
                draft_fingerprint=pre_fingerprint,
            ): item
            for review in reviews
            if review.review_stage == "pre_edit"
            for item in review.issues
            if item.severity is ReviewSeverity.CRITICAL
        }
        valid_post_reviews = [
            review
            for review in reviews
            if review.review_stage == "post_edit"
            and review.status == "pass"
            and not review.issues
            and review.draft_fingerprint == edited_fingerprint
            and Counter(review.reviewed_sentence_hashes)
            == edited_sentence_hashes
            and set(review.resolved_issue_fingerprints)
            <= canonical_pre_issues.keys()
            and Counter(
                _binding_identity(
                    location=item.location,
                    sentence_hash=item.sentence_hash,
                    claim_id=item.claim_id,
                    evidence_ids=item.evidence_ids,
                    relationship=item.relationship.value,
                )
                for item in review.binding_assessments
            )
            == Counter(narrative_anchor_binding_identities(edited_drafts))
            and all(
                item.status == "supported"
                for item in review.binding_assessments
            )
        ]
        issues: list[ValidationIssue] = []
        if not valid_post_reviews:
            issues.append(
                _issue(
                    "GROUNDING_CRITICAL_UNRESOLVED",
                    "The final edited draft lacks an exact post-edit grounding pass.",
                    field="edited_drafts.grounding_review",
                )
            )
        resolved = {
            fingerprint
            for review in valid_post_reviews
            for fingerprint in review.resolved_issue_fingerprints
        }
        for fingerprint, item in canonical_pre_issues.items():
            if fingerprint in resolved:
                continue
            issues.append(
                _issue(
                    "GROUNDING_CRITICAL_UNRESOLVED",
                    "A critical grounding issue lacks canonical post-edit resolution proof.",
                    field=(
                        f"{item.section_key}.{item.paragraph_anchor}"
                        if item.paragraph_anchor
                        else str(item.section_key)
                    ),
                    claim_id=item.claim_id,
                    section_key=item.section_key,
                )
            )
        return issues

    @staticmethod
    def _grounding_fingerprint(item: GroundingReviewIssue) -> str:
        """Legacy private alias; model-supplied fingerprints are never trusted."""

        return canonical_grounding_issue_fingerprint(
            item,
            draft_fingerprint="sha256:" + "0" * 64,
        )

    @staticmethod
    def derive_conclusion_status(
        *,
        edited_drafts: Sequence[NarrativeSectionDraft],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        evidence_items: Sequence[EvidenceItem],
    ) -> ReportConclusionStatus:
        evidence_by_id = {item.id: item for item in evidence_items}
        claims = _claim_index(artifacts)
        task_ids = {artifact.task_id for artifact in artifacts.values()}
        current_task_id = next(iter(task_ids), None) if len(task_ids) == 1 else None
        conclusion = _draft_map(edited_drafts).get("conclusion")
        decision_artifact = artifacts.get(ArtifactType.DECISION_MEMO)
        evidence_map_artifact = artifacts.get(ArtifactType.EVIDENCE_MAP)
        decision = (
            decision_artifact.payload
            if decision_artifact is not None
            and isinstance(decision_artifact.payload, DecisionMemoPayload)
            else None
        )
        evidence_map = (
            evidence_map_artifact.payload
            if evidence_map_artifact is not None
            and isinstance(evidence_map_artifact.payload, EvidenceMapPayload)
            else None
        )

        controlling_gap = bool(
            evidence_map is not None
            and any(
                gap.controls_decision is None
                or gap.controls_decision is True
                for gap in evidence_map.coverage_gaps
            )
        )

        non_pending = (
            [
                anchor
                for anchor in conclusion.claim_anchors
                if anchor.label is not ClaimLabel.PENDING
            ]
            if conclusion is not None
            else []
        )
        supported = bool(non_pending) and all(
            anchor.relationship.value == "support"
            and (claim := claims.get(anchor.claim_id)) is not None
            and claim.label is anchor.label
            and bool(anchor.evidence_ids)
            and set(anchor.evidence_ids) == set(claim.evidence_ids)
            and all(
                (item := evidence_by_id.get(evidence_id)) is not None
                and item.task_id == current_task_id
                for evidence_id in anchor.evidence_ids
            )
            for anchor in non_pending
        )
        if supported and not controlling_gap:
            return ReportConclusionStatus.SUPPORTED

        recommendation_ids = (
            [item.id for item in decision.recommendations]
            if decision is not None
            else []
        )
        trigger_ids = (
            [item.id for item in decision.decision_triggers]
            if decision is not None
            else []
        )
        decision_topology_valid = bool(
            decision is not None
            and decision.recommendations
            and all(
                _valid_decision_identifier(item)
                for item in recommendation_ids
            )
            and len(recommendation_ids) == len(set(recommendation_ids))
            and all(
                _valid_decision_identifier(item)
                for item in trigger_ids
            )
            and len(trigger_ids) == len(set(trigger_ids))
            and all(
                _valid_decision_references(
                    recommendation.condition_trigger_ids,
                    require_nonempty=True,
                )
                and set(recommendation.condition_trigger_ids)
                <= set(trigger_ids)
                and _valid_decision_references(
                    recommendation.evidence_ids,
                    require_nonempty=True,
                )
                for recommendation in decision.recommendations
            )
            and all(
                _valid_decision_references(
                    trigger.recommendation_ids,
                    require_nonempty=True,
                )
                and set(trigger.recommendation_ids)
                <= set(recommendation_ids)
                and _valid_decision_references(
                    trigger.evidence_ids,
                    require_nonempty=True,
                )
                and trigger.relationship == "condition_for"
                and isinstance(trigger.condition, str)
                and bool(trigger.condition.strip())
                and isinstance(trigger.action, str)
                and bool(trigger.action.strip())
                for trigger in decision.decision_triggers
            )
        )
        triggers_by_id = (
            {trigger.id: trigger for trigger in decision.decision_triggers}
            if decision is not None and decision_topology_valid
            else {}
        )
        recommendations_are_conditional = bool(
            decision_topology_valid
            and all(
                recommendation.evidence_ids
                and all(
                    (item := evidence_by_id.get(evidence_id)) is not None
                    and item.task_id == current_task_id
                    for evidence_id in recommendation.evidence_ids
                )
                and all(
                    (trigger := triggers_by_id.get(trigger_id)) is not None
                    and recommendation.id in trigger.recommendation_ids
                    and trigger.evidence_ids
                    and all(
                        (item := evidence_by_id.get(evidence_id)) is not None
                        and item.task_id == current_task_id
                        for evidence_id in trigger.evidence_ids
                    )
                    for trigger_id in recommendation.condition_trigger_ids
                )
                for recommendation in decision.recommendations
            )
        )
        if recommendations_are_conditional and not controlling_gap:
            return ReportConclusionStatus.CONDITIONAL
        return ReportConclusionStatus.INSUFFICIENT

    @staticmethod
    def _demote_historical_drafts(
        issues: Sequence[ValidationIssue],
    ) -> list[ValidationIssue]:
        """Obsolete draft findings remain visible and do not block the candidate."""
        demoted: list[ValidationIssue] = []
        for issue in issues:
            field = issue.field or ""
            if field == "drafts" or field.startswith("drafts."):
                demoted.append(issue.model_copy(update={"blocking": False}))
            else:
                demoted.append(issue)
        return demoted

    def _deduplicate(
        self,
        issues: Sequence[ValidationIssue],
    ) -> list[ValidationIssue]:
        result: list[ValidationIssue] = []
        seen: set[tuple] = set()
        for issue in issues:
            key = (
                issue.code,
                issue.field,
                issue.claim_id,
                issue.evidence_id,
                issue.section_key,
                issue.regeneration_target,
            )
            if key in seen:
                continue
            seen.add(key)
            result.append(issue)
        return result
