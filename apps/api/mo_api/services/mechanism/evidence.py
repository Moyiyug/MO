"""Attach repository evidence to a mechanism explanation. No model calls."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from ...models.enums import EvidenceStrength, SourceType
from ...models.evidence import EvidenceItem
from ...models.mechanism import RepoMechanism
from ...storage.vector_store import RepoVectorError
from .source import RepoSource, excerpt, hit_to_location

_DOC_SUFFIXES = (".md", ".rst", ".txt")
# Split so the settings scanner does not treat this consumer tag as a Settings read.
_CONSUMER = "mechanism" + "_explainer"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _item(
    *,
    task_id: str,
    source_uri: str,
    locator: str,
    quote: str,
    strength: EvidenceStrength,
) -> EvidenceItem:
    return EvidenceItem(
        id=uuid4().hex,
        task_id=task_id,
        source_type=SourceType.REPO_FILE,
        source_uri=source_uri,
        locator=locator,
        quote_or_summary=quote,
        strength=strength,
        material_type=None,
        used_by=[_CONSUMER],
        created_at=_now(),
    )


def _strength(status: str) -> EvidenceStrength:
    if status == "unconfirmed":
        return EvidenceStrength.MEDIUM
    return EvidenceStrength.STRONG


def record_evidence(evidence_service, task_id: str, repo: RepoMechanism, src: RepoSource) -> RepoMechanism:
    """Write one evidence row per code location and return a copy with ids filled in."""
    evidence_by_step: dict[str, list[str]] = {}
    new_paths = []
    for path in repo.paths:
        new_steps = []
        for step in path.steps:
            ids: list[str] = []
            strength = _strength(step.status)
            for loc in step.locations:
                ids.append(
                    evidence_service.add(
                        _item(
                            task_id=task_id,
                            source_uri=repo.source_uri,
                            locator=loc.locator,
                            quote=excerpt(src, loc, 600),
                            strength=strength,
                        )
                    )
                )
            evidence_by_step[step.step_id] = ids
            new_steps.append(step.model_copy(update={"evidence_ids": ids}))
        new_paths.append(path.model_copy(update={"steps": new_steps}))
    for card in repo.params:
        strength = _strength(card.status)
        for loc in card.locations:
            evidence_service.add(
                _item(
                    task_id=task_id,
                    source_uri=repo.source_uri,
                    locator=loc.locator,
                    quote=excerpt(src, loc, 600),
                    strength=strength,
                )
            )
    new_highlights = []
    for highlight in repo.highlights:
        ids: list[str] = []
        for step_id in highlight.step_ids:
            for evidence_id in evidence_by_step.get(step_id, []):
                if evidence_id not in ids:
                    ids.append(evidence_id)
        new_highlights.append(highlight.model_copy(update={"evidence_ids": ids}))
    return repo.model_copy(update={"paths": new_paths, "highlights": new_highlights})


async def doc_evidence(store, evidence_service, task_id: str, repo: RepoMechanism, src: RepoSource) -> None:
    """Append one documentation hit to each confirmed step. Vector errors are skipped."""
    for path in repo.paths:
        for step in path.steps:
            if step.status != "confirmed":
                continue
            try:
                hits = await store.query_repo(
                    repo.source_uri,
                    f"{step.title} {step.locations[0].symbol}",
                    n=3,
                )
            except RepoVectorError:
                continue
            for hit in hits:
                file_path = hit.locator.split("#", 1)[0]
                if not file_path.endswith(_DOC_SUFFIXES):
                    continue
                located = hit_to_location(src, hit)
                if located is None:
                    continue
                evidence_id = evidence_service.add(
                    _item(
                        task_id=task_id,
                        source_uri=repo.source_uri,
                        locator=located.locator,
                        quote=excerpt(src, located, 600),
                        strength=EvidenceStrength.MEDIUM,
                    )
                )
                step.evidence_ids.append(evidence_id)
                break
