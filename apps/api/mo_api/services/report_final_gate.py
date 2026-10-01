"""Publish the current candidate. Historical draft findings stay auditable."""

from __future__ import annotations

from ..services.artifact_validation import ValidationIssue


def historical_draft_field(field: str | None) -> bool:
    text = field or ""
    return text == "drafts" or text.startswith("drafts.")


def current_publish_blockers(issues: list[ValidationIssue]) -> list[ValidationIssue]:
    """Blockers for the candidate being published, not the obsolete draft."""
    return [
        issue
        for issue in issues
        if issue.blocking and not historical_draft_field(issue.field)
    ]


def historical_audit_issues(issues: list[ValidationIssue]) -> list[ValidationIssue]:
    return [issue for issue in issues if historical_draft_field(issue.field)]
