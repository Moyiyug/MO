"""2026-10-12: frozen evidence for non-v2 snapshots + per-chapter cited refs."""

from __future__ import annotations

from types import SimpleNamespace

from mo_api.services.reader_report_pipeline import attach_cited_evidence, frozen_evidence_manifest


def test_frozen_evidence_manifest_freezes_excerpts():
    items = [SimpleNamespace(id="e1", quote_or_summary="a"), SimpleNamespace(id="e2", quote_or_summary="b")]
    assert frozen_evidence_manifest(items) == {
        "evidence": [{"id": "e1", "quote_or_summary": "a"}, {"id": "e2", "quote_or_summary": "b"}]
    }
    assert frozen_evidence_manifest([]) is None


def test_attach_cited_evidence_uses_each_chapters_own_packet_numbering():
    class Section(SimpleNamespace):
        def model_copy(self, update):
            return Section(**{**self.__dict__, **update})

    class Snapshot(SimpleNamespace):
        def model_copy(self, update):
            return Snapshot(**{**self.__dict__, **update})

    snapshot = Snapshot(sections=[Section(key="conclusion"), Section(key="decision_path")])
    packets = {
        "conclusion": SimpleNamespace(evidence=[SimpleNamespace(reader_ref="E01", evidence_id="x")]),
        "decision_path": SimpleNamespace(evidence=[
            SimpleNamespace(reader_ref="E01", evidence_id="y"),
            SimpleNamespace(reader_ref="E01", evidence_id="dup"),
        ]),
    }
    out = attach_cited_evidence(snapshot, packets)
    assert [(r.ref, r.evidence_id) for r in out.sections[0].cited_evidence] == [("E01", "x")]
    assert [(r.ref, r.evidence_id) for r in out.sections[1].cited_evidence] == [("E01", "y")]
