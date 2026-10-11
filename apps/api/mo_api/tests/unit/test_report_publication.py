from mo_api.models.report_v3 import PublicationLevel, ReportSnapshotStatus
from mo_api.services.evidence_ledger import extract_claims, summarize
from mo_api.services.report_publication import gap_summary_from_ledger, publication_level_for
from mo_api.tests.unit.test_reader_report_validation import _draft


def test_publication_level_for_follows_gate_then_reader_ready():
    assert (
        publication_level_for(status=ReportSnapshotStatus.BLOCKED, reader_ready=True)
        is PublicationLevel.BLOCKED
    )
    assert (
        publication_level_for(status=ReportSnapshotStatus.DRAFT, reader_ready=True)
        is PublicationLevel.READER_READY
    )
    assert (
        publication_level_for(status=ReportSnapshotStatus.DRAFT, reader_ready=False)
        is PublicationLevel.LEGACY
    )


def test_gap_summary_from_missing_ledger_is_none():
    assert gap_summary_from_ledger(None, claims=0) is None


def test_gap_summary_matches_ledger_summarize():
    draft = _draft("conclusion")
    claims, links = extract_claims({"conclusion": draft})
    _, summary = summarize(claims, links)
    gap = gap_summary_from_ledger(summary, claims=len(claims))

    assert gap is not None
    assert gap.ledger_version == "ledger-v1"
    assert gap.claims == len(claims)
    assert gap.supported == summary.verdicts["supported"]
    assert gap.contradicted == summary.verdicts["contradicted"]
    assert gap.insufficient == summary.verdicts["insufficient"]
    assert gap.critical_not_supported == (
        summary.critical_verdicts["contradicted"] + summary.critical_verdicts["insufficient"]
    )
    assert gap.unverified_links == summary.unverified_links
    assert gap.ledger_level is PublicationLevel(summary.level)
