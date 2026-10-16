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
    """Write one PAPER row per verified field and return a copy with evidence_index set."""
    index: dict[str, str] = {}
    for card in result.cards:
        material = _material(result, card.paper_key)
        for name in _FIELDS:
            field = getattr(card, name)
            if field is None or not field.verified:
                continue
            locator = f"card#{name}"
            quote = f"{field.text}\n> {field.quote}"[:2000]
            index[f"{card.paper_key}#{locator}"] = _add(
                evidence_service,
                task_id=task_id,
                source_uri=card.url,
                locator=locator,
                quote=quote,
                material=material,
            )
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
            )
    return result.model_copy(update={"evidence_index": index})


def _material(result: PaperScoutResult, paper_key: str) -> MaterialType:
    origins = [pick.origin for pick in result.picks if pick.paper_key == paper_key]
    if "repo_citation" in origins:
        return MaterialType.OFFICIAL_REPO_PAPER
    return MaterialType.BACKGROUND_REFERENCE


def _add(evidence_service, *, task_id: str, source_uri: str, locator: str, quote: str, material: MaterialType) -> str:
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
    )
    return evidence_service.add(item)
