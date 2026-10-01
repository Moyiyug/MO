"""Targeted regeneration closure. A computed closure is not execution approval."""

from __future__ import annotations

from ..models.report_v3 import CANONICAL_SECTION_KEYS
from ..models.research_artifact import ArtifactType
from ..services.report_v3_renderer import SECTION_ARTIFACT_OWNER

STYLE_ONLY_CATEGORIES = frozenset({"repetition"})
CLOSURE_CATEGORIES = frozenset({"accuracy", "evidence_boundary", "depth", "examples"})
_COMPARISON_CONSUMERS = frozenset({"method_comparison", "conclusion", "decision_path"})


_COMPARISON_FIELDS = frozenset({
    "comparison",
    "method_assessment.comparisons",
    "comparisons",
})


def criterion_comparison_support_ids(entries) -> tuple[str, ...]:
    """Comparison supports are axis-bearing entries, not every claim."""
    return tuple(
        entry.support_id
        for entry in entries
        if getattr(entry, "criterion_id", None)
    )


def plan_targeted_regeneration(
    *,
    target_section: str | None,
    feedback_category: str | None,
    changed_support_ids: tuple[str, ...] = (),
    comparison_support_ids: tuple[str, ...] = (),
    changed_fields: tuple[str, ...] = (),
    support_entries: tuple = (),
) -> dict[str, object]:
    """Return disjoint rewrite, revalidate, and reuse section sets."""
    sections = list(CANONICAL_SECTION_KEYS)
    if feedback_category in {None, ""}:
        return _unclear()
    owner = SECTION_ARTIFACT_OWNER.get(target_section or "")
    if target_section not in sections:
        target_section = None
    if feedback_category == "structure":
        rewrite = (target_section,) if target_section else tuple(sections)
        revalidate = tuple(key for key in sections if key not in rewrite)
        return _plan(owner, rewrite, revalidate, (), ("outline",))
    if feedback_category in STYLE_ONLY_CATEGORIES and not changed_support_ids:
        rewrite = (target_section,) if target_section else ()
        reuse = tuple(key for key in sections if key not in rewrite)
        return _plan(owner, rewrite, (), reuse, ())
    if feedback_category in CLOSURE_CATEGORIES or changed_support_ids or changed_fields:
        rewrite_set = {target_section} if target_section else set()
        field_hits_comparison = any(
            field in _COMPARISON_FIELDS or field.endswith("comparisons")
            for field in changed_fields
        )
        if support_entries:
            linked_comparison = bool(
                set(changed_support_ids) & set(criterion_comparison_support_ids(support_entries))
            )
        else:
            linked_comparison = bool(
                changed_support_ids
                and comparison_support_ids
                and set(changed_support_ids) & set(comparison_support_ids)
            )
        if (
            linked_comparison
            or target_section == "method_comparison"
            or field_hits_comparison
        ):
            rewrite_set.update(_COMPARISON_CONSUMERS)
        rewrite = tuple(key for key in sections if key in rewrite_set)
        revalidate = tuple(
            key for key in ("conclusion", "decision_path") if key not in rewrite
        )
        reuse = tuple(key for key in sections if key not in rewrite and key not in revalidate)
        return _plan(owner, rewrite, revalidate, reuse, ())
    return _unclear()


def assemble_regenerated_sections(
    previous: dict[str, str],
    rewritten: dict[str, str],
    reuse_sections: tuple[str, ...],
) -> dict[str, str]:
    """Unchanged reuse sections keep their exact previous bytes."""
    assembled = dict(previous)
    for key, text in rewritten.items():
        if key not in reuse_sections:
            assembled[key] = text
    for key in reuse_sections:
        assembled[key] = previous[key]
    return assembled


def _plan(owner, rewrite, revalidate, reuse, extra) -> dict[str, object]:
    return {
        "owner_artifact_type": owner,
        "rewrite_sections": rewrite,
        "revalidate_sections": revalidate,
        "reuse_sections": reuse,
        "extra_checks": extra,
        "artifact_types_to_rebuild": (owner,) if isinstance(owner, ArtifactType) else (),
    }


def _unclear() -> dict[str, object]:
    return {
        "owner_artifact_type": None,
        "rewrite_sections": (),
        "revalidate_sections": tuple(CANONICAL_SECTION_KEYS),
        "reuse_sections": (),
        "extra_checks": ("clarify",),
        "artifact_types_to_rebuild": (),
    }
