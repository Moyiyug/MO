"""One-way, read-only projection from Report V3 to the legacy Report model."""

from __future__ import annotations

from ..models.enums import ClaimLabel
from ..models.report import Report, ReportSection
from ..models.report_v3 import ReportQualityEvaluation, ReportSnapshot


class ReportV3CompatibilityMapper:
    def to_legacy(
        self,
        snapshot: ReportSnapshot,
        evaluation: ReportQualityEvaluation,
    ) -> Report:
        sections = [
            ReportSection(
                key=section.key,
                title=section.title,
                markdown=section.markdown,
                claims=list(section.claims),
                is_pending=any(claim.label is ClaimLabel.PENDING for claim in section.claims),
                evidence_ids=list(section.evidence_ids),
            )
            for section in snapshot.sections
        ]
        pending_warnings = [*snapshot.pending_warnings, *snapshot.dependency_warnings]
        pending_warnings.extend(issue.message for issue in evaluation.blocking_issues)
        pending_warnings.extend(evaluation.evaluator_warnings)
        return Report(
            id=snapshot.id,
            task_id=snapshot.task_id,
            sections=sections,
            pending_warnings=list(dict.fromkeys(pending_warnings)),
            generated_at=snapshot.created_at,
            markdown=snapshot.markdown,
            report_version="v3",
            source_snapshot_version=snapshot.version,
            quality_evaluation_id=evaluation.id,
        )
