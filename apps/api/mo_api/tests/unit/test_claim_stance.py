from dataclasses import replace

from mo_api.models.reader_report import ClaimStanceResponse
from mo_api.services.claim_stance import apply_stance_judgments, model_payload, stance_pairs
from mo_api.services.evidence_ledger import LedgerClaim, LedgerLink, summarize


def _claim(key: str, critical: bool) -> LedgerClaim:
    return LedgerClaim(
        claim_key=key, section_key=key.split(":")[0], sentence_id=key.split(":")[1],
        block_id="lead", ordinal=0, text=f"text of {key}", text_hash="sha256:" + "0" * 64,
        kind="claim", criticality="critical" if critical else "non_critical",
        support_claim_ids=("c1",),
    )


CLAIMS = [_claim("method_comparison:aaaaaaaaaaaa", False), _claim("conclusion:bbbbbbbbbbbb", True)]
LINKS = [
    LedgerLink("method_comparison:aaaaaaaaaaaa", "e1", "c1", "support"),
    LedgerLink("conclusion:bbbbbbbbbbbb", "e2", "c1", "support"),
    LedgerLink("conclusion:bbbbbbbbbbbb", "e-missing", "c1", "support"),
]
TEXT = {"e1": "evidence one", "e2": "evidence two " * 200}


def test_pairs_put_critical_first_cap_and_truncate():
    pairs = stance_pairs(CLAIMS, LINKS, TEXT)
    assert [p["claim_key"] for p in pairs] == ["conclusion:bbbbbbbbbbbb", "method_comparison:aaaaaaaaaaaa"]
    assert len(pairs[0]["evidence"]) == 1200
    assert stance_pairs(CLAIMS, LINKS, TEXT, max_pairs=1)[0]["pair_index"] == 0
    assert len(stance_pairs(CLAIMS, LINKS, TEXT, max_pairs=1)) == 1


def test_model_payload_hides_server_ids():
    payload = model_payload(stance_pairs(CLAIMS, LINKS, TEXT))
    assert set(payload["pairs"][0]) == {"pair_index", "claim", "evidence"}


def test_lenient_response_keeps_valid_items():
    response = ClaimStanceResponse.model_validate(
        {"judgments": [
            {"pair_index": 0, "label": "refutes", "confidence": 0.9},
            {"pair_index": 1, "label": "maybe", "confidence": 0.9},
            {"pair_index": "1", "label": "supports", "confidence": 0.9},
        ]}
    )
    assert [j.pair_index for j in response.judgments] == [0]
    assert response._rejected == ["1:literal_error", "2:int_type"]


def test_apply_judgments_and_summary():
    pairs = stance_pairs(CLAIMS, LINKS, TEXT)
    response = ClaimStanceResponse.model_validate(
        {"judgments": [
            {"pair_index": 0, "label": "supports", "confidence": 0.8},
            {"pair_index": 1, "label": "refutes", "confidence": 0.7},
            {"pair_index": 99, "label": "supports", "confidence": 1.0},
        ]}
    )
    judged = apply_stance_judgments(LINKS, pairs, response, judge="llm:test:v1")
    assert [(l.stance, l.judge) for l in judged] == [
        ("refutes", "llm:test:v1"), ("supports", "llm:test:v1"), ("unverified", None),
    ]
    verdicts, summary = summarize(CLAIMS, judged)
    assert verdicts == {
        "method_comparison:aaaaaaaaaaaa": "contradicted",
        "conclusion:bbbbbbbbbbbb": "supported",
    }
    assert summary.level == "reader_ready_with_gaps"


def test_per_claim_pairs_join_evidence_and_apply_to_every_link():
    from mo_api.services.evidence_ledger import LedgerLink
    claim = CLAIMS[0]
    links = [replace(LINKS[0], claim_key=claim.claim_key, evidence_id="E1"),
             replace(LINKS[0], claim_key=claim.claim_key, evidence_id="E2")]
    pairs = stance_pairs([claim], links, {"E1": "annoy 采用 Apache License。", "E2": "hnswlib 采用 Apache License。"}, per_claim=True)
    assert len(pairs) == 1 and "[来源1]" in pairs[0]["evidence"] and "[来源2]" in pairs[0]["evidence"]
    response = ClaimStanceResponse.model_validate({"judgments": [{"pair_index": 0, "label": "supports", "confidence": 0.9}]})
    judged = apply_stance_judgments(links, pairs, response, judge="llm:t:v1")
    assert [l.stance for l in judged] == ["supports", "supports"]
    assert LedgerLink
