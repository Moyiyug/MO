"""Claim stance check (P1-18): build bounded (claim, evidence) pairs for a judge and
apply its judgments to ledger links. Pure functions; the model call lives in the
pipeline stage. 【待负责人确认 D1/D4/D8】"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from ..models.reader_report import ClaimStanceResponse
from .evidence_ledger import LedgerClaim, LedgerLink

MAX_PAIRS = 64           # D8: one call, at most 64 pairs per report
MAX_EVIDENCE_CHARS = 1200


def stance_pairs(
    claims: Sequence[LedgerClaim],
    links: Sequence[LedgerLink],
    evidence_text: Mapping[str, str],
    *,
    max_pairs: int = MAX_PAIRS,
) -> list[dict[str, object]]:
    """Critical claims first, then unverified links; skip links without evidence text."""
    by_key = {claim.claim_key: claim for claim in claims}

    def priority(link: LedgerLink) -> tuple[int, int]:
        claim = by_key[link.claim_key]
        return (0 if claim.criticality == "critical" else 1,
                0 if link.stance == "unverified" else 1)

    pairs: list[dict[str, object]] = []
    for link in sorted(links, key=priority):
        text = evidence_text.get(link.evidence_id)
        if not text or link.claim_key not in by_key:
            continue
        pairs.append(
            {
                "pair_index": len(pairs),
                "claim_key": link.claim_key,
                "evidence_id": link.evidence_id,
                "support_claim_id": link.support_claim_id,
                "claim": by_key[link.claim_key].text,
                "evidence": text[:MAX_EVIDENCE_CHARS],
            }
        )
        if len(pairs) >= max_pairs:
            break
    return pairs


def model_payload(pairs: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Only index, claim and evidence text go to the model; ids stay server-side."""
    return {
        "pairs": [
            {"pair_index": p["pair_index"], "claim": p["claim"], "evidence": p["evidence"]}
            for p in pairs
        ]
    }


def apply_stance_judgments(
    links: Sequence[LedgerLink],
    pairs: Sequence[Mapping[str, object]],
    response: ClaimStanceResponse,
    *,
    judge: str,
) -> list[LedgerLink]:
    """A model judgment overrides the grounding-review stance for that link.
    Unknown or duplicate pair_index values are ignored."""
    by_index = {int(p["pair_index"]): p for p in pairs}
    decided: dict[tuple[str, str, str], tuple[str, float]] = {}
    for item in response.judgments:
        pair = by_index.get(item.pair_index)
        if pair is None:
            continue
        key = (str(pair["claim_key"]), str(pair["evidence_id"]), str(pair["support_claim_id"]))
        decided.setdefault(key, (item.label, item.confidence))
    result: list[LedgerLink] = []
    for link in links:
        hit = decided.get((link.claim_key, link.evidence_id, link.support_claim_id))
        if hit is None:
            result.append(link)
        else:
            result.append(replace(link, stance=hit[0], confidence=hit[1], judge=judge))
    return result
