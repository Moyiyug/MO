"""Pure projection of reviewed reader-report drafts into Report V3 snapshots."""

from __future__ import annotations

import html
import math
import re
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Mapping
from urllib.parse import quote

from ..models.enums import OutputLanguage
from ..models.mechanism import MechanismExplainer
from ..models.paper import PaperScoutResult
from ..models.method_comparison import MethodComparisonTable
from ..models.reader_report import NarrativeSectionDraft, ReaderReportOutline
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ArtifactReference,
    CanonicalSectionKey,
    ReportConclusionStatus,
    ReportSectionV3,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from ..models.research_artifact import ArtifactType, ResearchArtifact
from .mechanism_render import render_mechanism_markdown
from .paper_render import render_papers_markdown

_BEFORE_LANDSCAPE = frozenset({"conclusion", "problem_framing"})
from .method_comparison_render import render_comparison_markdown
from .report_context import source_fingerprint
from .report_v3_renderer import SECTION_ARTIFACT_OWNER


_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
_WHITESPACE_RE = re.compile(r"\s+")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_GFM_SPECIAL_RE = re.compile(r"([\\`*_{}\[\]()#+\-.!|>~=])")
_UUID_RE = re.compile(
    r"(?<![0-9a-f])"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"(?![0-9a-f])",
    flags=re.IGNORECASE,
)
_HASH_ID_RE = re.compile(
    r"^(?:sha-?(?:1|224|256|384|512)|md5|hash)[:=_-][a-z0-9+/=_-]{8,}$",
    flags=re.IGNORECASE,
)
_LONG_HEX_ID_RE = re.compile(r"^(?:0x)?[0-9a-f]{16,}$", flags=re.IGNORECASE)
_STRONG_INTERNAL_PREFIX_RE = re.compile(
    r"^(?P<prefix>internal|artifact|entity|evidence|claim|snapshot|task|paragraph|"
    r"anchor|record)[-_:](?P<suffix>[a-z0-9][a-z0-9._:-]{1,})$",
    flags=re.IGNORECASE,
)
_RESERVED_IDENTIFIER_SUFFIX_MIN_LENGTH = 8
_GENERIC_SHA256_RE = re.compile(
    r"(?<![A-Za-z0-9])sha-?256\s*[:=]\s*[0-9a-f]{64}(?![A-Za-z0-9])",
    flags=re.IGNORECASE,
)
_BARE_SHA256_RE = re.compile(
    r"(?<![A-Za-z0-9])[0-9a-f]{64}(?![A-Za-z0-9])",
    flags=re.IGNORECASE,
)

_COPY = {
    "zh": {
        "navigation": "章节导航",
        "reading_time": "预计阅读时间：{minutes} 分钟",
        "conclusion_status": "结论状态：{status}",
        "status": {
            ReportConclusionStatus.SUPPORTED: "证据支持",
            ReportConclusionStatus.CONDITIONAL: "有条件成立",
            ReportConclusionStatus.INSUFFICIENT: "无法下结论",
        },
        "next_evidence": "下一步证据需求",
        "default_next_evidence": "补充能够直接回答核心问题的有效证据。",
        "teaching_examples": "帮助理解的例子",
        "misconceptions": "需要避免的误区",
        "implications": "对当前项目的启示",
        "limitations": "局限与不确定性",
        "follow_up": "后续问题",
        "evidence": "查看 {count} 条依据",
        "evidence_gap": "查看证据缺口",
    },
    "en": {
        "navigation": "Chapter navigation",
        "reading_time": "Estimated reading time: {minutes} min",
        "conclusion_status": "Conclusion status: {status}",
        "status": {
            ReportConclusionStatus.SUPPORTED: "Supported",
            ReportConclusionStatus.CONDITIONAL: "Conditional",
            ReportConclusionStatus.INSUFFICIENT: "Unable to conclude",
        },
        "next_evidence": "Next evidence needed",
        "default_next_evidence": "Add valid evidence that directly answers the central question.",
        "teaching_examples": "Examples for understanding",
        "misconceptions": "Misconceptions to avoid",
        "implications": "Implications for this project",
        "limitations": "Limitations and uncertainty",
        "follow_up": "Follow-up questions",
        "evidence": "View {count} supporting sources",
        "evidence_gap": "Review the evidence gap",
    },
}


def _looks_opaque_alphanumeric(value: str) -> bool:
    compact = re.sub(r"[^A-Za-z0-9]", "", value)
    if len(compact) < 16:
        return False
    digit_count = sum(character.isdigit() for character in compact)
    letter_count = len(compact) - digit_count
    if digit_count < 3 or letter_count < 3:
        return False
    kind_transitions = sum(
        left.isdigit() != right.isdigit()
        for left, right in zip(compact, compact[1:])
    )
    return (
        len(set(compact.casefold())) / len(compact) >= 0.6
        and kind_transitions >= 2
    )


def _looks_like_alternating_case_run(value: str) -> bool:
    compact = re.sub(r"[^A-Za-z]", "", value)
    if len(compact) < 16:
        return False
    case_transitions = sum(
        left.isupper() != right.isupper()
        for left, right in zip(compact, compact[1:])
    )
    return (
        len(set(compact.casefold())) / len(compact) >= 0.6
        and case_transitions / (len(compact) - 1) >= 0.6
    )


def _is_sensitive_identifier(value: str) -> bool:
    candidate = value.strip()
    if not candidate:
        return False
    if (
        _UUID_RE.search(candidate)
        or _HASH_ID_RE.fullmatch(candidate)
        or _LONG_HEX_ID_RE.fullmatch(candidate)
        or _looks_opaque_alphanumeric(candidate)
    ):
        return True
    prefixed = _STRONG_INTERNAL_PREFIX_RE.fullmatch(candidate)
    if prefixed is None:
        return False
    suffix = prefixed.group("suffix")
    return bool(
        len(suffix) >= _RESERVED_IDENTIFIER_SUFFIX_MIN_LENGTH
        or re.search(r"\d", suffix)
        or _UUID_RE.search(suffix)
        or _HASH_ID_RE.fullmatch(suffix)
        or _LONG_HEX_ID_RE.fullmatch(suffix)
        or _looks_opaque_alphanumeric(suffix)
        or _looks_like_alternating_case_run(suffix)
    )


def _collapse_reader_prose(value: object) -> str:
    without_controls = _CONTROL_RE.sub("", str(value))
    return _WHITESPACE_RE.sub(" ", without_controls).strip()


def _render_items(
    title: str,
    items: list[str],
    *,
    safe: Callable[[object], str],
) -> str | None:
    rendered = [safe(item) for item in items if item and item.strip()]
    if not rendered:
        return None
    return f"### {title}\n\n" + "\n".join(f"- {item}" for item in rendered)


def _visible_draft_text(
    outline: ReaderReportOutline,
    drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
    conclusion_status: ReportConclusionStatus,
) -> str:
    values: list[str] = [outline.title]
    if conclusion_status is ReportConclusionStatus.INSUFFICIENT:
        values.extend(outline.evidence_gap_summary)
    for key in CANONICAL_SECTION_KEYS:
        if key not in drafts:
            continue
        draft = drafts[key]
        values.extend(
            [
                draft.title,
                draft.lead,
                *(paragraph.text for paragraph in draft.paragraphs),
                *draft.teaching_examples,
                *draft.misconception_corrections,
                *draft.project_implications,
                *draft.limitations,
                *draft.follow_up_questions,
            ]
        )
    return "\n".join(values)


def _reading_time_minutes(text: str, language: str) -> int:
    cjk_count = len(_CJK_RE.findall(text))
    word_count = len(_WORD_RE.findall(_CJK_RE.sub(" ", text)))
    if language == "zh":
        reading_units = cjk_count + word_count
        units_per_minute = 300
    else:
        reading_units = word_count + math.ceil(cjk_count / 2)
        units_per_minute = 220
    return max(1, math.ceil(reading_units / units_per_minute))


def _collect_internal_ids(
    artifacts: Mapping[ArtifactType, ResearchArtifact],
    drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
) -> set[str]:
    identifiers: set[str] = set()

    def visit(value: object, *, identifier_field: bool = False) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                normalized = str(key).lower()
                visit(
                    item,
                    identifier_field=(
                        normalized == "id"
                        or normalized in {
                            "fingerprint",
                            "source_fingerprint",
                            "hash",
                            "content_hash",
                        }
                        or normalized.endswith("_id")
                        or normalized.endswith("_ids")
                    ),
                )
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                visit(item, identifier_field=identifier_field)
        elif (
            identifier_field
            and isinstance(value, str)
            and _is_sensitive_identifier(value)
        ):
            identifiers.add(value)

    for artifact in artifacts.values():
        visit(artifact.model_dump(mode="python"))
    for draft in drafts.values():
        identifiers.update(
            paragraph.anchor
            for paragraph in draft.paragraphs
            if _is_sensitive_identifier(paragraph.anchor)
        )
        for anchor in draft.claim_anchors:
            if _is_sensitive_identifier(anchor.claim_id):
                identifiers.add(anchor.claim_id)
            identifiers.update(
                evidence_id
                for evidence_id in anchor.evidence_ids
                if _is_sensitive_identifier(evidence_id)
            )
    return identifiers


def _comparison_evidence_ids(table: MethodComparisonTable) -> list[str]:
    identifiers: list[str] = []
    for row in table.rows:
        for cell in row.cells:
            identifiers.extend(cell.evidence_ids)
    for conflict in table.conflicts:
        identifiers.extend(conflict.left_evidence_ids)
        identifiers.extend(conflict.right_evidence_ids)
    for scenario in table.scenarios:
        identifiers.extend(scenario.evidence_ids)
    return identifiers


def _redact_internal_ids(
    value: object,
    *,
    identifiers: set[str],
    replacement: str,
) -> str:
    text = str(value)
    for identifier in sorted(identifiers, key=len, reverse=True):
        pattern = re.compile(
            rf"(?<![A-Za-z0-9_-]){re.escape(identifier)}(?![A-Za-z0-9_-])",
            flags=re.IGNORECASE | re.UNICODE,
        )
        text = pattern.sub(replacement, text)
    text = _UUID_RE.sub(replacement, text)
    text = _GENERIC_SHA256_RE.sub(replacement, text)
    return _BARE_SHA256_RE.sub(replacement, text)


def _quick_read_lines(quick_read, *, language: str, safe) -> list[str]:
    """write_first "速读" block: TL;DR, key takeaways, decision guide, glossary."""
    if not quick_read:
        return []
    zh = language == "zh"
    lines: list[str] = ["", f"## {'速读' if zh else 'Quick read'}"]
    tldr = str(quick_read.get("tldr") or "").strip()
    if tldr:
        lines += ["", f"**{'一句话结论' if zh else 'TL;DR'}：** {safe(tldr)}"]
    takeaways = [str(t) for t in quick_read.get("key_takeaways") or [] if str(t).strip()]
    if takeaways:
        lines += ["", f"**{'关键要点' if zh else 'Key takeaways'}**", ""]
        lines += [f"- {safe(t)}" for t in takeaways]
    guide = [g for g in quick_read.get("decision_guide") or [] if isinstance(g, Mapping)]
    if guide:
        head = ("如果你的情况是", "建议选择", "理由") if zh else ("If your situation is", "Choose", "Why")
        lines += ["", f"**{'怎么选' if zh else 'Decision guide'}**", "",
                  f"| {head[0]} | {head[1]} | {head[2]} |", "|---|---|---|"]
        lines += [
            f"| {safe(g.get('scenario', ''))} | {safe(g.get('choice', ''))} | {safe(g.get('why', ''))} |"
            for g in guide
        ]
    glossary = [g for g in quick_read.get("glossary") or [] if isinstance(g, Mapping)]
    if glossary:
        lines += ["", f"**{'术语表' if zh else 'Glossary'}**", ""]
        lines += [f"- **{safe(g.get('term', ''))}**：{safe(g.get('definition', ''))}" for g in glossary]
    external = [g for g in quick_read.get("external_benchmarks") or [] if isinstance(g, Mapping)]
    if external:  # slot flow, optional backfill: never part of the evidence ledger
        lines += ["", f"**{'外部基准参考（自动抓取，未经 MO 核验）' if zh else 'External benchmarks (auto-fetched, not verified by MO)'}**", ""]
        lines += [
            f"- {safe(g.get('setting', ''))}：Recall {safe(g.get('recall', ''))}，QPS {safe(g.get('qps', ''))}（{safe(g.get('source_url', ''))}）"
            for g in external
        ]
    return lines if len(lines) > 2 else []


class ReaderReadyReportRenderer:
    renderer_name = "reader-ready-report"
    renderer_version = "1.0"

    def render(
        self,
        *,
        task_id: str,
        template: str,
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        outline: ReaderReportOutline,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        conclusion_status: ReportConclusionStatus,
        section_evidence_counts: Mapping[CanonicalSectionKey, int],
        generation_provenance: ReportSnapshotProvenance,
        comparison_table: MethodComparisonTable | None = None,
        reader_refs: Mapping[str, str] | None = None,
        quick_read: Mapping[str, object] | None = None,
        mechanism: MechanismExplainer | None = None,
        papers: PaperScoutResult | None = None,
        hidden_sections: Sequence[str] = (),
    ) -> ReportSnapshot:
        hidden = set(hidden_sections or ())
        visible = [key for key in CANONICAL_SECTION_KEYS if key not in hidden]
        number = {key: index for index, key in enumerate(visible, start=1)}
        self._validate_inputs(
            task_id=task_id,
            artifacts=artifacts,
            outline=outline,
            drafts=drafts,
            section_evidence_counts=section_evidence_counts,
        )
        language = outline.language
        copy = _COPY[language]
        internal_ids = _collect_internal_ids(artifacts, drafts)
        hidden_id_copy = (
            "内部标识已隐藏" if language == "zh" else "internal identifier hidden"
        )

        def reader_text(value: object) -> str:
            return _redact_internal_ids(
                _collapse_reader_prose(value),
                identifiers=internal_ids,
                replacement=hidden_id_copy,
            )

        def plain(value: object) -> str:
            return html.escape(reader_text(value), quote=False)

        def safe(value: object) -> str:
            return _GFM_SPECIAL_RE.sub(lambda match: f"\\{match.group(1)}", plain(value))

        encoded_task_id = quote(task_id, safe="")
        minutes = _reading_time_minutes(
            reader_text(_visible_draft_text(
                outline, {k: v for k, v in drafts.items() if k not in hidden}, conclusion_status)),
            language,
        )

        navigation_lines = [
            (
                f"{index}. [{safe(drafts[key].title)}]"
                f"(/tasks/{encoded_task_id}/report/{key})"
            )
            for index, key in enumerate(visible, start=1)
        ]
        introduction = [
            f"# {safe(outline.title)}",
            "",
            copy["reading_time"].format(minutes=minutes),
            "",
        ]
        # the article header already shows the status badge; the body repeats it only when it is a
        # warning (insufficient evidence)
        if conclusion_status is ReportConclusionStatus.INSUFFICIENT:
            introduction.append(
                f"**{copy['conclusion_status'].format(status=copy['status'][conclusion_status])}**")
        pending_warnings: list[str] = []
        if conclusion_status is ReportConclusionStatus.INSUFFICIENT:
            evidence_needs = [
                item for item in outline.evidence_gap_summary if item and item.strip()
            ] or [copy["default_next_evidence"]]
            introduction.extend(
                [
                    "",
                    f"## {copy['next_evidence']}",
                    "",
                    *[f"- {safe(item)}" for item in evidence_needs],
                ]
            )
            pending_warnings.extend(
                f"{copy['status'][conclusion_status]}：{item}"
                if language == "zh"
                else f"{copy['status'][conclusion_status]}: {item}"
                for item in evidence_needs
            )
        introduction.extend(_quick_read_lines(quick_read, language=language, safe=safe))
        introduction.extend(
            ["", f"## {copy['navigation']}", "", *navigation_lines]
        )

        sections: list[ReportSectionV3] = []
        papers_markdown: str | None = None
        mechanism_markdown: str | None = None
        for key in CANONICAL_SECTION_KEYS:
            index = number.get(key, 0)
            draft = drafts[key]
            owner = SECTION_ARTIFACT_OWNER[key]
            artifact = artifacts[owner]
            count = section_evidence_counts[key]
            evidence_label = (
                copy["evidence"].format(count=count)
                if count
                else copy["evidence_gap"]
            )
            evidence_link = (
                f"[{evidence_label}]"
                f"(/tasks/{encoded_task_id}/evidence?section={key})"
            )
            section_parts = [
                f"## {index}. {safe(draft.title)}",
                "",
                safe(draft.lead),
            ]
            if key == "method_comparison" and comparison_table is not None:
                section_parts.extend([
                    "",
                    render_comparison_markdown(
                        comparison_table,
                        reader_ref=reader_refs or {},
                        safe=safe,
                    ),
                ])
            for paragraph in draft.paragraphs:
                section_parts.extend(["", safe(paragraph.text)])
            for heading, items in (
                (copy["teaching_examples"], draft.teaching_examples),
                (copy["misconceptions"], draft.misconception_corrections),
                (copy["implications"], draft.project_implications),
                (copy["limitations"], draft.limitations),
                (copy["follow_up"], draft.follow_up_questions),
            ):
                rendered_items = _render_items(heading, items, safe=safe)
                if rendered_items is not None:
                    section_parts.extend(["", rendered_items])
            section_parts.extend(["", evidence_link])
            section_markdown = "\n".join(section_parts).strip()
            if key == "research_landscape" and papers is not None:
                papers_markdown = render_papers_markdown(papers, safe, reader_refs or {})
            if key == "research_landscape" and mechanism is not None:
                mechanism_markdown = render_mechanism_markdown(mechanism, safe=safe)
            claims = [
                claim.model_copy(update={"claim": plain(claim.claim)})
                for claim in artifact.claims
            ]
            evidence_ids = list(
                dict.fromkeys(
                    [
                        *artifact.evidence_ids,
                        *(item for claim in claims for item in claim.evidence_ids),
                        *(
                            item
                            for anchor in draft.claim_anchors
                            for item in anchor.evidence_ids
                        ),
                    ]
                )
            )
            if key == "method_comparison" and comparison_table is not None:
                evidence_ids = list(
                    dict.fromkeys(
                        [*evidence_ids, *_comparison_evidence_ids(comparison_table)]
                    )
                )
            sections.append(
                ReportSectionV3(
                    key=key,
                    title=plain(draft.title),
                    markdown=section_markdown,
                    primary_artifact_type=owner,
                    claims=claims,
                    evidence_ids=evidence_ids,
                    warnings=[plain(warning) for warning in artifact.provenance.warnings],
                    comparison_table=(
                        comparison_table if key == "method_comparison" else None
                    ),
                    hidden=key in hidden,
                )
            )

        fingerprint_payload = {
            "task_id": task_id,
            "template": template,
            "artifacts": {
                artifact_type.value: artifacts[artifact_type].model_dump(mode="json")
                for artifact_type in ArtifactType
            },
            "outline": outline.model_dump(mode="json"),
            "drafts": {
                key: drafts[key].model_dump(mode="json")
                for key in CANONICAL_SECTION_KEYS
            },
            "conclusion_status": conclusion_status.value,
            "section_evidence_counts": {
                key: section_evidence_counts[key] for key in CANONICAL_SECTION_KEYS
            },
            "generation_provenance": generation_provenance.model_dump(mode="json"),
        }
        provenance = generation_provenance.model_copy(
            update={
                "renderer_name": self.renderer_name,
                "renderer_version": self.renderer_version,
                "source_fingerprint": source_fingerprint(fingerprint_payload),
            }
        )
        markdown_blocks = ["\n".join(introduction).strip()]
        extras = [block for block in (papers_markdown, mechanism_markdown) if block]
        for section in sections:
            if section.hidden:
                continue
            if extras and section.key not in _BEFORE_LANDSCAPE and section.key != "research_landscape":
                markdown_blocks.extend(extras)  # landscape folded away: papers sit where it was
                extras = []
            markdown_blocks.append(section.markdown)
            if section.key == "research_landscape":
                markdown_blocks.extend(extras)
                extras = []
        markdown_blocks.extend(extras)
        markdown = "\n\n".join(markdown_blocks)
        dependency_warnings = [
            warning
            for artifact in artifacts.values()
            for warning in artifact.provenance.warnings
        ]
        return ReportSnapshot(
            id=uuid.uuid4().hex,
            task_id=task_id,
            version=1,
            report_template=template,
            artifact_references=[
                ArtifactReference(
                    artifact_type=artifact_type,
                    artifact_id=artifacts[artifact_type].id,
                    version=artifacts[artifact_type].version,
                )
                for artifact_type in ArtifactType
            ],
            sections=sections,
            markdown=markdown,
            pending_warnings=list(
                dict.fromkeys(plain(warning) for warning in pending_warnings)
            ),
            dependency_warnings=list(
                dict.fromkeys(plain(warning) for warning in dependency_warnings)
            ),
            status=ReportSnapshotStatus.DRAFT,
            provenance=provenance,
            created_at=datetime.now(timezone.utc),
            conclusion_status=conclusion_status,
            reading_time_minutes=minutes,
            narrative_workflow_version=generation_provenance.renderer_version,
            reader_ready=True,
            output_language=OutputLanguage(language),
            mechanism=mechanism,
            papers=papers,
        )

    @staticmethod
    def _validate_inputs(
        *,
        task_id: str,
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        outline: ReaderReportOutline,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        section_evidence_counts: Mapping[CanonicalSectionKey, int],
    ) -> None:
        expected_artifacts = set(ArtifactType)
        if set(artifacts) != expected_artifacts:
            raise ValueError("artifacts must contain the exact canonical artifact set")
        for artifact_type in ArtifactType:
            artifact = artifacts[artifact_type]
            if artifact.artifact_type is not artifact_type:
                raise ValueError("artifact mapping key must match artifact type")
            if artifact.task_id != task_id:
                raise ValueError("artifact task must match the rendered task")

        expected_sections = set(CANONICAL_SECTION_KEYS)
        if set(drafts) != expected_sections:
            raise ValueError("drafts must contain the exact canonical section set")
        if set(section_evidence_counts) != expected_sections:
            raise ValueError(
                "section evidence counts must contain the exact canonical section set"
            )
        for key in CANONICAL_SECTION_KEYS:
            if drafts[key].section_key != key:
                raise ValueError("draft mapping key must match draft section key")
            count = section_evidence_counts[key]
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("section evidence counts must be non-negative integers")

        if [plan.section_key for plan in outline.chapter_plans] != list(
            CANONICAL_SECTION_KEYS
        ):
            raise ValueError("outline must use canonical section order")
