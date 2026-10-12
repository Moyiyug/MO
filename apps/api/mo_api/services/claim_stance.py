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
    per_claim: bool = False,
) -> list[dict[str, object]]:
    """Critical claims first, then unverified links; skip links without evidence text.

    ``per_claim``: one pair per sentence with all its evidence joined. A sentence that
    merges two facts is judged against both sources together (judging it against each
    source alone always yields "neutral", which wrongly demoted merged sentences)."""
    by_key = {claim.claim_key: claim for claim in claims}
    if per_claim:
        return _claim_pairs(by_key, links, evidence_text, max_pairs)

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


def _claim_pairs(by_key, links, evidence_text, max_pairs) -> list[dict[str, object]]:
    grouped: dict[str, list] = {}
    for link in links:
        if link.claim_key in by_key and evidence_text.get(link.evidence_id):
            grouped.setdefault(link.claim_key, []).append(link)
    order = sorted(grouped, key=lambda k: (0 if by_key[k].criticality == "critical" else 1,
                                           0 if any(l.stance == "unverified" for l in grouped[k]) else 1))
    pairs: list[dict[str, object]] = []
    for key in order[:max_pairs]:
        group = grouped[key]
        texts = list(dict.fromkeys(evidence_text[l.evidence_id] for l in group))[:3]
        budget = MAX_EVIDENCE_CHARS // max(len(texts), 1) + 200
        evidence = texts[0][:MAX_EVIDENCE_CHARS] if len(texts) == 1 else "\n".join(
            f"[来源{i + 1}] {t[:budget]}" for i, t in enumerate(texts))
        pairs.append({
            "pair_index": len(pairs),
            "claim_key": key,
            "evidence_id": group[0].evidence_id,
            "support_claim_id": group[0].support_claim_id,
            "links": [(l.claim_key, l.evidence_id, l.support_claim_id) for l in group],
            "claim": by_key[key].text,
            "evidence": evidence,
        })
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
        keys = pair.get("links") or [(pair["claim_key"], pair["evidence_id"], pair["support_claim_id"])]
        for claim_key, evidence_id, support_id in keys:
            decided.setdefault((str(claim_key), str(evidence_id), str(support_id)), (item.label, item.confidence))
    result: list[LedgerLink] = []
    for link in links:
        hit = decided.get((link.claim_key, link.evidence_id, link.support_claim_id))
        if hit is None:
            result.append(link)
        else:
            result.append(replace(link, stance=hit[0], confidence=hit[1], judge=judge))
    return result
