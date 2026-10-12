from mo_api.services.evidence_gate import decide_publication
from mo_api.services.evidence_ledger import LedgerClaim


def _claim(i: int, critical: bool = False) -> LedgerClaim:
    return LedgerClaim(
        claim_key=f"s:{i:012d}", section_key="method_comparison" if not critical else "conclusion",
        sentence_id=f"{i:012d}", block_id="lead", ordinal=0, text=f"t{i}",
        text_hash="sha256:" + "0" * 64, kind="claim",
        criticality="critical" if critical else "non_critical", support_claim_ids=(),
    )


CLAIMS = [_claim(0, critical=True)] + [_claim(i) for i in range(1, 10)]
ALL_OK = {c.claim_key: "supported" for c in CLAIMS}


def test_integrity_code_blocks_even_if_ledger_is_clean():
    d = decide_publication(["EVIDENCE_TASK_MISMATCH"], CLAIMS, ALL_OK, allow_gaps=True)
    assert (d.publish, d.level, d.reasons) == (False, "blocked", ("EVIDENCE_TASK_MISMATCH",))


def test_ledger_overrides_location_contract_codes_when_all_supported():
    d = decide_publication(["NARRATIVE_CLAIM_ANCHOR_INVALID"], CLAIMS, ALL_OK, allow_gaps=False)
    assert (d.publish, d.level) == (True, "reader_ready")
    assert d.adjudicated_codes == ("NARRATIVE_CLAIM_ANCHOR_INVALID",)


def test_critical_claim_not_supported_blocks():
    verdicts = {**ALL_OK, CLAIMS[0].claim_key: "insufficient"}
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True)
    assert d.reasons == ("EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED",)


def test_non_critical_gap_needs_sign_off_switch():
    verdicts = {**ALL_OK, CLAIMS[5].claim_key: "contradicted"}
    assert decide_publication([], CLAIMS, verdicts, allow_gaps=False).reasons == (
        "EVIDENCE_LEDGER_GAPS_NOT_ALLOWED",
    )
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True)
    assert (d.publish, d.level) == (True, "reader_ready_with_gaps")
    assert [g["verdict"] for g in d.gaps] == ["contradicted"]


def test_gap_ratio_cap():
    verdicts = {**ALL_OK, **{c.claim_key: "insufficient" for c in CLAIMS[1:4]}}  # 3/10
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True, max_gap_ratio=0.25)
    assert d.reasons == ("EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED",)
    d = decide_publication([], CLAIMS, verdicts, allow_gaps=True, max_gap_ratio=0.40)
    assert (d.publish, d.level) == (True, "reader_ready_with_gaps")


def test_gap_ratio_per_template_and_clamp():
    from mo_api.services.evidence_gate import gap_ratio_for

    assert gap_ratio_for("research_landscape") == 0.40
    assert gap_ratio_for("reproduction_review") == 0.25
    assert gap_ratio_for(None) == 0.35
    assert gap_ratio_for("method_selection", overrides={"method_selection": 0.5}) == 0.5
    assert gap_ratio_for("x", overrides={"x": 2.0}) == 0.8


def test_default_gate_mode_is_enforce(monkeypatch):
    monkeypatch.delenv("REPORT_EVIDENCE_GATE_MODE", raising=False)
    from mo_api.config import Settings

    assert Settings(_env_file=None).report_evidence_gate_mode == "enforce"
