"""Register verified paper-card fields as evidence. Unverified text stays off the ledger."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from mo_api.models.enums import EvidenceStrength, MaterialType, SourceType
from mo_api.models.evidence import EvidenceItem
from mo_api.models.paper import PaperScoutResult

_FIELDS = ("problem", "method", "rationale", "setup", "limitations")
_CONSUMER = "paper_scout"


def record_paper_evidence(evidence_service, task_id: str, result: PaperScoutResult) -> PaperScoutResult:
    """Write one PAPER row per verified field and return a copy with evidence_index set.

    Every row carries the paper's identity (role, model, dataset, and the repo only when the paper
    is that repo's own paper) so later steps never have to guess whose number it is.
    """
    index: dict[str, str] = {}
    for card in result.cards:
        material = _material(result, card.paper_key)
        role, repo_url = _identity(result, card.paper_key)
        base = {
            "paper_scoped": True,
            "paper_title": card.title[:200],
            "paper_role": role,
            "repo_url": repo_url,
        }
        for name in _FIELDS:
            field = getattr(card, name)
            if field is None or not field.verified:
                continue
            locator = f"card#{name}"
            quote = (f"{field.text}\n> {field.quote}" if field.text else field.quote)[:2000]
            index[f"{card.paper_key}#{locator}"] = _add(
                evidence_service,
                task_id=task_id,
                source_uri=card.url,
                locator=locator,
                quote=quote,
                material=material,
                meta={**base, "model": card.evaluated_model or None, "dataset": card.dataset or None},
            )
        if card.fulltext_kind == "abstract_only" or card.status == "template":
            continue  # abstract-only papers can be shown but never supply numbers
        for number_index, number in enumerate(card.key_numbers):
            if not number.verified:
                continue
            locator = f"card#number-{number_index}"
            quote = f"{number.metric} {number.value}\n> {number.quote}"[:2000]
            index[f"{card.paper_key}#{locator}"] = _add(
                evidence_service,
                task_id=task_id,
                source_uri=card.url,
                locator=locator,
                quote=quote,
                material=material,
                meta={
                    **base,
                    "model": number.model or card.evaluated_model or None,
                    "dataset": number.dataset or None,
                    "metric": number.metric or None,
                    "setting": number.setting or None,
                },
            )
    return result.model_copy(update={"evidence_index": index})


def _identity(result: PaperScoutResult, paper_key: str) -> tuple[str, str | None]:
    """(role, repo_url). The repo is named only for the repo's own (original, cited) paper."""
    order = ("original", "survey", "benchmark", "application", "related")
    picks = [pick for pick in result.picks if pick.paper_key == paper_key]
    if not picks:
        return "related", None
    picks.sort(key=lambda pick: order.index(pick.role) if pick.role in order else 9)
    best = picks[0]
    if best.role == "original" and best.origin == "repo_citation":
        return best.role, best.repo_url
    return best.role, None


def _material(result: PaperScoutResult, paper_key: str) -> MaterialType:
    origins = [pick.origin for pick in result.picks if pick.paper_key == paper_key]
    if "repo_citation" in origins:
        return MaterialType.OFFICIAL_REPO_PAPER
    return MaterialType.BACKGROUND_REFERENCE


def _add(
    evidence_service, *, task_id: str, source_uri: str, locator: str, quote: str, material: MaterialType, meta: dict
) -> str:
    item = EvidenceItem(
        id=uuid4().hex,
        task_id=task_id,
        source_type=SourceType.PAPER,
        source_uri=source_uri,
        locator=locator,
        quote_or_summary=quote,
        strength=EvidenceStrength.MEDIUM,
        material_type=material,
        used_by=[_CONSUMER],
        created_at=datetime.now(timezone.utc),
        **meta,
    )
    return evidence_service.add(item)
