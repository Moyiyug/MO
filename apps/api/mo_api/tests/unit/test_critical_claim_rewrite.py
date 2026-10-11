from __future__ import annotations

from types import SimpleNamespace

from mo_api.services.critical_claim_rewrite import (
    CriticalRewriteResponse,
    acceptable,
    rewrite_targets,
)

EVIDENCE = ["LuceneHnsw(n_cands=100) 0.953 2237.429 on sift-128-euclidean"]


def _claim(key, criticality="critical", kind="claim"):
    return SimpleNamespace(claim_key=key, criticality=criticality, kind=kind, section_key="conclusion", text=key)


def test_targets_are_critical_unsupported_narrative_claims_only():
    claims = [_claim("a"), _claim("b"), _claim("c", criticality="non_critical"), _claim("d", kind="table_scenario"), _claim("e")]
    verdicts = {"a": "insufficient", "b": "supported", "c": "insufficient", "d": "contradicted", "e": "contradicted"}
    assert [c.claim_key for c in rewrite_targets(claims, verdicts)] == ["a", "e"]


def test_rewrite_may_not_invent_numbers_or_add_sentences():
    old = "hnswlib 召回率达 0.953。"
    assert not acceptable(old, "hnswlib 召回率达 0.99。", EVIDENCE)
    assert not acceptable(old, "现有资料未报告。另外它很快。", EVIDENCE)
    assert not acceptable(old, old, EVIDENCE)
    assert acceptable(old, "现有资料未报告 hnswlib 在 sift-128 上的召回率。", EVIDENCE)


def test_response_actions_are_closed():
    parsed = CriticalRewriteResponse.model_validate({"items": [{"index": 0, "action": "not_reported", "text": "现有资料未报告。"}]})
    assert parsed.items[0].action == "not_reported"
