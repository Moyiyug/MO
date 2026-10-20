"""Pure, deterministic projection of chapter evidence packets."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping

from ..models.enums import ClaimLabel
from ..models.evidence import EvidenceItem, ReportClaim, paper_meta_of
from ..models.reader_report import (
    AllowedNumericObservation,
    ForbiddenClaim,
    NarrativeSupportRelationship,
    NumericObservationContext,
    SectionArtifactProvenance,
    SectionEvidenceItem,
    SectionEvidencePacket,
    SectionEvidenceRelationship,
    ReaderReportChapterPlan,
)
from ..models.research_artifact import (
    ArtifactType,
    EvidenceMapPayload,
    ResearchArtifact,
)


_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+", re.IGNORECASE)
_STOP_TOKENS = {
    "a", "an", "and", "are", "at", "be", "by", "can", "does", "for", "from",
    "in", "is", "it", "of", "on", "or", "should", "the", "to", "what", "with",
    "explain", "compare", "evaluate", "identify", "understand", "teach", "study", "report",
    "reader", "chapter", "section", "question", "work",
}
_SEMVER_RE = re.compile(
    r"(?<![\w.])v\d+(?:\.\d+){1,}(?![\w.])",
    re.IGNORECASE,
)
_MEASUREMENT_RE = re.compile(
    r"(?<![\w.])"
    r"(?P<value>[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)"
    r"(?:\.\d+)?(?:e[-+]?\d+)?)"
    r"\s*(?P<unit>%|ms|seconds?|s|minutes?|hours?|bytes?|kb|mb|gb|"
    r"samples?|items?|runs?|x)"
    r"(?![a-z])",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_NUMBER_TOKEN_RE = re.compile(
    r"(?<![a-zA-Z0-9_.-])"
    r"(?:v\d+(?:\.\d+){1,}|"
    r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)"
    r"(?:\.\d+)?(?:e[-+]?\d+)?)"
    r"(?![a-zA-Z0-9_.])",
    re.IGNORECASE,
)
_SAMPLE_RE = re.compile(
    r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+|\d+)\s+(?:samples?|items?|runs?)\b",
    re.IGNORECASE,
)
_NON_TERMINAL_ABBREVIATIONS = {
    "e.g.",
    "i.e.",
    "etc.",
    "vs.",
    "fig.",
    "eq.",
    "dr.",
    "mr.",
    "mrs.",
    "ms.",
    "prof.",
    "al.",
}


def _tokens(value: str) -> set[str]:
    return {
        token.lower()
        for token in _TOKEN_RE.findall(value)
        if token.lower() not in _STOP_TOKENS and (len(token) > 1 or "\u4e00" <= token <= "\u9fff")
    }


def _evidence_sort_key(item: EvidenceItem) -> tuple[str, str, str, str]:
    return (item.source_type.value, item.source_uri, item.locator or "", item.id)


def iter_numeric_mentions(
    text: str,
) -> list[tuple[str, str, tuple[int, int]]]:
    """Return the canonical numeric grammar shared by builder and validator."""

    mentions: list[tuple[str, str, tuple[int, int]]] = []

    def add(value: str, unit: str, span: tuple[int, int]) -> None:
        if any(
            start < span[1] and span[0] < end
            for _, _, (start, end) in mentions
        ):
            return
        mentions.append((value, unit, span))

    for match in _SEMVER_RE.finditer(text):
        add(match.group(0), "version", match.span())
    for match in _MEASUREMENT_RE.finditer(text):
        add(match.group("value"), match.group("unit"), match.span())
    for match in _YEAR_RE.finditer(text):
        add(match.group(0), "year", match.span())
    return sorted(mentions, key=lambda item: item[2])


def iter_numeric_tokens(text: str) -> list[tuple[str, tuple[int, int]]]:
    return [
        (match.group(0), match.span())
        for match in _NUMBER_TOKEN_RE.finditer(text)
    ]


def split_narrative_sentence_spans(
    value: str,
) -> list[tuple[str, tuple[int, int]]]:
    """Split prose while retaining exact spans for local grounding checks."""

    result: list[tuple[str, tuple[int, int]]] = []
    start = 0
    for index, character in enumerate(value):
        boundary = character in "!?。！？"
        if character == ".":
            previous = value[index - 1] if index else ""
            following = value[index + 1] if index + 1 < len(value) else ""
            if previous.isdigit() and following.isdigit():
                continue
            token_start = index
            while (
                token_start > start
                and not value[token_start - 1].isspace()
            ):
                token_start -= 1
            token = value[token_start : index + 1].casefold()
            if token in _NON_TERMINAL_ABBREVIATIONS:
                continue
            boundary = not following or following.isspace()
        if not boundary:
            continue
        raw = value[start : index + 1]
        left_trimmed = raw.lstrip()
        content_start = start + len(raw) - len(left_trimmed)
        content = left_trimmed.rstrip()
        if content:
            result.append(
                (content, (content_start, content_start + len(content)))
            )
        start = index + 1
    raw = value[start:]
    left_trimmed = raw.lstrip()
    content_start = start + len(raw) - len(left_trimmed)
    content = left_trimmed.rstrip()
    if content:
        result.append((content, (content_start, content_start + len(content))))
    return result


def _numeric_context(
    text: str,
    *,
    span: tuple[int, int],
) -> NumericObservationContext:
    fallback_start = max(0, span[0] - 160)
    fallback_end = min(len(text), span[1] + 160)
    local_text, sentence_span = next(
        (
            (sentence, sentence_span)
            for sentence, sentence_span in split_narrative_sentence_spans(text)
            if sentence_span[0] <= span[0] and span[1] <= sentence_span[1]
        ),
        (
            text[fallback_start:fallback_end],
            (fallback_start, fallback_end),
        ),
    )
    local_start = span[0] - sentence_span[0]
    before_tokens = _TOKEN_RE.findall(
        local_text[max(0, local_start - 80) : local_start]
    )
    metric = " ".join(before_tokens[-3:]) or None
    condition_terms = list(
        dict.fromkeys(
            token.casefold()
            for token in _TOKEN_RE.findall(local_text)
            if token.casefold() not in _STOP_TOKENS
        )
    )[:10]
    sample_match = _SAMPLE_RE.search(local_text)
    version_match = _SEMVER_RE.search(local_text)
    return NumericObservationContext(
        metric=metric,
        condition_terms=condition_terms,
        sample=sample_match.group(0) if sample_match else None,
        version=version_match.group(0) if version_match else None,
    )


class SectionEvidencePacketBuilder:
    """Build a provenance-preserving packet without prompts or side effects."""

    @staticmethod
    def _add_numeric_comparison_evidence(scope, evidence_by_id, selected_ids, limit: int = 8) -> None:
        """Give the method-comparison chapter (and its table filler) measured numbers.

        Adds up to ``limit`` external evidence items (web, paper, repo files) whose text names a
        compared method from ``scope`` and contains a numeric mention. Items stay evidence only:
        they create no support claim, so the writer and the ledger still need explicit anchors.
        """
        names = {
            str(entry).rstrip("/").split("/")[-1].lower()
            for entry in scope
            if len(str(entry).rstrip("/").split("/")[-1]) >= 3
        }
        if not names:
            return
        from .method_aliases import method_aliases, model_matches, repo_tail

        aliases = {name: method_aliases(name) for name in names}

        def paper_hit(item) -> str | None:
            # a paper names the method, not the repo: the repo's own paper (repo_url) or a
            # measured row whose model is one of the repo's methods (YOLO26x -> ultralytics)
            if not getattr(item, "paper_scoped", False):
                return None
            own = repo_tail(getattr(item, "repo_url", None))
            if own in names and getattr(item, "paper_role", None) != "application":
                return own
            model = getattr(item, "model", None)
            if model and getattr(item, "paper_role", None) != "application":
                return next((n for n in sorted(names) if model_matches(model, aliases[n])), None)
            return None

        def measured_first(item):
            measured = bool(getattr(item, "model", None) and getattr(item, "dataset", None))
            return (not measured, _evidence_sort_key(item))

        added = 0
        per_name: dict[str, int] = {}
        for item in sorted(evidence_by_id.values(), key=measured_first):
            if added >= limit:
                break
            if item.id in selected_ids or item.source_type.value == "model_inference":
                continue
            text = f"{item.quote_or_summary} {item.source_uri}".lower()
            hit = next((name for name in sorted(names) if name in text), None)
            numeric = bool(iter_numeric_mentions(item.quote_or_summary))
            if hit is None:
                hit = paper_hit(item)
                # papers report "40.9 mAP" / "AP 47.0": unit-less results count here
                numeric = numeric or bool(re.search(r"\d+\.\d+", item.quote_or_summary or ""))
            if hit is None or not numeric:
                continue
            if per_name.get(hit, 0) >= max(2, limit // max(len(names), 1)):
                continue  # keep both methods represented
            per_name[hit] = per_name.get(hit, 0) + 1
            selected_ids.add(item.id)
            added += 1

    def _add_supplemental_support(
        self, *, chapter_plan, claims, evidence_by_id, selected_ids, support,
    ) -> None:
        """Thicken a chapter with optional evidence-backed claims from its allowed artifacts.

        The outline usually names one required claim per chapter. Up to
        REPORT_PACKET_MAX_CLAIMS claims (required first) and REPORT_PACKET_MAX_EVIDENCE_PER_CLAIM
        evidence items each are offered to the writer. Supplemental claims are not added to
        required_claim_ids, so the writer may leave them out. Claims backed by external
        sources (web, paper, repo files) rank before model-inference-only claims.
        """
        from ..config import get_settings

        settings = get_settings()
        max_claims = settings.report_packet_max_claims
        per_claim = settings.report_packet_max_evidence_per_claim
        chosen = {item.claim_id for item in support}
        if not chapter_plan.required_claim_ids:
            return  # the outline chose the explicit evidence-gap path for this chapter
        if len(support) >= max_claims:
            return
        ranked = []
        for order, claim in enumerate(claims):
            if claim.id in chosen or claim.id in chapter_plan.required_claim_ids:
                continue
            if claim.label is ClaimLabel.PENDING:
                continue
            valid_ids, invalid_ids = self._resolve_claim_evidence(claim, evidence_by_id)
            if invalid_ids or not valid_ids:
                continue
            external = sum(
                1 for item_id in valid_ids
                if evidence_by_id[item_id].source_type.value != "model_inference"
            )
            ranked.append((-min(external, 1), order, claim, valid_ids))
        seen_sources = {
            evidence_by_id[item_id].source_uri for item_id in selected_ids if item_id in evidence_by_id
        }
        while ranked and len(support) < max_claims:
            # external sources first, then sources (repos, pages) not yet in the chapter
            ranked.sort(key=lambda row: (
                row[0],
                all(evidence_by_id[i].source_uri in seen_sources for i in row[3]),
                row[1],
            ))
            _rank, _order, claim, valid_ids = ranked.pop(0)
            ids = list(valid_ids)[:per_claim]
            seen_sources.update(evidence_by_id[i].source_uri for i in ids)
            chosen.add(claim.id)
            selected_ids.update(ids)
            support.append(SectionEvidenceRelationship(
                relationship=NarrativeSupportRelationship.SUPPORT,
                topic=claim.claim,
                claim_id=claim.id,
                claim_label=claim.label,
                claim_requires_user_review=claim.requires_user_review,
                evidence_ids=ids,
            ))

    def build(
        self,
        *,
        task_id: str,
        chapter_plan: ReaderReportChapterPlan,
        research_question: str,
        scope: list[str],
        artifacts: Mapping[ArtifactType, ResearchArtifact] | Iterable[ResearchArtifact],
        evidence_items: list[EvidenceItem],
    ) -> SectionEvidencePacket:
        artifact_values = list(
            artifacts.values()
            if isinstance(artifacts, Mapping)
            else artifacts
        )
        allowed_artifacts = self._allowed_artifacts(
            task_id,
            chapter_plan,
            artifact_values,
        )
        known_claim_ids = {
            claim.id
            for artifact in artifact_values
            if artifact.task_id == task_id
            for claim in artifact.claims
        }
        evidence_by_id = self._valid_evidence_by_id(task_id, evidence_items)
        selected_ids: set[str] = set()
        forbidden: list[ForbiddenClaim] = []
        support: list[SectionEvidenceRelationship] = []

        claims_by_id = {
            claim.id: claim
            for artifact in allowed_artifacts
            for claim in artifact.claims
        }
        for claim_id in chapter_plan.required_claim_ids:
            claim = claims_by_id.get(claim_id)
            if claim is None:
                forbidden.append(ForbiddenClaim(claim_id=claim_id, reason="required claim is unavailable in allowed task artifacts"))
                continue
            valid_ids, invalid_ids = self._resolve_claim_evidence(claim, evidence_by_id)
            if claim.label is ClaimLabel.PENDING:
                forbidden.append(ForbiddenClaim(claim_id=claim_id, topic=claim.claim, reason="pending claims cannot support reader prose"))
                continue
            if invalid_ids or not valid_ids:
                forbidden.append(ForbiddenClaim(
                    claim_id=claim_id,
                    topic=claim.claim,
                    reason="claim evidence is unresolved or belongs to another task",
                    evidence_ids=invalid_ids,
                ))
                continue
            selected_ids.update(valid_ids)
            support.append(SectionEvidenceRelationship(
                relationship=NarrativeSupportRelationship.SUPPORT,
                topic=claim.claim,
                claim_id=claim.id,
                claim_label=claim.label,
                claim_requires_user_review=claim.requires_user_review,
                evidence_ids=valid_ids,
            ))

        self._add_supplemental_support(
            chapter_plan=chapter_plan,
            claims=[claim for artifact in allowed_artifacts for claim in artifact.claims],
            evidence_by_id=evidence_by_id,
            selected_ids=selected_ids,
            support=support,
        )

        if chapter_plan.section_key == "method_comparison":
            self._add_numeric_comparison_evidence(scope, evidence_by_id, selected_ids)

        for topic in chapter_plan.required_evidence_topics:
            topic_matches = [
                item.id for item in evidence_by_id.values() if self._topic_matches(topic, item)
            ]
            if topic_matches:
                selected_ids.update(topic_matches)
            else:
                forbidden.append(ForbiddenClaim(topic=topic, reason="required evidence topic is unsupported by any single evidence item"))

        selected = sorted(
            (evidence_by_id[item_id] for item_id in selected_ids if item_id in evidence_by_id),
            key=_evidence_sort_key,
        )
        evidence = [
            SectionEvidenceItem(
                evidence_id=item.id,
                reader_ref=f"E{index:02d}",
                source_type=item.source_type,
                source_uri=item.source_uri,
                locator=item.locator,
                quote_or_summary=item.quote_or_summary,
                paper_meta=paper_meta_of(item),
            )
            for index, item in enumerate(selected, start=1)
        ]
        contradiction, gaps, relationship_forbidden = self._map_relationships(
            artifacts=allowed_artifacts,
            evidence_by_id=evidence_by_id,
            selected_evidence_ids=set(item.id for item in selected),
            chapter_plan=chapter_plan,
            claims_by_id=claims_by_id,
            known_claim_ids=known_claim_ids,
            selected_evidence=selected,
        )
        forbidden.extend(relationship_forbidden)
        numeric, numeric_forbidden = self._numeric_observations(selected)
        forbidden.extend(numeric_forbidden)
        provenance = [
            SectionArtifactProvenance(
                artifact_id=artifact.id,
                artifact_type=artifact.artifact_type,
                version=artifact.version,
                source_fingerprint=artifact.provenance.source_fingerprint,
            )
            for artifact in allowed_artifacts
        ]
        fingerprint = self._fingerprint(
            task_id=task_id,
            chapter_plan=chapter_plan,
            research_question=research_question,
            scope=scope,
            evidence=evidence,
            support=support,
            contradiction=contradiction,
            gaps=gaps,
            numeric=numeric,
            forbidden=forbidden,
            provenance=provenance,
        )
        return SectionEvidencePacket(
            task_id=task_id,
            section_key=chapter_plan.section_key,
            research_question=research_question,
            scope=list(scope),
            evidence=evidence,
            support_relationships=support,
            contradiction_relationships=contradiction,
            gap_relationships=gaps,
            allowed_numeric_observations=numeric,
            forbidden_claims=forbidden,
            artifact_provenance=provenance,
            fingerprint=fingerprint,
        )

    @staticmethod
    def _allowed_artifacts(
        task_id: str,
        chapter_plan: ReaderReportChapterPlan,
        artifacts: Mapping[ArtifactType, ResearchArtifact] | Iterable[ResearchArtifact],
    ) -> list[ResearchArtifact]:
        values = artifacts.values() if isinstance(artifacts, Mapping) else artifacts
        return sorted(
            (
                artifact
                for artifact in values
                if artifact.task_id == task_id
                and artifact.artifact_type in chapter_plan.allowed_artifact_types
            ),
            key=lambda artifact: (artifact.artifact_type.value, artifact.id, artifact.version),
        )

    @staticmethod
    def _valid_evidence_by_id(task_id: str, evidence_items: list[EvidenceItem]) -> dict[str, EvidenceItem]:
        valid = [item for item in evidence_items if item.task_id == task_id]
        result: dict[str, EvidenceItem] = {}
        for item in sorted(valid, key=_evidence_sort_key):
            result.setdefault(item.id, item)
        return result

    @staticmethod
    def _resolve_claim_evidence(
        claim: ReportClaim, evidence_by_id: Mapping[str, EvidenceItem]
    ) -> tuple[list[str], list[str]]:
        valid_ids = [evidence_id for evidence_id in claim.evidence_ids if evidence_id in evidence_by_id]
        invalid_ids = [evidence_id for evidence_id in claim.evidence_ids if evidence_id not in evidence_by_id]
        return list(dict.fromkeys(valid_ids)), list(dict.fromkeys(invalid_ids))

    @staticmethod
    def _topic_matches(topic: str, item: EvidenceItem) -> bool:
        return SectionEvidencePacketBuilder._record_supports_topic(
            topic,
            " ".join([
            item.quote_or_summary,
            item.source_uri,
            item.locator or "",
            item.source_type.value,
            item.material_type.value if item.material_type else "",
            ]),
        )

    @staticmethod
    def _record_supports_topic(topic: str, record: str) -> bool:
        topic_terms = _tokens(topic)
        return bool(topic_terms) and topic_terms <= _tokens(record)

    @staticmethod
    def _map_relationships(
        *,
        artifacts: list[ResearchArtifact],
        evidence_by_id: Mapping[str, EvidenceItem],
        selected_evidence_ids: set[str],
        chapter_plan: ReaderReportChapterPlan,
        claims_by_id: Mapping[str, ReportClaim],
        known_claim_ids: set[str],
        selected_evidence: list[EvidenceItem],
    ) -> tuple[
        list[SectionEvidenceRelationship],
        list[SectionEvidenceRelationship],
        list[ForbiddenClaim],
    ]:
        contradictions: list[SectionEvidenceRelationship] = []
        gaps: list[SectionEvidenceRelationship] = []
        forbidden: list[ForbiddenClaim] = []
        chapter_records = [
            *chapter_plan.required_evidence_topics,
            *chapter_plan.required_claim_ids,
            *chapter_plan.concepts,
            *chapter_plan.questions,
            *(claims_by_id[claim_id].claim for claim_id in chapter_plan.required_claim_ids if claim_id in claims_by_id),
            *(
                " ".join([
                    item.quote_or_summary,
                    item.source_uri,
                    item.locator or "",
                    item.source_type.value,
                    item.material_type.value if item.material_type else "",
                ])
                for item in selected_evidence
            ),
        ]
        for artifact in artifacts:
            if not isinstance(artifact.payload, EvidenceMapPayload):
                continue
            for item in artifact.payload.contradictions:
                evidence_ids = list(dict.fromkeys([*item.left.evidence_ids, *item.right.evidence_ids]))
                if not (
                    set(evidence_ids) <= evidence_by_id.keys()
                    and set(evidence_ids) <= selected_evidence_ids
                ):
                    forbidden.append(ForbiddenClaim(
                        topic=item.topic,
                        reason="contradiction relationship evidence is unusable for this chapter",
                    ))
                    continue
                contradictions.append(SectionEvidenceRelationship(
                    relationship=NarrativeSupportRelationship.CONTRADICTION,
                    topic=item.topic,
                    evidence_ids=evidence_ids,
                    left_summary=item.left.summary,
                    right_summary=item.right.summary,
                ))
            for item in artifact.payload.coverage_gaps:
                unknown_affected_claim_ids = (
                    set(item.affected_claim_ids) - known_claim_ids
                    if item.controls_decision is True
                    else set()
                )
                if unknown_affected_claim_ids:
                    forbidden.extend(
                        ForbiddenClaim(
                            claim_id=claim_id,
                            topic=item.topic,
                            reason=(
                                "decision-controlling gap references an "
                                "unknown affected claim"
                            ),
                        )
                        for claim_id in sorted(unknown_affected_claim_ids)
                    )
                    continue
                if (
                    set(item.affected_claim_ids)
                    & set(chapter_plan.required_claim_ids)
                    or any(
                        SectionEvidencePacketBuilder._record_supports_topic(
                            item.topic,
                            record,
                        )
                        for record in chapter_records
                    )
                ):
                    gaps.append(SectionEvidenceRelationship(
                        relationship=NarrativeSupportRelationship.GAP,
                        topic=item.topic,
                        reason=item.reason,
                        required_evidence=item.required_evidence,
                        controls_decision=item.controls_decision,
                        affected_claim_ids=item.affected_claim_ids,
                    ))
        return (
            sorted(contradictions, key=lambda item: (item.topic, item.evidence_ids)),
            sorted(gaps, key=lambda item: (item.topic, item.reason or "")),
            sorted(forbidden, key=lambda item: (item.topic or "", item.reason, item.claim_id or "")),
        )

    @staticmethod
    def _numeric_observations(
        evidence: list[EvidenceItem],
    ) -> tuple[list[AllowedNumericObservation], list[ForbiddenClaim]]:
        return extract_numeric_observations(evidence)

    @staticmethod
    def _fingerprint(**payload: object) -> str:
        canonical = json.dumps(payload, default=lambda value: value.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def extract_numeric_observations(
    evidence: list[EvidenceItem],
) -> tuple[list[AllowedNumericObservation], list[ForbiddenClaim]]:
    """One numeric extractor for the V1 packet builder and the V2 packet."""
    observations: list[AllowedNumericObservation] = []
    forbidden: list[ForbiddenClaim] = []
    for item in evidence:
        mentions = iter_numeric_mentions(item.quote_or_summary)
        covered_spans = [span for _, _, span in mentions]
        for value, unit, span in mentions:
            observations.append(AllowedNumericObservation(
                value=value,
                unit=unit,
                context=_numeric_context(
                    item.quote_or_summary,
                    span=span,
                ),
                sample_or_version=(
                    value if unit in {"year", "version"} else None
                ),
                evidence_ids=[item.id],
            ))
        for match in _NUMBER_TOKEN_RE.finditer(item.quote_or_summary):
            if any(
                start <= match.start() and match.end() <= end
                for start, end in covered_spans
            ):
                continue
            forbidden.append(ForbiddenClaim(
                topic=match.group(0),
                reason="numeric observation lacks an explicit reliable unit",
                evidence_ids=[item.id],
            ))
    return observations, forbidden
